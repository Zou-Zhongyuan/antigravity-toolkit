#!/usr/bin/env python3
"""Read-only helper to inspect downloaded files in Mac WeChat local storage.

Never opens, copies, or decrypts WeChat SQLite (.db) databases or interacts with
the WeChat process. Only uses os.walk and os.stat on downloaded file folders.
"""

from __future__ import annotations

import argparse
import datetime
import glob
import json
import os
import sys
import time
from typing import Iterable


IGNORED_SUFFIXES = (".tmp", ".part", ".crdownload", ".download", ".db", ".db-wal", ".db-shm")


def discover_file_roots() -> list[str]:
    """Locate Mac WeChat 4.x and 3.x downloaded file directories."""
    base = os.path.expanduser("~/Library/Containers/com.tencent.xinWeChat/Data")
    patterns = [
        os.path.join(base, "Documents", "xwechat_files", "*", "msg", "file"),
        os.path.join(
            base,
            "Library",
            "Application Support",
            "com.tencent.xinWeChat",
            "*",
            "*",
            "Message",
            "MessageTemp",
            "*",
            "File",
        ),
    ]
    roots: list[str] = []
    for pattern in patterns:
        for match in sorted(glob.glob(pattern)):
            if os.path.isdir(match) and match not in roots:
                roots.append(match)
    return roots


def format_size(size_bytes: int) -> str:
    """Format byte size into a human-readable string."""
    units = ("B", "KB", "MB", "GB")
    size = float(size_bytes)
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size_bytes} B"


def parse_extensions(ext_arg: str | None) -> set[str]:
    """Normalize comma-separated extensions into lowercase dot-prefixed suffixes."""
    if not ext_arg:
        return set()
    result = set()
    for raw in ext_arg.split(","):
        cleaned = raw.strip().lower()
        if not cleaned:
            continue
        result.add(cleaned if cleaned.startswith(".") else f".{cleaned}")
    return result


def iter_wechat_files(roots: Iterable[str], extensions: set[str]) -> Iterable[dict]:
    """Yield metadata dicts for non-empty, non-hidden downloaded files."""
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for filename in filenames:
                if filename.startswith("."):
                    continue
                lower_name = filename.lower()
                if lower_name.endswith(IGNORED_SUFFIXES):
                    continue
                if extensions and not any(lower_name.endswith(ext) for ext in extensions):
                    continue
                full_path = os.path.join(dirpath, filename)
                try:
                    st = os.stat(full_path)
                except OSError:
                    continue
                if st.st_size <= 0:
                    continue
                rel_path = os.path.relpath(full_path, root)
                mtime = st.st_mtime
                yield {
                    "name": filename,
                    "path": full_path,
                    "rel_path": rel_path,
                    "root": root,
                    "size": st.st_size,
                    "size_human": format_size(st.st_size),
                    "mtime": mtime,
                    "modified": datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M"),
                }


def print_entries(entries: list[dict], as_json: bool) -> None:
    """Render file entries either as JSON or aligned text lines."""
    if as_json:
        print(json.dumps(entries, ensure_ascii=False, indent=2))
        return
    if not entries:
        print("No matching files found.")
        return
    for item in entries:
        print(f"{item['modified']} | {item['size_human']:>9} | {item['name']} | {item['path']}")


def cmd_stats(roots: list[str], as_json: bool) -> int:
    """Print root directories, latest monthly folders, and total file count."""
    summary = []
    for root in roots:
        try:
            subdirs = sorted(
                d for d in os.listdir(root)
                if not d.startswith(".") and os.path.isdir(os.path.join(root, d))
            )
        except OSError:
            subdirs = []
        count = sum(1 for _ in iter_wechat_files([root], set()))
        summary.append(
            {
                "root": root,
                "subdirs_count": len(subdirs),
                "latest_subdirs": subdirs[-5:],
                "total_files": count,
            }
        )
    if as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    if not summary:
        print("No Mac WeChat file directories found.")
        return 0
    for item in summary:
        print(f"Root: {item['root']}")
        print(f"  Subdirs ({item['subdirs_count']}): {', '.join(item['latest_subdirs']) or '(none)'}")
        print(f"  Total files: {item['total_files']}")
    return 0


def cmd_recent(roots: list[str], limit: int, days: int, ext: str | None, as_json: bool) -> int:
    """List recently modified downloaded files sorted newest-first."""
    extensions = parse_extensions(ext)
    cutoff = time.time() - days * 86400 if days > 0 else 0.0
    items = [
        item for item in iter_wechat_files(roots, extensions)
        if cutoff == 0.0 or item["mtime"] >= cutoff
    ]
    items.sort(key=lambda x: x["mtime"], reverse=True)
    print_entries(items[:limit], as_json)
    return 0


def cmd_search(roots: list[str], keyword: str, limit: int, ext: str | None, as_json: bool) -> int:
    """Search downloaded files by case-insensitive substring on name or relative path."""
    extensions = parse_extensions(ext)
    needle = keyword.lower()
    items = [
        item for item in iter_wechat_files(roots, extensions)
        if needle in item["name"].lower() or needle in item["rel_path"].lower()
    ]
    items.sort(key=lambda x: x["mtime"], reverse=True)
    print_entries(items[:limit], as_json)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read-only Mac WeChat downloaded file helper.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_stats = subparsers.add_parser("stats", help="Show discovered roots and file counts.")
    p_stats.add_argument("--json", action="store_true", help="Output JSON.")

    p_recent = subparsers.add_parser("recent", help="List recent downloaded files.")
    p_recent.add_argument("--limit", type=int, default=20, help="Max results (default: 20).")
    p_recent.add_argument("--days", type=int, default=30, help="Days lookback; 0 for all (default: 30).")
    p_recent.add_argument("--ext", type=str, default=None, help="Comma-separated extensions, e.g. pdf,docx.")
    p_recent.add_argument("--json", action="store_true", help="Output JSON.")

    p_search = subparsers.add_parser("search", help="Search files by keyword.")
    p_search.add_argument("keyword", type=str, help="Case-insensitive keyword.")
    p_search.add_argument("--limit", type=int, default=20, help="Max results (default: 20).")
    p_search.add_argument("--ext", type=str, default=None, help="Comma-separated extensions, e.g. pdf,docx.")
    p_search.add_argument("--json", action="store_true", help="Output JSON.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    roots = discover_file_roots()
    if not roots:
        if getattr(args, "json", False):
            print("[]")
        else:
            print("No Mac WeChat file directories found.", file=sys.stderr)
        return 1 if args.command != "stats" else 0

    if args.command == "stats":
        return cmd_stats(roots, args.json)
    if args.command == "recent":
        return cmd_recent(roots, args.limit, args.days, args.ext, args.json)
    if args.command == "search":
        return cmd_search(roots, args.keyword, args.limit, args.ext, args.json)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
