#!/usr/bin/env node
/**
 * Zero-token local WeChat ClawBot continuous long-polling daemon & one-shot poller
 * for the weixin-clawbot-inbox Antigravity sidecar.
 *
 * - Idle polls run locally against ilink/bot/getupdates with 0 LLM tokens.
 * - Detects macOS Sleep / DarkWake wall-clock jumps and resets stale pre-sleep sockets.
 * - Retries transient DarkWake network errors with progressive backoff.
 * - On macOS, holds a temporary `caffeinate -i -s -t <sec>` assertion ONLY when an
 *   authorized incoming message arrives so DarkWake does not cut off the reply mid-flight.
 */
import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { pathToFileURL } from "node:url";

const DEFAULT_BASE_URL = "https://ilinkai.weixin.qq.com";
const CHANNEL_VERSION = "1.0.2";
const BACKOFF_SCHEDULE_MS = [2_000, 3_000, 5_000, 8_000, 15_000];
const ONCE_RETRY_DELAYS_MS = [2_000, 4_000];
const AUTH_BACKOFF_MS = 60_000;
const LOCK_STALE_MS = 120_000;
const LOCK_REFRESH_MS = 60_000;
const WAKE_CHECK_INTERVAL_MS = 2_000;
const MAX_PAYLOAD_CHARS = 60_000;
const CAFFEINATE_BIN = "/usr/bin/caffeinate";

export class WeixinAuthError extends Error {
  constructor(message = "Authentication failed (HTTP 401/403 or auth error).") {
    super(message);
    this.name = "WeixinAuthError";
  }
}

export class WeixinNetworkError extends Error {
  constructor(message) {
    super(message);
    this.name = "WeixinNetworkError";
  }
}

export class PollAbortError extends Error {
  constructor(reason) {
    super(`Poll aborted: ${reason}`);
    this.name = "PollAbortError";
    this.reason = reason;
  }
}

function parseIntEnv(name, fallback, minValue = 0) {
  const raw = process.env[name];
  if (raw === undefined || raw === "") return fallback;
  const parsed = Number.parseInt(raw, 10);
  if (!Number.isFinite(parsed) || parsed < minValue) return fallback;
  return parsed;
}

function getArgValue(args, flag) {
  const idx = args.indexOf(flag);
  if (idx !== -1 && idx + 1 < args.length) {
    return args[idx + 1];
  }
  const prefix = `${flag}=`;
  const found = args.find((a) => a.startsWith(prefix));
  return found ? found.slice(prefix.length) : undefined;
}

function resolveConfig(args = []) {
  const home = os.homedir();
  const allowedUserArg = getArgValue(args, "--allowed-user");
  const allowedUserId = (allowedUserArg ?? process.env.WEIXIN_ALLOWED_USER_ID ?? "").trim();
  const disableCaffeinate = process.env.WEIXIN_DISABLE_CAFFEINATE === "1";
  const rawCaffeinateSec = parseIntEnv("WEIXIN_CAFFEINATE_SECONDS", 180, 0);

  return {
    allowedUserId,
    weixinMcpDist:
      process.env.WEIXIN_MCP_DIST ||
      path.join(home, ".gemini/config/plugins/weixin-clawbot/node_modules/weixin-mcp/dist"),
    agentapiBin:
      process.env.AGENTAPI_BIN || path.join(home, ".gemini/antigravity/bin/agentapi"),
    wechatFilesScript:
      process.env.WECHAT_FILES_SCRIPT ||
      path.join(home, ".gemini/config/plugins/weixin-clawbot/scripts/wechat-files.py"),
    lockPath:
      process.env.WEIXIN_POLLER_LOCK_PATH ||
      path.join(home, ".gemini/antigravity/sidecar_data/weixin-clawbot-inbox/data/poller.lock"),
    pollTimeoutMs: parseIntEnv("WEIXIN_POLL_TIMEOUT_MS", 45_000, 5_000),
    caffeinateSeconds:
      process.platform === "darwin" && !disableCaffeinate ? rawCaffeinateSec : 0,
    wakeJumpMs: parseIntEnv("WEIXIN_WAKE_JUMP_MS", 8_000, 3_000),
    wakeSettleMs: parseIntEnv("WEIXIN_WAKE_SETTLE_MS", 1_500, 0),
    heartbeatMs: parseIntEnv("WEIXIN_HEARTBEAT_MS", 1_800_000, 10_000),
  };
}

