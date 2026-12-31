#!/usr/bin/env python3
"""Publish a daily news digest to GitHub Pages (mynews), Obsidian archive, and update the ledger.

Usage (structured JSON mode — recommended):
    publish.py <digest.json> [options]
    publish.py <YYYY-MM-DD> <digest.json> [options]
    publish.py --json <digest.json> [--date YYYY-MM-DD] [options]

Usage (legacy HTML/Markdown mode — backward compatible):
    publish.py <YYYY-MM-DD> <html_src_path> <md_src_path> [ledger_entries_json] [options]
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

MYNEWS_DIR = Path(__file__).resolve().parent
POSTS_DIR = MYNEWS_DIR / "posts"
OBSIDIAN_DIR = Path.home() / "Sync" / "Obsidian" / "news"
LEDGER_PATH = Path("/home/moriwaka/.orca/bots/bot/memory/news-ledger.jsonl")
LOCK_PATH = LEDGER_PATH.parent / ".news-ledger.lock"

if str(MYNEWS_DIR) not in sys.path:
    sys.path.insert(0, str(MYNEWS_DIR))

import render_digest  # noqa: E402


def update_ledger_entries(
    date_str: str,
    new_entries: list[dict[str, Any]],
    ledger_path: Path = LEDGER_PATH,
    lock_path: Path | None = None,
) -> tuple[int, int]:
    """Atomically append deduplicated entries to news-ledger.jsonl."""
    if not isinstance(new_entries, list):
        raise ValueError("Ledger entries must be a list of objects")

    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    if not ledger_path.is_file():
        raise FileNotFoundError(f"Ledger file missing (will not substitute empty ledger): {ledger_path}")

    resolved_lock = lock_path or (ledger_path.parent / ".news-ledger.lock")

    with open(resolved_lock, "w", encoding="utf-8") as lock_f:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
        try:
            existing = []
            for lineno, line in enumerate(ledger_path.read_text(encoding="utf-8").splitlines(), 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    existing.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Corrupted ledger line {lineno}: {exc}") from exc

            existing_keys = {(e.get("date", ""), e.get("title", "")) for e in existing}
            to_add = []
            for entry in new_entries:
                if not isinstance(entry, dict):
                    continue
                entry_copy = dict(entry)
                entry_copy.setdefault("date", date_str)
                key = (entry_copy.get("date", ""), entry_copy.get("title", ""))
                if key not in existing_keys:
                    existing_keys.add(key)
                    to_add.append(entry_copy)

            combined = existing + to_add
            fd, tmp_name = tempfile.mkstemp(prefix=".news-ledger-", suffix=".jsonl", dir=str(ledger_path.parent))
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as tf:
                    for obj in combined:
                        tf.write(json.dumps(obj, ensure_ascii=False) + "\n")

                verified = [json.loads(l) for l in tmp_path.read_text(encoding="utf-8").splitlines() if l.strip()]
                if len(verified) != len(combined):
                    raise RuntimeError(f"Temp ledger verification failed: expected {len(combined)}, got {len(verified)}")

                os.replace(tmp_path, ledger_path)
            except Exception:
                if tmp_path.exists():
                    tmp_path.unlink()
                raise

            final_records = [json.loads(l) for l in ledger_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            if len(final_records) != len(combined):
                raise RuntimeError(f"Final ledger verification failed: expected {len(combined)}, got {len(final_records)}")
            print(f"Updated ledger: +{len(to_add)} entries (total {len(final_records)}) -> {ledger_path}")
            return len(to_add), len(final_records)
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)


def load_ledger_file(entries_path: Path) -> list[dict[str, Any]]:
    if not entries_path.is_file():
        raise FileNotFoundError(f"Ledger entries JSON not found: {entries_path}")
    entries = json.loads(entries_path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError("Ledger entries JSON must be a list of objects")
    return entries


def update_ledger(date_str: str, entries_path: Path) -> None:
    """Backward-compatible wrapper that updates the ledger from a JSON file."""
    entries = load_ledger_file(entries_path)
    update_ledger_entries(date_str, entries, ledger_path=LEDGER_PATH, lock_path=LOCK_PATH)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Publish a daily news digest from structured JSON or pre-rendered HTML/Markdown.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Modes:\n"
            "  JSON mode (recommended):\n"
            "    publish.py <digest.json>\n"
            "    publish.py <YYYY-MM-DD> <digest.json>\n"
            "    publish.py --json <digest.json> [--date YYYY-MM-DD]\n\n"
            "  Legacy mode (backward compatible):\n"
            "    publish.py <YYYY-MM-DD> <html_src_path> <md_src_path> [ledger_entries_json]"
        ),
    )
    parser.add_argument("--json", dest="json_path", help="Structured digest JSON input path")
    parser.add_argument("--date", dest="date_str", help="Digest date in YYYY-MM-DD format")
    parser.add_argument("--ledger", dest="ledger_path", help="Optional override ledger entries JSON path")
    parser.add_argument("--no-ledger", action="store_true", help="Skip updating news-ledger.jsonl")
    parser.add_argument("--dry-run", action="store_true", help="Validate and render without modifying posts, Obsidian, ledger, or git")
    parser.add_argument("--out-dir", help="Write rendered HTML/Markdown (and ledger JSON in dry-run) to this directory")
    parser.add_argument("--html-out", help="Write rendered HTML to this path")
    parser.add_argument("--md-out", help="Write rendered Markdown to this path")
    parser.add_argument("--no-git", action="store_true", help="Skip git add/commit/push in mynews")
    parser.add_argument("--no-push", action="store_true", help="Commit locally in mynews without git push")
    parser.add_argument("positional", nargs="*", help="Positional arguments for JSON or legacy mode")
    return parser


def _write_optional_outputs(
    date_str: str,
    html_text: str,
    md_text: str,
    ledger_entries: list[dict[str, Any]] | None,
    *,
    out_dir: str | None,
    html_out: str | None,
    md_out: str | None,
    write_ledger_preview: bool,
) -> None:
    if out_dir:
        out_path = Path(out_dir).expanduser().resolve()
        out_path.mkdir(parents=True, exist_ok=True)
        h_dst = out_path / f"{date_str}.html"
        m_dst = out_path / f"{date_str}.md"
        h_dst.write_text(html_text, encoding="utf-8")
        m_dst.write_text(md_text, encoding="utf-8")
        print(f"Wrote preview HTML -> {h_dst}")
        print(f"Wrote preview Markdown -> {m_dst}")
        if write_ledger_preview and ledger_entries is not None:
            l_dst = out_path / f"{date_str}-ledger.json"
            l_dst.write_text(json.dumps(ledger_entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"Wrote preview ledger JSON ({len(ledger_entries)} entries) -> {l_dst}")

    if html_out:
        h_dst = Path(html_out).expanduser().resolve()
        h_dst.parent.mkdir(parents=True, exist_ok=True)
        h_dst.write_text(html_text, encoding="utf-8")
        print(f"Wrote HTML -> {h_dst}")

    if md_out:
        m_dst = Path(md_out).expanduser().resolve()
        m_dst.parent.mkdir(parents=True, exist_ok=True)
        m_dst.write_text(md_text, encoding="utf-8")
        print(f"Wrote Markdown -> {m_dst}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    pos = args.positional

    mode: str
    cli_date: str | None = args.date_str
    json_arg: str | None = args.json_path
    html_src_arg: str | None = None
    md_src_arg: str | None = None
    ledger_arg: str | None = args.ledger_path

    if json_arg is not None:
        if len(pos) > 1:
            parser.error("Too many positional arguments with --json")
        if len(pos) == 1:
            if cli_date is not None:
                parser.error("Date specified both as positional argument and --date")
            cli_date = pos[0]
        mode = "json"
    elif len(pos) == 1:
        mode = "json"
        json_arg = pos[0]
    elif len(pos) == 2:
        mode = "json"
        if cli_date is not None:
            parser.error("Date specified both as positional argument and --date")
        cli_date, json_arg = pos[0], pos[1]
    elif len(pos) in (3, 4):
        mode = "legacy"
        if cli_date is not None:
            parser.error("Date specified both as positional argument and --date")
        cli_date, html_src_arg, md_src_arg = pos[0], pos[1], pos[2]
        if len(pos) == 4:
            if ledger_arg is not None:
                parser.error("Ledger specified both as positional argument and --ledger")
            ledger_arg = pos[3]
    else:
        parser.print_usage(sys.stderr)
        return 2

    html_text: str
    md_text: str
    ledger_entries: list[dict[str, Any]] | None = None

    if mode == "json":
        assert json_arg is not None
        try:
            digest = render_digest.load_digest(Path(json_arg).expanduser().resolve(), cli_date=cli_date)
        except (FileNotFoundError, render_digest.DigestValidationError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        date_str = digest["date"]
        html_text = render_digest.render_html(digest)
        md_text = render_digest.render_markdown(digest)

        if not args.no_ledger:
            if ledger_arg:
                try:
                    ledger_entries = load_ledger_file(Path(ledger_arg).expanduser().resolve())
                except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
                    print(f"Error: {exc}", file=sys.stderr)
                    return 1
            else:
                ledger_entries = render_digest.extract_ledger_entries(digest)
    else:
        assert cli_date is not None and html_src_arg is not None and md_src_arg is not None
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cli_date):
            print(f"Invalid date format (expected YYYY-MM-DD): {cli_date}", file=sys.stderr)
            return 2
        date_str = cli_date

        html_src = Path(html_src_arg).expanduser().resolve()
        md_src = Path(md_src_arg).expanduser().resolve()
        if not html_src.is_file():
            print(f"HTML source not found: {html_src}", file=sys.stderr)
            return 1
        if not md_src.is_file():
            print(f"Markdown source not found: {md_src}", file=sys.stderr)
            return 1

        html_text = html_src.read_text(encoding="utf-8")
        md_text = md_src.read_text(encoding="utf-8")

        if ledger_arg and not args.no_ledger:
            try:
                ledger_entries = load_ledger_file(Path(ledger_arg).expanduser().resolve())
            except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1

    _write_optional_outputs(
        date_str,
        html_text,
        md_text,
        ledger_entries,
        out_dir=args.out_dir,
        html_out=args.html_out,
        md_out=args.md_out,
        write_ledger_preview=args.dry_run,
    )

    if args.dry_run:
        item_count = len(re.findall(r'<(?:article|div)\s+class="item"', html_text))
        ledger_count = len(ledger_entries) if ledger_entries is not None else 0
        print(
            f"[dry-run] mode={mode} date={date_str} items={item_count} "
            f"ledger_entries={ledger_count} "
            f"html_dst={POSTS_DIR / f'{date_str}.html'} "
            f"md_dst={OBSIDIAN_DIR / f'{date_str}.md'}"
        )
        return 0

    if ledger_entries is not None:
        update_ledger_entries(date_str, ledger_entries, ledger_path=LEDGER_PATH, lock_path=LOCK_PATH)

    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    OBSIDIAN_DIR.mkdir(parents=True, exist_ok=True)

    html_dst = POSTS_DIR / f"{date_str}.html"
    md_dst = OBSIDIAN_DIR / f"{date_str}.md"

    if mode == "legacy" and html_src_arg and md_src_arg:
        shutil.copyfile(Path(html_src_arg).expanduser().resolve(), html_dst)
        shutil.copyfile(Path(md_src_arg).expanduser().resolve(), md_dst)
        print(f"Copied HTML -> {html_dst}")
        print(f"Copied Markdown -> {md_dst}")
    else:
        html_dst.write_text(html_text, encoding="utf-8")
        md_dst.write_text(md_text, encoding="utf-8")
        print(f"Generated HTML -> {html_dst}")
        print(f"Generated Markdown -> {md_dst}")

    subprocess.run(
        [sys.executable, str(MYNEWS_DIR / "build_index.py")],
        cwd=str(MYNEWS_DIR),
        check=True,
    )

    if args.no_git:
        print("Skipped git operations (--no-git).")
        return 0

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
        if args.no_push:
            print("Skipped git push (--no-push).")
        else:
            subprocess.run(["git", "push"], cwd=str(MYNEWS_DIR), check=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
