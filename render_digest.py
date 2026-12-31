#!/usr/bin/env python3
"""Validate structured daily news JSON and render unified HTML, Obsidian Markdown, and ledger entries.

Can be imported by publish.py or executed directly:
    render_digest.py <digest.json> [--date YYYY-MM-DD] [--html-out PATH] [--md-out PATH] [--ledger-out PATH]
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_TAGS = ["news", "tech-digest"]
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
YAML_SAFE_TAG_RE = re.compile(r"^[A-Za-z0-9_./-]+$")

HTML_CSS = """\
  :root {
    --background: #ffffff;
    --foreground: #171717;
    --card: #fafafa;
    --card-foreground: #171717;
    --muted: #f4f4f5;
    --muted-foreground: #52525b;
    --secondary: #f4f4f5;
    --secondary-foreground: #18181b;
    --accent: #e4e4e7;
    --accent-foreground: #18181b;
    --primary: #171717;
    --primary-foreground: #ffffff;
    --border: #e5e5e5;
    --radius: 8px;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --background: #0f1115;
      --foreground: #eceef2;
      --card: #161920;
      --card-foreground: #eceef2;
      --muted: #1e222b;
      --muted-foreground: #a1a8b8;
      --secondary: #1e222b;
      --secondary-foreground: #e4e7ee;
      --accent: #2a303d;
      --accent-foreground: #ffffff;
      --primary: #e4e7ee;
      --primary-foreground: #0f1115;
      --border: #2a303d;
    }
  }
  * { box-sizing: border-box; }
  body {
    max-width: 900px;
    margin: 0 auto;
    padding: 24px 18px 48px;
    background: var(--background);
    color: var(--foreground);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif;
    font-size: 14px;
    line-height: 1.7;
  }
  .top-nav {
    margin-bottom: 14px;
    font-size: 13px;
  }
  .top-nav a {
    color: var(--muted-foreground);
    text-decoration: none;
  }
  .top-nav a:hover {
    text-decoration: underline;
    color: var(--foreground);
  }
  .header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: baseline;
    gap: 8px 16px;
    padding-bottom: 14px;
    margin-bottom: 24px;
    border-bottom: 1px solid var(--border);
  }
  .header h1 {
    margin: 0;
    font-size: 28px;
    font-weight: 800;
    line-height: 1.25;
    letter-spacing: -0.01em;
  }
  .meta {
    font-size: 12.5px;
    color: var(--muted-foreground);
  }
  .section {
    margin-bottom: 28px;
  }
  .section-head {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: 0 0 12px 0;
    padding-bottom: 6px;
    border-bottom: 1px solid var(--border);
  }
  .section-head h2 {
    margin: 0;
    font-size: 16px;
    font-weight: 700;
  }
  .section-count {
    font-size: 11px;
    font-family: ui-monospace, monospace;
    padding: 1px 7px;
    border-radius: 999px;
    background: var(--secondary);
    color: var(--secondary-foreground);
  }
  .items {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .item {
    background: var(--card);
    color: var(--card-foreground);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 16px;
  }
  .item-title {
    margin: 0 0 8px 0;
    font-size: 15px;
    font-weight: 700;
    line-height: 1.45;
  }
  .item-summary {
    margin: 0 0 10px 0;
    font-size: 13.5px;
  }
  .item-summary:last-child {
    margin-bottom: 0;
  }
  .item-summary code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.9em;
    padding: 1px 4px;
    border-radius: 4px;
    background: var(--muted);
  }
  .links {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .src-link {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 12px;
    text-decoration: none;
    padding: 2px 8px;
    border-radius: 4px;
    background: var(--secondary);
    color: var(--secondary-foreground);
    border: 1px solid var(--border);
  }
  .src-link:hover {
    background: var(--accent);
    color: var(--accent-foreground);
  }"""


class DigestValidationError(ValueError):
    """Raised when structured digest JSON violates the schema."""


def parse_date_str(date_str: str) -> datetime:
    if not isinstance(date_str, str) or not DATE_RE.fullmatch(date_str):
        raise DigestValidationError(f"Invalid date format (expected YYYY-MM-DD): {date_str!r}")
    try:
        return datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError as exc:
        raise DigestValidationError(f"Invalid calendar date: {date_str!r}") from exc


def format_jp_date(date_str: str) -> str:
    dt = parse_date_str(date_str)
    return f"{dt.year}年{dt.month}月{dt.day}日"


def _require_non_empty_str(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DigestValidationError(f"{field} must be a non-empty string")
    return value.strip()


def _optional_str(value: Any, field: str, default: str = "") -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise DigestValidationError(f"{field} must be a string")
    return value.strip()


def _optional_str_list(value: Any, field: str) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise DigestValidationError(f"{field} must be a list of non-empty strings")
    return [v.strip() for v in value]


def validate_digest(data: Any, cli_date: str | None = None) -> dict[str, Any]:
    """Validate and normalize a structured digest dictionary."""
    if not isinstance(data, dict):
        raise DigestValidationError("Top-level digest JSON must be an object")

    json_date = data.get("date")
    if json_date is not None:
        json_date = _require_non_empty_str(json_date, "date")
        parse_date_str(json_date)
    if cli_date is not None:
        parse_date_str(cli_date)
    if json_date and cli_date and json_date != cli_date:
        raise DigestValidationError(f"Date mismatch between CLI ({cli_date}) and JSON ({json_date})")

    date_str = cli_date or json_date
    if not date_str:
        raise DigestValidationError("date is required (either in JSON 'date' or as CLI argument)")

    raw_sections = data.get("sections")
    if not isinstance(raw_sections, list) or not raw_sections:
        raise DigestValidationError("sections must be a non-empty list")

    sections: list[dict[str, Any]] = []
    for s_idx, raw_sec in enumerate(raw_sections):
        sec_path = f"sections[{s_idx}]"
        if not isinstance(raw_sec, dict):
            raise DigestValidationError(f"{sec_path} must be an object")
        sec_title = _require_non_empty_str(raw_sec.get("title"), f"{sec_path}.title")
        raw_items = raw_sec.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise DigestValidationError(f"{sec_path}.items must be a non-empty list")

        items: list[dict[str, Any]] = []
        for i_idx, raw_item in enumerate(raw_items):
            item_path = f"{sec_path}.items[{i_idx}]"
            if not isinstance(raw_item, dict):
                raise DigestValidationError(f"{item_path} must be an object")

            item_title = _require_non_empty_str(raw_item.get("title"), f"{item_path}.title")
            item_summary = _require_non_empty_str(raw_item.get("summary"), f"{item_path}.summary")

            raw_links = raw_item.get("links")
            if not isinstance(raw_links, list) or not raw_links:
                raise DigestValidationError(f"{item_path}.links must be a non-empty list")

            links: list[dict[str, str]] = []
            for l_idx, raw_link in enumerate(raw_links):
                link_path = f"{item_path}.links[{l_idx}]"
                if not isinstance(raw_link, dict):
                    raise DigestValidationError(f"{link_path} must be an object")
                label = _require_non_empty_str(raw_link.get("label"), f"{link_path}.label")
                url = _require_non_empty_str(raw_link.get("url"), f"{link_path}.url")
                if not (url.startswith("https://") or url.startswith("http://")):
                    raise DigestValidationError(f"{link_path}.url must start with http:// or https://: {url!r}")
                links.append({"label": label, "url": url})

            topic_key = _optional_str(raw_item.get("topic_key"), f"{item_path}.topic_key")
            identifiers = _optional_str_list(raw_item.get("identifiers"), f"{item_path}.identifiers")
            urls = _optional_str_list(raw_item.get("urls"), f"{item_path}.urls")
            update_note = _optional_str(raw_item.get("update_note"), f"{item_path}.update_note")
            related_date = _optional_str(raw_item.get("related_date"), f"{item_path}.related_date")

            items.append(
                {
                    "title": item_title,
                    "summary": item_summary,
                    "links": links,
                    "topic_key": topic_key or item_title,
                    "identifiers": identifiers if identifiers is not None else [],
                    "urls": urls if urls is not None else [lnk["url"] for lnk in links],
                    "update_note": update_note,
                    "related_date": related_date,
                }
            )

        sections.append({"title": sec_title, "items": items})

    description = _optional_str(data.get("description"), "description")
    if not description:
        description = " / ".join(sec["title"] for sec in sections)

    tags = _optional_str_list(data.get("tags"), "tags")
    if tags is None:
        tags = list(DEFAULT_TAGS)

    raw_ledger = data.get("ledger")
    ledger_override: list[dict[str, Any]] | None = None
    if raw_ledger is not None:
        if not isinstance(raw_ledger, list) or not all(isinstance(e, dict) for e in raw_ledger):
            raise DigestValidationError("ledger must be a list of objects")
        ledger_override = raw_ledger

    return {
        "date": date_str,
        "description": description,
        "tags": tags,
        "sections": sections,
        "ledger": ledger_override,
    }


def load_digest(json_path: Path, cli_date: str | None = None) -> dict[str, Any]:
    if not json_path.is_file():
        raise FileNotFoundError(f"Digest JSON not found: {json_path}")
    try:
        raw = json.loads(json_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DigestValidationError(f"Invalid JSON in {json_path}: {exc}") from exc
    return validate_digest(raw, cli_date=cli_date)


def _format_html_inline(text: str) -> str:
    escaped = html.escape(text, quote=False)
    return INLINE_CODE_RE.sub(r"<code>\1</code>", escaped)


def _render_summary_html(summary: str) -> str:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", summary) if p.strip()]
    rendered = []
    for para in paragraphs:
        lines = [_format_html_inline(line) for line in para.splitlines()]
        body = "<br>\n          ".join(lines)
        rendered.append(f'        <p class="item-summary">{body}</p>')
    return "\n".join(rendered)


def render_html(digest: dict[str, Any]) -> str:
    """Render unified HTML page matching the mynews card design and Reader View structure."""
    date_str = digest["date"]
    jp_date = format_jp_date(date_str)
    description = digest["description"]
    sections = digest["sections"]
    total_items = sum(len(sec["items"]) for sec in sections)

    section_blocks: list[str] = []
    for sec in sections:
        sec_title_html = html.escape(sec["title"], quote=False)
        item_blocks: list[str] = []
        for item in sec["items"]:
            item_title_html = html.escape(item["title"], quote=False)
            summary_html = _render_summary_html(item["summary"])
            link_lines = [
                f'          <a class="src-link" href="{html.escape(lnk["url"], quote=True)}" '
                f'target="_blank" rel="noopener noreferrer">{html.escape(lnk["label"], quote=False)}</a>'
                for lnk in item["links"]
            ]
            links_block = (
                '        <div class="links">\n'
                + "\n".join(link_lines)
                + "\n        </div>"
            )
            item_blocks.append(
                "      <div class=\"item\">\n"
                f"        <h3 class=\"item-title\">{item_title_html}</h3>\n"
                f"{summary_html}\n"
                f"{links_block}\n"
                "      </div>"
            )

        items_html = "\n\n".join(item_blocks)
        section_blocks.append(
            "  <section class=\"section\">\n"
            "    <div class=\"section-head\">\n"
            f"      <h2>{sec_title_html}</h2>\n"
            f"      <span class=\"section-count\">{len(sec['items'])}</span>\n"
            "    </div>\n"
            "    <div class=\"items\">\n\n"
            f"{items_html}\n\n"
            "    </div>\n"
            "  </section>"
        )

    sections_html = "\n\n".join(section_blocks)

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex, nofollow, noarchive">
<meta name="googlebot" content="noindex, nofollow, noarchive">
<meta name="description" content="{html.escape(description, quote=True)}">
<title>{html.escape(jp_date, quote=False)}</title>
<style>
{HTML_CSS}
</style>
</head>
<body>
<main>
<article>
  <nav class="top-nav"><a href="../index.html">← ニュース一覧へ戻る</a></nav>
  <header class="header">
    <h1>{html.escape(jp_date, quote=False)}</h1>
    <div class="meta">全{total_items}件</div>
  </header>

{sections_html}
</article>
</main>
</body>
</html>
"""


def _format_yaml_tag(tag: str) -> str:
    if YAML_SAFE_TAG_RE.fullmatch(tag):
        return tag
    return json.dumps(tag, ensure_ascii=False)


def _format_md_link(label: str, url: str) -> str:
    safe_label = label.replace("[", r"\[").replace("]", r"\]")
    if any(ch in url for ch in (" ", "(", ")", "<", ">")):
        return f"[{safe_label}](<{url}>)"
    return f"[{safe_label}]({url})"


def render_markdown(digest: dict[str, Any]) -> str:
    """Render Obsidian-compatible Markdown without primary source dates."""
    date_str = digest["date"]
    jp_date = format_jp_date(date_str)
    tags_yaml = ", ".join(_format_yaml_tag(t) for t in digest["tags"])

    lines: list[str] = [
        "---",
        f"date: {date_str}",
        f"tags: [{tags_yaml}]",
        "---",
        "",
        f"# {jp_date}",
    ]

    for sec in digest["sections"]:
        sec_title = re.sub(r"\s+", " ", sec["title"]).strip()
        lines.extend(["", f"## {sec_title}"])
        for item in sec["items"]:
            item_title = re.sub(r"\s+", " ", item["title"]).strip()
            link_str = " / ".join(_format_md_link(lnk["label"], lnk["url"]) for lnk in item["links"])
            lines.extend(
                [
                    "",
                    f"### {item_title}",
                    "",
                    item["summary"].strip(),
                    "",
                    f"- 出典: {link_str}",
                ]
            )

    return "\n".join(lines) + "\n"


def extract_ledger_entries(digest: dict[str, Any]) -> list[dict[str, Any]]:
    """Build news-ledger.jsonl entries from a validated digest."""
    date_str = digest["date"]
    if digest.get("ledger") is not None:
        entries = []
        for entry in digest["ledger"]:
            item_copy = dict(entry)
            item_copy.setdefault("date", date_str)
            entries.append(item_copy)
        return entries

    entries = []
    for sec in digest["sections"]:
        for item in sec["items"]:
            entries.append(
                {
                    "date": date_str,
                    "title": item["title"],
                    "topic_key": item["topic_key"],
                    "identifiers": list(item["identifiers"]),
                    "urls": list(item["urls"]),
                    "update_note": item["update_note"],
                    "related_date": item["related_date"],
                }
            )
    return entries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render unified HTML and Obsidian Markdown from structured digest JSON."
    )
    parser.add_argument("json_path", help="Path to structured digest JSON")
    parser.add_argument("--date", help="Optional YYYY-MM-DD date override/check")
    parser.add_argument("--html-out", help="Output path for rendered HTML")
    parser.add_argument("--md-out", help="Output path for rendered Markdown")
    parser.add_argument("--ledger-out", help="Output path for extracted ledger JSON")
    args = parser.parse_args(argv)

    try:
        digest = load_digest(Path(args.json_path).expanduser().resolve(), cli_date=args.date)
    except (FileNotFoundError, DigestValidationError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    html_content = render_html(digest)
    md_content = render_markdown(digest)
    ledger_entries = extract_ledger_entries(digest)

    if args.html_out:
        out = Path(args.html_out).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html_content, encoding="utf-8")
        print(f"Wrote HTML -> {out}")
    if args.md_out:
        out = Path(args.md_out).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md_content, encoding="utf-8")
        print(f"Wrote Markdown -> {out}")
    if args.ledger_out:
        out = Path(args.ledger_out).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(ledger_entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote ledger JSON ({len(ledger_entries)} entries) -> {out}")

    if not (args.html_out or args.md_out or args.ledger_out):
        total = sum(len(s["items"]) for s in digest["sections"])
        print(
            f"Valid digest for {digest['date']} ({format_jp_date(digest['date'])}): "
            f"{len(digest['sections'])} sections, {total} items"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