let cachedModules = null;
async function loadWeixinModules(weixinMcpDist) {
  if (cachedModules && cachedModules.dist === weixinMcpDist) {
    return cachedModules;
  }
  const [apiMod, contactsMod, pathsMod] = await Promise.all([
    import(pathToFileURL(path.join(weixinMcpDist, "api.js")).href),
    import(pathToFileURL(path.join(weixinMcpDist, "contacts.js")).href),
    import(pathToFileURL(path.join(weixinMcpDist, "paths.js")).href),
  ]);
  cachedModules = {
    dist: weixinMcpDist,
    defaultBaseUrl: apiMod.DEFAULT_BASE_URL || DEFAULT_BASE_URL,
    loadCursor: apiMod.loadCursor,
    saveCursor: apiMod.saveCursor,
    updateContactsFromMsgs: contactsMod.updateContactsFromMsgs,
    accountsDir: pathsMod.ACCOUNTS_DIR,
    isAccountFile: pathsMod.isAccountFile,
  };
  return cachedModules;
}

function loadAccount(modules) {
  const { accountsDir, isAccountFile, defaultBaseUrl } = modules;
  if (!fs.existsSync(accountsDir)) {
    throw new Error(`Accounts directory not found: ${accountsDir}`);
  }
  const files = fs.readdirSync(accountsDir).filter(isAccountFile);
  if (files.length === 0) {
    throw new Error("No WeChat account found. Run weixin.sh login first.");
  }
  const accountId = process.env.WEIXIN_ACCOUNT_ID ?? files[0].replace(".json", "");
  const filePath = path.join(accountsDir, `${accountId}.json`);
  const data = JSON.parse(fs.readFileSync(filePath, "utf-8"));
  if (!data.token) {
    throw new Error(`No token for account ${accountId}.`);
  }
  return {
    accountId,
    baseUrl: data.baseUrl || defaultBaseUrl,
    token: data.token,
  };
}

function randomWechatUin() {
  return crypto.randomBytes(4).toString("base64");
}

function buildHeaders(token, bodyStr) {
  return {
    "Content-Type": "application/json",
    "Content-Length": String(Buffer.byteLength(bodyStr, "utf-8")),
    AuthorizationType: "ilink_bot_token",
    Authorization: `Bearer ${token}`,
    "X-WECHAT-UIN": randomWechatUin(),
  };
}

export function detectWallJump(prevMs, nowMs, thresholdMs = 8_000) {
  const delta = nowMs - prevMs;
  return delta > thresholdMs ? delta : 0;
}

export function computeBackoffMs(consecutiveErrors) {
  if (consecutiveErrors <= 0) return BACKOFF_SCHEDULE_MS[0];
  const idx = Math.min(consecutiveErrors - 1, BACKOFF_SCHEDULE_MS.length - 1);
  return BACKOFF_SCHEDULE_MS[idx];
}

export function filterAllowedMessages(msgs, allowedUserId) {
  if (!Array.isArray(msgs) || !allowedUserId) return [];
  return msgs.filter(
    (m) =>
      String(m?.from_user_id ?? "") === allowedUserId &&
      Number(m?.message_type) === 1 &&
      Number(m?.delete_time_ms ?? 0) === 0
  );
}

export async function pollGetUpdates({
  token,
  baseUrl = DEFAULT_BASE_URL,
  cursor = "",
  signal,
  timeoutMs = 45_000,
  fetchFn = fetch,
}) {
  const base = baseUrl.endsWith("/") ? baseUrl : `${baseUrl}/`;
  const url = new URL("ilink/bot/getupdates", base).toString();
  const bodyStr = JSON.stringify({
    get_updates_buf: cursor,
    base_info: { channel_version: CHANNEL_VERSION },
  });

  const controller = new AbortController();
  let abortReason = null;

  const abortWith = (reason) => {
    if (abortReason !== null) return;
    abortReason = reason || "aborted";
    controller.abort(abortReason);
  };

  const onExternalAbort = () => {
    abortWith(typeof signal?.reason === "string" ? signal.reason : "external_abort");
  };

  if (signal) {
    if (signal.aborted) {
      onExternalAbort();
      throw new PollAbortError(abortReason);
    }
    signal.addEventListener("abort", onExternalAbort, { once: true });
  }

  const timer = setTimeout(() => {
    abortWith("poll_timeout");
  }, timeoutMs);

  try {
    const res = await fetchFn(url, {
      method: "POST",
      headers: buildHeaders(token, bodyStr),
      body: bodyStr,
      signal: controller.signal,
    });

    if (res.status === 401 || res.status === 403) {
      throw new WeixinAuthError(`Weixin API returned HTTP ${res.status}`);
    }
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const text = (await res.text()).trim();
        if (text) msg = text;
      } catch {
        // keep default message
      }
      throw new WeixinNetworkError(`Weixin API error ${res.status}: ${msg}`);
    }

    const data = await res.json();
    if (
      data &&
      ((data.ret !== undefined && data.ret !== 0) ||
        (data.errcode !== undefined && data.errcode !== 0))
    ) {
      const code = data.errcode || data.ret;
      const errmsg = data.errmsg || "unknown error";
      if (Number(code) === -14 || /auth|token|login|session/i.test(errmsg)) {
        throw new WeixinAuthError(`Weixin API auth error (${code}): ${errmsg}`);
      }
      throw new WeixinNetworkError(`Weixin API rejected request (${code}): ${errmsg}`);
    }
    return data;
  } catch (err) {
    if (err instanceof WeixinAuthError || err instanceof WeixinNetworkError) {
      throw err;
    }
    if (abortReason !== null) {
      throw new PollAbortError(abortReason);
    }
    if (err && (err.name === "AbortError" || err.name === "TimeoutError")) {
      throw new PollAbortError("aborted");
    }
    throw new WeixinNetworkError(String(err));
  } finally {
    clearTimeout(timer);
    if (signal) {
      signal.removeEventListener("abort", onExternalAbort);
    }
  }
}

function isPidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err && err.code === "EPERM";
  }
}

function acquireLock(lockPath, mode) {
  fs.mkdirSync(path.dirname(lockPath), { recursive: true });
  const payload = JSON.stringify({ pid: process.pid, mode, ts: Date.now() });
  try {
    fs.writeFileSync(lockPath, payload, { flag: "wx" });
    return true;
  } catch (err) {
    if (!err || err.code !== "EEXIST") throw err;
  }

  let existing = null;
  try {
    existing = JSON.parse(fs.readFileSync(lockPath, "utf-8"));
  } catch {
    existing = null;
  }

  const existingPid = existing?.pid;
  const existingMode = existing?.mode ?? "once";
  const existingTs = Number(existing?.ts ?? 0);
  const alive = isPidAlive(existingPid) && existingPid !== process.pid;
  const stillFresh = Date.now() - existingTs < LOCK_STALE_MS;

  if (alive && (existingMode === "daemon" || stillFresh)) {
    console.log(
      `[inbox-poller] Active ${existingMode} instance running (pid=${existingPid}), exiting cleanly.`
    );
    return false;
  }

  try {
    fs.unlinkSync(lockPath);
  } catch (err) {
    if (!err || err.code !== "ENOENT") throw err;
  }

  try {
    fs.writeFileSync(lockPath, payload, { flag: "wx" });
    return true;
  } catch (err) {
    if (err && err.code === "EEXIST") {
      console.log("[inbox-poller] Concurrent lock acquired by another process, exiting.");
      return false;
    }
    throw err;
  }
}

function refreshLock(lockPath, mode) {
  try {
    const raw = fs.readFileSync(lockPath, "utf-8");
    const data = JSON.parse(raw);
    if (data?.pid === process.pid) {
      fs.writeFileSync(
        lockPath,
        JSON.stringify({ pid: process.pid, mode, ts: Date.now() }),
        "utf-8"
      );
    }
  } catch {
    // non-fatal
  }
}

function releaseLock(lockPath) {
  try {
    const raw = fs.readFileSync(lockPath, "utf-8");
    const data = JSON.parse(raw);
    if (data?.pid === process.pid) {
      fs.unlinkSync(lockPath);
    }
  } catch {
    // ignore if missing or unreadable
  }
}

function extractContextToken(msgs) {
  for (let i = msgs.length - 1; i >= 0; i--) {
    const token = msgs[i]?.context_token;
    if (typeof token === "string" && token.trim() !== "") {
      return token.trim();
    }
  }
  return "";
}

function buildTitle(msgs) {
  let snippet = "";
  for (const msg of msgs) {
    for (const item of msg?.item_list ?? []) {
      if (Number(item?.type) === 1 && typeof item?.text_item?.text === "string") {
        const cleaned = item.text_item.text.replace(/\s+/g, " ").trim();
        if (cleaned) {
          snippet = cleaned.slice(0, 24);
          break;
        }
      }
    }
    if (snippet) break;
  }
  if (!snippet) {
    snippet = "新附件消息";
  }
  return `微信指令: ${snippet}`;
}

function compactMessages(msgs) {
  return msgs.map((m) => ({
    seq: m.seq,
    message_id: m.message_id,
    from_user_id: m.from_user_id,
    create_time_ms: m.create_time_ms,
    context_token: m.context_token,
    item_list: m.item_list,
  }));
}

