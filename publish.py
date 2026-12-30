#!/usr/bin/env python3
"""Publish a generated daily news digest to GitHub Pages (mynews), Obsidian archive, and update the ledger.

Usage:
    publish.py <YYYY-MM-DD> <html_src_path> <md_src_path> [ledger_entries_json]
"""

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MYNEWS_DIR = Path.home() / "Src" / "mynews"
POSTS_DIR = MYNEWS_DIR / "posts"
OBSIDIAN_DIR = Path.home() / "Sync" / "Obsidian" / "news"
LEDGER_PATH = Path("/home/moriwaka/.orca/bots/bot/memory/news-ledger.jsonl")
LOCK_PATH = LEDGER_PATH.parent / ".news-ledger.lock"


def update_ledger(date_str: str, entries_path: Path) -> None:
    if not entries_path.is_file():
        raise FileNotFoundError(f"Ledger entries JSON not found: {entries_path}")
    new_entries = json.loads(entries_path.read_text(encoding="utf-8"))
    if not isinstance(new_entries, list):
        raise ValueError("Ledger entries JSON must be a list of objects")

    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not LEDGER_PATH.is_file():
        raise FileNotFoundError(f"Ledger file missing (will not substitute empty ledger): {LEDGER_PATH}")

    with open(LOCK_PATH, "w", encoding="utf-8") as lock_f:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
        try:
            existing = []
            for lineno, line in enumerate(LEDGER_PATH.read_text(encoding="utf-8").splitlines(), 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    existing.append(json.loads(line))
                except json.JSONDecodeError as e:
                    raise ValueError(f"Corrupted ledger line {lineno}: {e}") from e

            existing_keys = {(e.get("date", ""), e.get("title", "")) for e in existing}
            to_add = []
            for entry in new_entries:
                if not isinstance(entry, dict):
                    continue
                entry.setdefault("date", date_str)
                key = (entry.get("date", ""), entry.get("title", ""))
                if key not in existing_keys:
                    existing_keys.add(key)
                    to_add.append(entry)

            combined = existing + to_add
            fd, tmp_name = tempfile.mkstemp(prefix=".news-ledger-", suffix=".jsonl", dir=str(LEDGER_PATH.parent))
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as tf:
                    for obj in combined:
                        tf.write(json.dumps(obj, ensure_ascii=False) + "\n")

                # Re-read and verify temp file before replacing
                verified = [json.loads(l) for l in tmp_path.read_text(encoding="utf-8").splitlines() if l.strip()]
                if len(verified) != len(combined):
                    raise RuntimeError(f"Temp ledger verification failed: expected {len(combined)}, got {len(verified)}")

                os.replace(tmp_path, LEDGER_PATH)
            except Exception:
                if tmp_path.exists():
                    tmp_path.unlink()
                raise

            # Re-read final file to confirm
            final_records = [json.loads(l) for l in LEDGER_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
            if len(final_records) != len(combined):
                raise RuntimeError(f"Final ledger verification failed: expected {len(combined)}, got {len(final_records)}")
            print(f"Updated ledger: +{len(to_add)} entries (total {len(final_records)}) -> {LEDGER_PATH}")
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)


def main() -> int:
    if len(sys.argv) not in (4, 5):
        print(
            "Usage: publish.py <YYYY-MM-DD> <html_src_path> <md_src_path> [ledger_entries_json]",
            file=sys.stderr,
        )
        return 2

    date_str, html_src_arg, md_src_arg = sys.argv[1], sys.argv[2], sys.argv[3]
    ledger_arg = sys.argv[4] if len(sys.argv) == 5 else None

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        print(f"Invalid date format (expected YYYY-MM-DD): {date_str}", file=sys.stderr)
        return 2

    html_src = Path(html_src_arg).expanduser().resolve()
    md_src = Path(md_src_arg).expanduser().resolve()
    if not html_src.is_file():
        print(f"HTML source not found: {html_src}", file=sys.stderr)
        return 1
    if not md_src.is_file():
        print(f"Markdown source not found: {md_src}", file=sys.stderr)
        return 1

    if ledger_arg:
        update_ledger(date_str, Path(ledger_arg).expanduser().resolve())

    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    OBSIDIAN_DIR.mkdir(parents=True, exist_ok=True)

    html_dst = POSTS_DIR / f"{date_str}.html"
    md_dst = OBSIDIAN_DIR / f"{date_str}.md"

    shutil.copyfile(html_src, html_dst)
    shutil.copyfile(md_src, md_dst)
    print(f"Copied HTML -> {html_dst}")
    print(f"Copied Markdown -> {md_dst}")

    subprocess.run(
        [sys.executable, str(MYNEWS_DIR / "build_index.py")],
        cwd=str(MYNEWS_DIR),
        check=True,
    )

    subprocess.run(["git", "add", "-A"], cwd=str(MYNEWS_DIR), check=True)
    diff_res = subprocess.run(
        ["git", "diff", "--cached", "--quiet"],
        cwd=str(MYNEWS_DIR),
    )
    if diff_res.returncode == 0:
        print("No changes to commit in mynews.")
    else:
        subprocess.run(
            ["git", "commit", "-m", f"Add daily news digest for {date_str}"],
            cwd=str(MYNEWS_DIR),
            check=True,
        )
        subprocess.run(["git", "push"], cwd=str(MYNEWS_DIR), check=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
