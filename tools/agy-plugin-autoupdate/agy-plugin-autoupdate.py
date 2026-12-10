#!/usr/bin/env python3
"""Auto-updater for Antigravity plugins/drivers (agy-powertools & cua-driver).

Triggered by launchd when /Applications/Antigravity.app/Contents/Info.plist
changes and periodically every 6 hours.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

HOME = Path.home()
STATE_DIR = HOME / ".local" / "state" / "agy-plugin-autoupdate"
LOG_PATH = STATE_DIR / "autoupdate.log"
MAX_LOG_BYTES = 200 * 1024
LAST_AGY_VER_PATH = STATE_DIR / "last-antigravity-version.txt"
LOCK_PATH = STATE_DIR / "run.lock"

AGY_INFO_PLIST = Path("/Applications/Antigravity.app/Contents/Info.plist")

POWERTOOLS_PLUGIN_DIR = HOME / ".gemini" / "config" / "plugins" / "agy-powertools"
POWERTOOLS_DATA_DIR = HOME / ".gemini" / "antigravity" / "plugin_data" / "agy-powertools"
POWERTOOLS_SETTINGS_PATH = POWERTOOLS_DATA_DIR / "settings.json"

CUA_BIN = HOME / ".local" / "bin" / "cua-driver"
CURL_BIN = "/usr/bin/curl"
OSASCRIPT_BIN = "/usr/bin/osascript"

SEMVER_RE = re.compile(
    r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)


def ensure_path() -> None:
    preferred = [
        str(HOME / ".local" / "bin"),
        str(HOME / ".local" / "node" / "bin"),
        str(HOME / "Library" / "Application Support" / "Antigravity" / "bin"),
        "/usr/local/bin",
        "/opt/homebrew/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    ]
    current = os.environ.get("PATH", "").split(os.pathsep) if os.environ.get("PATH") else []
    merged: list[str] = []
    for entry in preferred + current:
        if entry and entry not in merged:
            merged.append(entry)
    os.environ["PATH"] = os.pathsep.join(merged)


def rotate_log_if_needed() -> None:
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > MAX_LOG_BYTES:
            rotated = LOG_PATH.with_name("autoupdate.log.1")
            os.replace(LOG_PATH, rotated)
    except OSError:
        pass


def log(msg: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    rotate_log_if_needed()
    ts = datetime.now().astimezone().isoformat(timespec="seconds")
    line = f"[{ts}] {msg}\n"
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def parse_semver(raw: str) -> tuple[tuple[int, int, int], int, tuple[tuple[int, int | str], ...]] | None:
    m = SEMVER_RE.match(str(raw).strip())
    if not m:
        return None
    core = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    pre_raw = m.group(4)
    if not pre_raw:
        return (core, 1, ())
    parts: list[tuple[int, int | str]] = []
    for tok in pre_raw.split("."):
        if tok.isdigit():
            parts.append((0, int(tok)))
        else:
            parts.append((1, tok))
    return (core, 0, tuple(parts))


def compare_semver(a: str, b: str) -> int | None:
    pa = parse_semver(a)
    pb = parse_semver(b)
    if pa is None or pb is None:
        return None
    if pa == pb:
        return 0
    return 1 if pa > pb else -1


def run_curl(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [CURL_BIN, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def has_active_powertools_lock() -> str | None:
    for name in ("update.lock", "maintenance.lock"):
        lock_file = POWERTOOLS_DATA_DIR / name
        if not lock_file.exists():
            continue
        try:
            data = json.loads(lock_file.read_text(encoding="utf-8"))
            pid = int(data.get("pid", 0))
            if pid_alive(pid):
                return f"{name} (pid={pid})"
        except Exception:
            continue
    return None


def read_antigravity_version() -> str | None:
    if not AGY_INFO_PLIST.exists():
        return None
    try:
        with AGY_INFO_PLIST.open("rb") as f:
            plist = plistlib.load(f)
        ver = str(plist.get("CFBundleShortVersionString", "")).strip()
        return ver or None
    except Exception as exc:
        log(f"antigravity: failed to read Info.plist: {exc}")
        return None


def handle_antigravity_version(dry_run: bool, no_delay: bool) -> str | None:
    current = read_antigravity_version()
    if not current:
        return None
    previous = ""
    if LAST_AGY_VER_PATH.exists():
        try:
            previous = LAST_AGY_VER_PATH.read_text(encoding="utf-8").strip()
        except OSError:
            previous = ""
    if previous != current:
        if previous:
            log(f"Antigravity client updated: {previous} -> {current}")
            if not dry_run and not no_delay:
                time.sleep(8)
        else:
            log(f"Antigravity client version recorded: {current}")
        if not dry_run:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = LAST_AGY_VER_PATH.with_name(f".last-agy-{os.getpid()}.tmp")
            tmp.write_text(current + "\n", encoding="utf-8")
            os.replace(tmp, LAST_AGY_VER_PATH)
    return current


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise RuntimeError(f"Unsafe zip entry path: {info.filename}")
            # Reject symlinks inside zip archives (Unix mode 0120000)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise RuntimeError(f"Refusing symlink entry in zip: {info.filename}")
            target = (dest_resolved / member_path).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                raise RuntimeError(f"Zip entry escapes destination: {info.filename}")
        zf.extractall(dest_resolved)


def check_and_upgrade_powertools(dry_run: bool) -> tuple[str | None, str | None]:
    plugin_json_path = POWERTOOLS_PLUGIN_DIR / "plugin.json"
    if not plugin_json_path.exists():
        log("agy-powertools: plugin.json not found, skipping")
        return None, None

    try:
        local_meta = json.loads(plugin_json_path.read_text(encoding="utf-8"))
        local_ver = str(local_meta.get("version", "")).strip()
    except Exception as exc:
        err = f"agy-powertools: failed to read local plugin.json: {exc}"
        log(err)
        return None, err

    channel = "stable"
    if POWERTOOLS_SETTINGS_PATH.exists():
        try:
            settings = json.loads(POWERTOOLS_SETTINGS_PATH.read_text(encoding="utf-8"))
            if settings.get("updateChannel") == "beta":
                channel = "beta"
        except Exception:
            pass

    active_lock = has_active_powertools_lock()
    if active_lock:
        log(f"agy-powertools: skipping because {active_lock} is active")
        return None, None

    url = (
        "https://api.github.com/repos/WhiteBr1ck/agy-powertools/releases?per_page=10"
        if channel == "beta"
        else "https://api.github.com/repos/WhiteBr1ck/agy-powertools/releases/latest"
    )
    res = run_curl(
        [
            "-fsSL",
            "--max-time",
            "20",
            "-H",
            "Accept: application/vnd.github+json",
            "-H",
            "User-Agent: agy-plugin-autoupdate",
            url,
        ],
        timeout=25,
    )
    if res.returncode != 0:
        log(f"agy-powertools: transient network error querying GitHub ({res.returncode}): {res.stderr.strip()}")
        return None, None

    try:
        payload = json.loads(res.stdout)
        if channel == "beta":
            if not isinstance(payload, list):
                raise RuntimeError("unexpected releases list payload")
            release = next((item for item in payload if not item.get("draft")), None)
            if not release:
                log("agy-powertools: no non-draft beta release found")
                return None, None
        else:
            release = payload
            if release.get("draft") or release.get("prerelease"):
                log("agy-powertools: latest release is draft/prerelease, skipping")
                return None, None
    except Exception as exc:
        err = f"agy-powertools: invalid GitHub release JSON: {exc}"
        log(err)
        return None, err

    tag = str(release.get("tag_name", "")).strip()
    latest_ver = tag[1:] if tag.startswith("v") else tag
    cmp_result = compare_semver(latest_ver, local_ver)
    if cmp_result is None:
        err = f"agy-powertools: invalid version comparison latest={latest_ver!r} local={local_ver!r}"
        log(err)
        return None, err

    if cmp_result <= 0:
        log(f"agy-powertools: up to date ({local_ver}, channel={channel})")
        return None, None

    asset_name = f"agy-powertools-v{latest_ver}.zip"
    assets = release.get("assets") or []
    asset = next((a for a in assets if a.get("name") == asset_name), None)
    if not asset:
        err = f"agy-powertools: release {tag} missing asset {asset_name}"
        log(err)
        return None, err

    digest_match = re.match(r"^sha256:([a-fA-F0-9]{64})$", str(asset.get("digest", "")).strip())
    if not digest_match:
        err = f"agy-powertools: asset {asset_name} missing sha256 digest"
        log(err)
        return None, err
    expected_sha256 = digest_match.group(1).lower()
    download_url = str(asset.get("browser_download_url", "")).strip()
    if not download_url.startswith("https://"):
        err = f"agy-powertools: invalid download URL {download_url!r}"
        log(err)
        return None, err

    if dry_run:
        log(f"agy-powertools: [dry-run] would upgrade {local_ver} -> {latest_ver}")
        return None, None

    with tempfile.TemporaryDirectory(prefix="agy-pt-upd-") as tmpdir:
        tmp_path = Path(tmpdir)
        zip_path = tmp_path / asset_name
        dl = run_curl(["-fsSL", "--max-time", "120", "-o", str(zip_path), download_url], timeout=125)
        if dl.returncode != 0:
            log(f"agy-powertools: transient download failure ({dl.returncode}): {dl.stderr.strip()}")
            return None, None

        actual_sha256 = hashlib.sha256(zip_path.read_bytes()).hexdigest().lower()
        if actual_sha256 != expected_sha256:
            err = f"agy-powertools: SHA-256 mismatch (expected {expected_sha256}, got {actual_sha256})"
            log(err)
            return None, err

        extract_dir = tmp_path / "src"
        extract_dir.mkdir(parents=True, exist_ok=True)
        safe_extract_zip(zip_path, extract_dir)

        install_scripts = list(extract_dir.glob("**/install.sh"))
        if not install_scripts:
            err = "agy-powertools: install.sh not found in archive"
            log(err)
            return None, err
        install_dir = install_scripts[0].parent

        cand_plugin = json.loads((install_dir / "plugin.json").read_text(encoding="utf-8"))
        cand_pkg = json.loads((install_dir / "package.json").read_text(encoding="utf-8"))
        if cand_plugin.get("name") != "agy-powertools" or cand_pkg.get("version") != latest_ver:
            err = (
                f"agy-powertools: archive metadata mismatch "
                f"(name={cand_plugin.get('name')}, version={cand_pkg.get('version')})"
            )
            log(err)
            return None, err

        active_lock = has_active_powertools_lock()
        if active_lock:
            log(f"agy-powertools: skipping install because {active_lock} became active")
            return None, None

        inst = subprocess.run(
            ["/bin/sh", "./install.sh"],
            cwd=str(install_dir),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if inst.returncode != 0:
            err = f"agy-powertools: install.sh failed ({inst.returncode}): {inst.stderr.strip() or inst.stdout.strip()}"
            log(err)
            return None, err

    try:
        new_meta = json.loads(plugin_json_path.read_text(encoding="utf-8"))
        new_ver = str(new_meta.get("version", "")).strip()
    except Exception as exc:
        err = f"agy-powertools: post-install verification failed: {exc}"
        log(err)
        return None, err

    if new_ver != latest_ver:
        err = f"agy-powertools: post-install version mismatch (expected {latest_ver}, got {new_ver})"
        log(err)
        return None, err

    msg = f"agy-powertools: {local_ver} -> {new_ver}"
    log(f"Upgraded {msg}")
    return msg, None


def get_cua_local_version() -> str | None:
    if not CUA_BIN.exists():
        return None
    res = subprocess.run(
        [str(CUA_BIN), "--version"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if res.returncode != 0:
        return None
    m = re.search(r"(\d+\.\d+\.\d+)", res.stdout)
    return m.group(1) if m else None


def get_cua_latest_version() -> str | None:
    res = run_curl(["-fsSL", "--max-time", "20", "https://cua.ai/driver/_install-rust.sh"], timeout=25)
    if res.returncode == 0:
        m = re.search(
            r'^CUA_DRIVER_RS_BAKED_VERSION=["\']?v?(\d+\.\d+\.\d+)["\']?',
            res.stdout,
            re.MULTILINE,
        )
        if m:
            return m.group(1)
    # Fallback to cua-driver check-update --json --no-cache
    if CUA_BIN.exists():
        chk = subprocess.run(
            [str(CUA_BIN), "check-update", "--json", "--no-cache"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if chk.returncode == 0:
            try:
                data = json.loads(chk.stdout)
                latest = str(data.get("latest_version", "")).strip()
                if re.match(r"^\d+\.\d+\.\d+$", latest):
                    return latest
            except Exception:
                pass
    return None


def check_and_upgrade_cua_driver(dry_run: bool) -> tuple[str | None, str | None]:
    if not CUA_BIN.exists():
        log("cua-driver: binary not found, skipping")
        return None, None

    local_ver = get_cua_local_version()
    if not local_ver:
        err = "cua-driver: failed to read local version"
        log(err)
        return None, err

    latest_ver = get_cua_latest_version()
    if not latest_ver:
        log("cua-driver: transient network error resolving latest version")
        return None, None

    cmp_result = compare_semver(latest_ver, local_ver)
    if cmp_result is None:
        err = f"cua-driver: invalid version comparison latest={latest_ver!r} local={local_ver!r}"
        log(err)
        return None, err

    if cmp_result <= 0:
        log(f"cua-driver: up to date ({local_ver})")
        return None, None

    if dry_run:
        log(f"cua-driver: [dry-run] would upgrade {local_ver} -> {latest_ver}")
        return None, None

    inst = subprocess.run(
        [
            "/bin/bash",
            "-c",
            f"{CURL_BIN} -fsSL https://cua.ai/driver/install.sh | bash -s -- --no-connect --no-test --no-modify-path",
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if inst.returncode != 0:
        err = f"cua-driver: installer failed ({inst.returncode}): {inst.stderr.strip() or inst.stdout.strip()}"
        log(err)
        return None, err

    new_ver = get_cua_local_version()
    if not new_ver or (compare_semver(new_ver, latest_ver) or -1) < 0:
        err = f"cua-driver: post-install version verification failed (expected >= {latest_ver}, got {new_ver})"
        log(err)
        return None, err

    msg = f"cua-driver: {local_ver} -> {new_ver}"
    log(f"Upgraded {msg}")
    return msg, None


def send_macos_notification(title: str, body: str) -> None:
    if not Path(OSASCRIPT_BIN).exists():
        return
    try:
        script = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
        subprocess.run(
            [OSASCRIPT_BIN, "-e", script, title, body],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-update agy-powertools and cua-driver")
    parser.add_argument("--dry-run", action="store_true", help="Check versions without installing")
    parser.add_argument("--no-delay", action="store_true", help="Skip settle delay after Antigravity updates")
    args = parser.parse_args()

    ensure_path()
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    lock_f = LOCK_PATH.open("w", encoding="utf-8")
    try:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("Another agy-plugin-autoupdate instance is already running; skipping")
        return 0

    try:
        handle_antigravity_version(dry_run=args.dry_run, no_delay=args.no_delay)
        upgraded: list[str] = []
        errors: list[str] = []

        for fn in (check_and_upgrade_powertools, check_and_upgrade_cua_driver):
            try:
                up, err = fn(dry_run=args.dry_run)
                if up:
                    upgraded.append(up)
                if err:
                    errors.append(err)
            except Exception as exc:
                err_msg = f"{fn.__name__}: unexpected error: {exc}"
                log(err_msg)
                errors.append(err_msg)

        if not args.dry_run:
            if upgraded and not errors:
                send_macos_notification(
                    "Antigravity 插件已自动升级",
                    "; ".join(upgraded),
                )
            elif errors:
                summary = "; ".join(upgraded + errors) if upgraded else "; ".join(errors)
                send_macos_notification(
                    "Antigravity 插件自动升级出现异常",
                    summary[:200],
                )
    finally:
        try:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        lock_f.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