function formatPayload(msgs) {
  const compacted = compactMessages(msgs);
  let json = JSON.stringify(compacted, null, 2);
  if (json.length <= MAX_PAYLOAD_CHARS) {
    return json;
  }
  const minimal = compacted.map((m) => ({
    seq: m.seq,
    message_id: m.message_id,
    from_user_id: m.from_user_id,
    create_time_ms: m.create_time_ms,
    context_token: m.context_token,
    item_list: (m.item_list ?? []).map((item) => ({
      type: item.type,
      text_item: item.text_item,
      image_item: item.image_item
        ? {
            aeskey: item.image_item.aeskey,
            media: item.image_item.media,
            url: item.image_item.url,
          }
        : undefined,
      file_item: item.file_item
        ? {
            file_name: item.file_item.file_name,
            aeskey: item.file_item.aeskey,
            media: item.file_item.media,
          }
        : undefined,
      video_item: item.video_item
        ? {
            aeskey: item.video_item.aeskey,
            media: item.video_item.media,
          }
        : undefined,
    })),
  }));
  json = JSON.stringify(minimal, null, 2);
  if (json.length > MAX_PAYLOAD_CHARS) {
    return `${json.slice(0, MAX_PAYLOAD_CHARS)}\n... [truncated]`;
  }
  return json;
}

export function buildDispatch(msgs, allowedUserId, wechatFilesScript) {
  const title = buildTitle(msgs);
  const contextToken = extractContextToken(msgs);
  const payloadJson = formatPayload(msgs);
  const prompt = [
    `以下微信 ClawBot 消息已由本地脚本从账号 ${allowedUserId} 自动拉取并触发本全新对话，**无需再次调用 weixin_poll**（除非后续需要检查补充消息）。`,
    "",
    `最新 context_token：${contextToken || "(未附带)"}`,
    "",
    "请按以下规则处理：",
    "1）如消息中包含图片、文件或视频附件，使用下方消息 JSON 中的 encrypt_query_param 和 aes_key（取自 aeskey 或 media.aes_key）按需调用 weixin_download 下载并查看/阅读；",
    `2）如用户要求查找或分析 Mac 微信最近收到的小组文件，调用 ${wechatFilesScript} 检索并读取目标文件；`,
    `3）完成用户指令后，使用该消息的 context_token 通过 weixin_send（必要时配合 weixin_send_file 或 weixin_send_image）向 ${allowedUserId} 返回清晰简洁的结果；`,
    `4）严禁回复任何非 ${allowedUserId} 的未知发送者，也严禁尝试通过 Mac 微信 UI 自动发消息。`,
    "",
    "收到的消息详情（JSON）：",
    "```json",
    payloadJson,
    "```",
  ].join("\n");
  return { title, prompt };
}

