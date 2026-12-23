#!/usr/bin/env python3
"""Publish a generated daily news digest to GitHub Pages (mynews) and Obsidian archive.

Usage:
    python3 /home/moriwaka/Src/mynews/publish.py <YYYY-MM-DD> <html_src_path> <md_src_path>
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

MYNEWS_DIR = Path.home() / "Src" / "mynews"
POSTS_DIR = MYNEWS_DIR / "posts"
OBSIDIAN_DIR = Path.home() / "Sync" / "Obsidian" / "news"


def main() -> int:
    if len(sys.argv) != 4:
        print(
            "Usage: publish.py <YYYY-MM-DD> <html_src_path> <md_src_path>",
            file=sys.stderr,
        )
        return 2

    date_str, html_src_arg, md_src_arg = sys.argv[1], sys.argv[2], sys.argv[3]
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