function isCaffeinateAvailable() {
  if (process.platform !== "darwin") return false;
  try {
    fs.accessSync(CAFFEINATE_BIN, fs.constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

function holdAwakeForReply(seconds) {
  if (seconds <= 0 || !isCaffeinateAvailable()) return;
  try {
    const child = spawn(CAFFEINATE_BIN, ["-i", "-s", "-t", String(seconds)], {
      detached: true,
      stdio: "ignore",
    });
    child.on("error", (err) => {
      console.error(`[inbox-poller] caffeinate error: ${err.message}`);
    });
    child.unref();
    console.log(
      `[inbox-poller] Holding temporary wake assertion for ${seconds}s to finish reply.`
    );
  } catch (err) {
    console.error(`[inbox-poller] Failed to spawn caffeinate: ${err.message}`);
  }
}

function createWakeMonitor({ thresholdMs, onWake }) {
  let lastTick = Date.now();
  const interval = setInterval(() => {
    const now = Date.now();
    const gap = detectWallJump(lastTick, now, thresholdMs);
    lastTick = now;
    if (gap > 0) {
      onWake(gap);
    }
  }, WAKE_CHECK_INTERVAL_MS);
  if (typeof interval.unref === "function") interval.unref();
  return {
    stop() {
      clearInterval(interval);
    },
  };
}

function interruptibleSleep(ms, signal) {
  if (ms <= 0) return Promise.resolve("elapsed");
  if (signal?.aborted) {
    return Promise.resolve(typeof signal.reason === "string" ? signal.reason : "aborted");
  }
  return new Promise((resolve) => {
    const onAbort = () => {
      clearTimeout(timer);
      resolve(typeof signal.reason === "string" ? signal.reason : "aborted");
    };
    const timer = setTimeout(() => {
      if (signal) signal.removeEventListener("abort", onAbort);
      resolve("elapsed");
    }, ms);
    if (typeof timer.unref === "function") timer.unref();
    if (signal) signal.addEventListener("abort", onAbort, { once: true });
  });
}

function dispatchMessages(allowedMsgs, cfg) {
  holdAwakeForReply(cfg.caffeinateSeconds);
  const { title, prompt } = buildDispatch(
    allowedMsgs,
    cfg.allowedUserId,
    cfg.wechatFilesScript
  );
  const result = spawnSync(
    cfg.agentapiBin,
    ["new-conversation", "--title", title, "--", prompt],
    {
      stdio: "inherit",
      env: process.env,
      timeout: 60_000,
    }
  );
  if (result.status === 0) {
    console.log(
      `[inbox-poller] Dispatched ${allowedMsgs.length} message(s) to new conversation.`
    );
    return true;
  }
  console.error(
    `[inbox-poller] agentapi new-conversation failed (status=${result.status}, signal=${result.signal}, error=${result.error?.message ?? "none"}); cursor not advanced.`
  );
  return false;
}

function requireAllowedUserId(cfg) {
  if (!cfg.allowedUserId) {
    throw new Error(
      "WEIXIN_ALLOWED_USER_ID is required (set env var or pass --allowed-user <id>)."
    );
  }
}

function printHelp() {
  console.log(
    [
      "Usage: node inbox-poller.mjs [--daemon | --once | --check | --test-prompt | --test-self | --help]",
      "",
      "Options:",
      "  --daemon              Run continuous zero-token long-polling loop (recommended for sidecar)",
      "  --once                Run a single poll with short transient-error retries (default)",
      "  --check               Validate config, WeChat token, agentapi, lock dir, and caffeinate",
      "  --test-prompt         Print a sample dispatched prompt without hitting network",
      "  --test-self           Run deterministic built-in unit checks (no network or weixin-mcp needed)",
      "  --allowed-user <id>   Override WEIXIN_ALLOWED_USER_ID",
      "",
      "Environment variables:",
      "  WEIXIN_ALLOWED_USER_ID      Authorized sender iLink user_id (required for live polling)",
      "  WEIXIN_POLL_TIMEOUT_MS      Per-request getUpdates timeout (default: 45000)",
      "  WEIXIN_CAFFEINATE_SECONDS   Temp macOS wake guard seconds on incoming msg (default: 180; 0 disables)",
      "  WEIXIN_DISABLE_CAFFEINATE   Set to 1 to disable temporary caffeinate",
      "  WEIXIN_WAKE_JUMP_MS         Wall-clock jump threshold to detect sleep/wake (default: 8000)",
      "  WEIXIN_WAKE_SETTLE_MS       Delay after wake before reopening getUpdates (default: 1500)",
      "  WEIXIN_HEARTBEAT_MS         Idle heartbeat log interval in ms (default: 1800000)",
    ].join("\n")
  );
}

async function runCheck(cfg) {
  requireAllowedUserId(cfg);
  const modules = await loadWeixinModules(cfg.weixinMcpDist);
  const account = loadAccount(modules);
  fs.accessSync(cfg.agentapiBin, fs.constants.X_OK);
  const lockDir = path.dirname(cfg.lockPath);
  fs.mkdirSync(lockDir, { recursive: true });
  fs.accessSync(lockDir, fs.constants.W_OK);
  console.log(
    JSON.stringify({
      ok: true,
      accountId: account.accountId,
      baseUrl: account.baseUrl,
      allowedUserId: cfg.allowedUserId,
      agentapi: cfg.agentapiBin,
      lockDir,
      pollTimeoutMs: cfg.pollTimeoutMs,
      caffeinateAvailable: isCaffeinateAvailable(),
      caffeinateSeconds: cfg.caffeinateSeconds,
    })
  );
}

function runTestPrompt(cfg) {
  const userId = cfg.allowedUserId || "sample-user@im.wechat";
  const sampleMsgs = [
    {
      seq: 999,
      message_id: 1234567890,
      from_user_id: userId,
      create_time_ms: Date.now(),
      message_type: 1,
      delete_time_ms: 0,
      context_token: "sample-context-token-abc123",
      item_list: [
        {
          type: 1,
          text_item: { text: "帮我看看今天小组发了什么文件，顺便总结一下重点" },
        },
      ],
    },
  ];
  const { title, prompt } = buildDispatch(sampleMsgs, userId, cfg.wechatFilesScript);
  console.log("=== TITLE ===");
  console.log(title);
  console.log("=== PROMPT ===");
  console.log(prompt);
}

async function runSelfTest() {
  const passed = [];

  // 1. Sleep / DarkWake wall-clock jump detection
  assert.equal(detectWallJump(1_000, 3_000, 8_000), 0);
  assert.equal(detectWallJump(1_000, 9_000, 8_000), 0);
  assert.equal(detectWallJump(1_000, 16_000, 8_000), 15_000);
  passed.push("detectWallJump");

  // 2. Progressive retry backoff schedule
  assert.deepEqual(
    [1, 2, 3, 4, 5, 9].map((n) => computeBackoffMs(n)),
    [2_000, 3_000, 5_000, 8_000, 15_000, 15_000]
  );
  passed.push("computeBackoffMs");

  // 3. Allowed sender filtering
  const sampleAllowed = "sample-user@im.wechat";
  const filtered = filterAllowedMessages(
    [
      { from_user_id: sampleAllowed, message_type: 1, delete_time_ms: 0, seq: 1 },
      { from_user_id: "stranger@im.wechat", message_type: 1, delete_time_ms: 0, seq: 2 },
      { from_user_id: sampleAllowed, message_type: 2, delete_time_ms: 0, seq: 3 },
      { from_user_id: sampleAllowed, message_type: 1, delete_time_ms: 123, seq: 4 },
    ],
    sampleAllowed
  );
  assert.equal(filtered.length, 1);
  assert.equal(filtered[0].seq, 1);
  passed.push("filterAllowedMessages");

  // 4. Prompt dispatch formatting & truncation
  const dispatch = buildDispatch(
    [
      {
        seq: 7,
        message_id: 42,
        from_user_id: sampleAllowed,
        create_time_ms: 1_700_000_000_000,
        context_token: "ctx-tok-999",
        item_list: [
          {
            type: 1,
            text_item: { text: "请帮我总结一下今天下午发过来的这份超级无敌特别长的测试消息内容" },
          },
        ],
      },
    ],
    sampleAllowed,
    "/example/wechat-files.py"
  );
  assert.ok(dispatch.title.startsWith("微信指令: "));
  assert.ok(dispatch.title.length <= "微信指令: ".length + 24);
  assert.ok(dispatch.prompt.includes("ctx-tok-999"));
  assert.ok(dispatch.prompt.includes(sampleAllowed));
  assert.ok(dispatch.prompt.includes("/example/wechat-files.py"));
  passed.push("buildDispatch");

  // 5. Abortable pollGetUpdates on sleep_wake
  const wakeCtrl = new AbortController();
  const mockWakeFetch = (_url, opts) =>
    new Promise((_resolve, reject) => {
      opts.signal.addEventListener("abort", () => {
        const err = new Error("aborted");
        err.name = "AbortError";
        reject(err);
      });
    });
  setTimeout(() => wakeCtrl.abort("sleep_wake"), 20);
  await assert.rejects(
    () =>
      pollGetUpdates({
        token: "fake-token",
        baseUrl: DEFAULT_BASE_URL,
        cursor: "",
        signal: wakeCtrl.signal,
        timeoutMs: 5_000,
        fetchFn: mockWakeFetch,
      }),
    (err) => err instanceof PollAbortError && err.reason === "sleep_wake"
  );
  passed.push("pollGetUpdates_sleep_wake_abort");

  // 6. Abortable pollGetUpdates on poll_timeout
  await assert.rejects(
    () =>
      pollGetUpdates({
        token: "fake-token",
        baseUrl: DEFAULT_BASE_URL,
        cursor: "",
        timeoutMs: 30,
        fetchFn: mockWakeFetch,
      }),
    (err) => err instanceof PollAbortError && err.reason === "poll_timeout"
  );
  passed.push("pollGetUpdates_timeout_abort");

  // 7. Auth error mapping (HTTP 401)
  await assert.rejects(
    () =>
      pollGetUpdates({
        token: "fake-token",
        baseUrl: DEFAULT_BASE_URL,
        cursor: "",
        timeoutMs: 5_000,
        fetchFn: async () => ({ status: 401, ok: false, text: async () => "unauthorized" }),
      }),
    (err) => err instanceof WeixinAuthError
  );
  passed.push("pollGetUpdates_auth_error");

  console.log(JSON.stringify({ ok: true, tests: passed }));
}

async function runOnce(cfg) {
  requireAllowedUserId(cfg);
  if (!acquireLock(cfg.lockPath, "once")) return;

  const watchdog = setTimeout(() => {
    console.error("[inbox-poller] Watchdog timeout (55s), releasing lock and exiting.");
    releaseLock(cfg.lockPath);
    process.exit(0);
  }, 55_000);
  if (typeof watchdog.unref === "function") watchdog.unref();

  try {
    const modules = await loadWeixinModules(cfg.weixinMcpDist);
    const { accountId, baseUrl, token } = loadAccount(modules);
    const cursor = modules.loadCursor(accountId);

    let resp;
    for (let attempt = 0; attempt <= ONCE_RETRY_DELAYS_MS.length; attempt++) {
      try {
        resp = await pollGetUpdates({
          token,
          baseUrl,
          cursor,
          timeoutMs: cfg.pollTimeoutMs,
        });
        break;
      } catch (err) {
        if (err instanceof PollAbortError && err.reason === "poll_timeout") {
          console.log("[inbox-poller] Poll timed out with no new messages (0 tokens).");
          return;
        }
        if (err instanceof WeixinNetworkError && attempt < ONCE_RETRY_DELAYS_MS.length) {
          const waitMs = ONCE_RETRY_DELAYS_MS[attempt];
          console.error(
            `[inbox-poller] Transient network error (${err.message}); retrying in ${waitMs / 1000}s.`
          );
          await interruptibleSleep(waitMs);
          continue;
        }
        throw err;
      }
    }

    const allMsgs = Array.isArray(resp?.msgs) ? resp.msgs : [];
    const allowedMsgs = filterAllowedMessages(allMsgs, cfg.allowedUserId);

    if (allowedMsgs.length === 0) {
      if (resp?.get_updates_buf) {
        modules.saveCursor(accountId, resp.get_updates_buf);
      }
      if (allMsgs.length > 0) {
        modules.updateContactsFromMsgs(allMsgs);
      }
      console.log("[inbox-poller] No new messages (0 tokens).");
      return;
    }

    modules.updateContactsFromMsgs(allowedMsgs);
    if (dispatchMessages(allowedMsgs, cfg)) {
      if (resp?.get_updates_buf) {
        modules.saveCursor(accountId, resp.get_updates_buf);
      }
    } else {
      process.exitCode = 1;
    }
  } finally {
    clearTimeout(watchdog);
    releaseLock(cfg.lockPath);
  }
}

async function runDaemon(cfg) {
  requireAllowedUserId(cfg);
  if (!acquireLock(cfg.lockPath, "daemon")) return;

  const modules = await loadWeixinModules(cfg.weixinMcpDist);
  const { accountId, baseUrl, token } = loadAccount(modules);

  let shuttingDown = false;
  let activePollCtrl = null;
  let activeSleepCtrl = null;
  let consecutiveErrors = 0;
  let lastErrorKey = "";
  let suppressedErrors = 0;
  let idlePolls = 0;
  let lastHeartbeatAt = Date.now();

  const requestShutdown = (sig) => {
    if (shuttingDown) return;
    shuttingDown = true;
    console.log(`[inbox-poller] Received ${sig}, shutting down cleanly.`);
    if (activePollCtrl) activePollCtrl.abort("shutdown");
    if (activeSleepCtrl) activeSleepCtrl.abort("shutdown");
  };

  process.on("SIGINT", () => requestShutdown("SIGINT"));
  process.on("SIGTERM", () => requestShutdown("SIGTERM"));

  const wakeMonitor = createWakeMonitor({
    thresholdMs: cfg.wakeJumpMs,
    onWake(gapMs) {
      if (shuttingDown) return;
      console.log(
        `[inbox-poller] Wake detected (gap=${Math.round(gapMs / 1000)}s); resetting stale poll.`
      );
      consecutiveErrors = 0;
      lastErrorKey = "";
      suppressedErrors = 0;
      if (activePollCtrl) activePollCtrl.abort("sleep_wake");
      if (activeSleepCtrl) activeSleepCtrl.abort("sleep_wake");
    },
  });

  const lockRefresher = setInterval(() => {
    refreshLock(cfg.lockPath, "daemon");
  }, LOCK_REFRESH_MS);
  if (typeof lockRefresher.unref === "function") lockRefresher.unref();

  console.log(
    `[inbox-poller] Daemon started (pid=${process.pid}, account=${accountId}, timeout=${cfg.pollTimeoutMs}ms, caffeinate=${cfg.caffeinateSeconds}s, idle=0 tokens).`
  );

  try {
    while (!shuttingDown) {
      const cursor = modules.loadCursor(accountId);
      activePollCtrl = new AbortController();

      try {
        const resp = await pollGetUpdates({
          token,
          baseUrl,
          cursor,
          signal: activePollCtrl.signal,
          timeoutMs: cfg.pollTimeoutMs,
        });
        activePollCtrl = null;

        if (consecutiveErrors > 0) {
          console.log(
            `[inbox-poller] Connection recovered after ${consecutiveErrors} error(s).`
          );
          consecutiveErrors = 0;
          lastErrorKey = "";
          suppressedErrors = 0;
        }

        const allMsgs = Array.isArray(resp?.msgs) ? resp.msgs : [];
        const allowedMsgs = filterAllowedMessages(allMsgs, cfg.allowedUserId);

        if (allowedMsgs.length === 0) {
          if (resp?.get_updates_buf && resp.get_updates_buf !== cursor) {
            modules.saveCursor(accountId, resp.get_updates_buf);
          }
          if (allMsgs.length > 0) {
            modules.updateContactsFromMsgs(allMsgs);
          }
          idlePolls += 1;
          const now = Date.now();
          if (now - lastHeartbeatAt >= cfg.heartbeatMs) {
            console.log(
              `[inbox-poller] Heartbeat: alive, ${idlePolls} idle poll(s) in last ${Math.round(
                (now - lastHeartbeatAt) / 60_000
              )}m (0 tokens).`
            );
            idlePolls = 0;
            lastHeartbeatAt = now;
          }
          continue;
        }

        modules.updateContactsFromMsgs(allowedMsgs);
        if (dispatchMessages(allowedMsgs, cfg)) {
          if (resp?.get_updates_buf) {
            modules.saveCursor(accountId, resp.get_updates_buf);
          }
        } else {
          activeSleepCtrl = new AbortController();
          await interruptibleSleep(5_000, activeSleepCtrl.signal);
          activeSleepCtrl = null;
        }
      } catch (err) {
        activePollCtrl = null;
        if (shuttingDown) break;

        if (err instanceof PollAbortError) {
          if (err.reason === "shutdown") break;
          if (err.reason === "sleep_wake") {
            if (cfg.wakeSettleMs > 0) {
              activeSleepCtrl = new AbortController();
              await interruptibleSleep(cfg.wakeSettleMs, activeSleepCtrl.signal);
              activeSleepCtrl = null;
            }
            continue;
          }
          if (err.reason === "poll_timeout") {
            idlePolls += 1;
            const now = Date.now();
            if (now - lastHeartbeatAt >= cfg.heartbeatMs) {
              console.log(
                `[inbox-poller] Heartbeat: alive, ${idlePolls} idle poll(s) in last ${Math.round(
                  (now - lastHeartbeatAt) / 60_000
                )}m (0 tokens).`
              );
              idlePolls = 0;
              lastHeartbeatAt = now;
            }
            activeSleepCtrl = new AbortController();
            await interruptibleSleep(200, activeSleepCtrl.signal);
            activeSleepCtrl = null;
            continue;
          }
        }

        if (err instanceof WeixinAuthError) {
          console.error(
            `[inbox-poller] Auth error: ${err.message}. Check WeChat login (weixin.sh login). Backing off ${AUTH_BACKOFF_MS / 1000}s.`
          );
          activeSleepCtrl = new AbortController();
          await interruptibleSleep(AUTH_BACKOFF_MS, activeSleepCtrl.signal);
          activeSleepCtrl = null;
          continue;
        }

        consecutiveErrors += 1;
        const msg = err?.message || String(err);
        const errorKey = msg.slice(0, 120);
        const waitMs = computeBackoffMs(consecutiveErrors);
        if (errorKey === lastErrorKey && consecutiveErrors > 3) {
          suppressedErrors += 1;
          if (suppressedErrors % 10 === 0) {
            console.error(
              `[inbox-poller] Still failing (${consecutiveErrors} consecutive): ${msg} (retrying in ${waitMs / 1000}s)`
            );
          }
        } else {
          lastErrorKey = errorKey;
          suppressedErrors = 0;
          console.error(
            `[inbox-poller] Poll error #${consecutiveErrors}: ${msg} (retrying in ${waitMs / 1000}s)`
          );
        }

        activeSleepCtrl = new AbortController();
        const sleepEnd = await interruptibleSleep(waitMs, activeSleepCtrl.signal);
        activeSleepCtrl = null;
        if (sleepEnd === "sleep_wake" && cfg.wakeSettleMs > 0) {
          activeSleepCtrl = new AbortController();
          await interruptibleSleep(cfg.wakeSettleMs, activeSleepCtrl.signal);
          activeSleepCtrl = null;
        }
      }
    }
  } finally {
    wakeMonitor.stop();
    clearInterval(lockRefresher);
    releaseLock(cfg.lockPath);
    console.log("[inbox-poller] Daemon stopped.");
  }
}

async function main() {
  const args = process.argv.slice(2);
  if (args.includes("--help") || args.includes("-h")) {
    printHelp();
    return;
  }

  const cfg = resolveConfig(args);
  if (args.includes("--test-self")) {
    await runSelfTest();
    return;
  }
  if (args.includes("--test-prompt")) {
    runTestPrompt(cfg);
    return;
  }
  if (args.includes("--check")) {
    await runCheck(cfg);
    return;
  }
  if (args.includes("--daemon")) {
    await runDaemon(cfg);
    return;
  }
  await runOnce(cfg);
}

const isDirectRun =
  process.argv[1] &&
  path.resolve(process.argv[1]) ===
    path.resolve(new URL(import.meta.url).pathname);

if (isDirectRun) {
  await main();
}
