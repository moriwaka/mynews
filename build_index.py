#!/usr/bin/env python3
"""Prune posts older than the latest 10 days and rebuild index.html."""

from pathlib import Path
import html
import re

ROOT = Path(__file__).resolve().parent
POSTS_DIR = ROOT / "posts"
KEEP_DAYS = 10

DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.html$")


def _format_fallback_title(date_str: str) -> str:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", date_str)
    if m:
        return f"{int(m.group(1))}年{int(m.group(2))}月{int(m.group(3))}日"
    return date_str


def extract_meta(text: str, date_str: str) -> tuple[str, str, int]:
    m_title = re.search(r"<title>(.*?)</title>", text, re.S | re.I)
    title = html.unescape(m_title.group(1)).strip() if m_title else _format_fallback_title(date_str)
    m_desc = re.search(r'<meta\s+name="description"\s+content="([^"]*)"', text, re.I)
    desc = html.unescape(m_desc.group(1)).strip() if m_desc else ""
    count = len(re.findall(r'<(?:article|div)\s+class="item"', text))
    return title, desc, count


def main() -> None:
    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    dated_files = []
    for p in POSTS_DIR.iterdir():
        if p.is_file():
            m = DATE_RE.match(p.name)
            if m:
                dated_files.append((m.group(1), p))

    dated_files.sort(key=lambda x: x[0], reverse=True)

    # Prune posts beyond the latest KEEP_DAYS
    for _, old_path in dated_files[KEEP_DAYS:]:
        old_path.unlink()
        print(f"Removed old post: {old_path.name}")

    kept = dated_files[:KEEP_DAYS]
    cards = []
    for date_str, path in kept:
        text = path.read_text(encoding="utf-8")
        title, desc, count = extract_meta(text, date_str)
        count_badge = f'<span class="badge">{count}件</span>' if count else ""
        desc_html = f'<p class="post-desc">{html.escape(desc)}</p>' if desc else ""
        cards.append(
            f"""      <a class="post-card" href="posts/{path.name}">
        <div class="post-head">
          <time datetime="{date_str}">{date_str}</time>
          {count_badge}
        </div>
        <h2>{html.escape(title)}</h2>
        {desc_html}
      </a>"""
        )

    cards_html = "\n".join(cards) if cards else '<p class="empty">まだ記事がありません。</p>'

    index_html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex, nofollow, noarchive">
<meta name="googlebot" content="noindex, nofollow, noarchive">
<title>mynews — テックニュースまとめ</title>
<style>
  :root {{
    --bg: #ffffff;
    --fg: #171717;
    --card: #fafafa;
    --muted: #6b7280;
    --border: #e5e5e5;
    --hover: #f4f4f5;
    --badge-bg: #f4f4f5;
    --badge-fg: #3f3f46;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0f1115;
      --fg: #eceef2;
      --card: #161920;
      --muted: #a1a8b8;
      --border: #2a303d;
      --hover: #1e222b;
      --badge-bg: #1e222b;
      --badge-fg: #e4e7ee;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0 auto;
    max-width: 820px;
    padding: 32px 18px 56px;
    background: var(--bg);
    color: var(--fg);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif;
    line-height: 1.65;
  }}
  header {{
    padding-bottom: 14px;
    margin-bottom: 22px;
    border-bottom: 1px solid var(--border);
  }}
  header h1 {{
    margin: 0 0 4px 0;
    font-size: 22px;
    font-weight: 700;
  }}
  header p {{
    margin: 0;
    font-size: 13px;
    color: var(--muted);
  }}
  .posts {{
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .post-card {{
    display: block;
    text-decoration: none;
    color: inherit;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px 18px;
    transition: background 0.15s;
  }}
  .post-card:hover {{
    background: var(--hover);
  }}
  .post-head {{
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 4px;
  }}
  time {{
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12.5px;
    color: var(--muted);
  }}
  .badge {{
    font-size: 11px;
    padding: 1px 7px;
    border-radius: 999px;
    background: var(--badge-bg);
    color: var(--badge-fg);
  }}
  .post-card h2 {{
    margin: 0 0 4px 0;
    font-size: 16px;
    font-weight: 650;
  }}
  .post-desc {{
    margin: 0;
    font-size: 13px;
    color: var(--muted);
  }}
  .empty {{
    color: var(--muted);
  }}
</style>
</head>
<body>
  <header>
    <h1>mynews</h1>
    <p>毎朝6時更新のテックニュースまとめ（過去{KEEP_DAYS}日分を保持）</p>
  </header>
  <main class="posts">
{cards_html}
  </main>
</body>
</html>
"""
    (ROOT / "index.html").write_text(index_html, encoding="utf-8")
    print(f"Built index.html with {len(kept)} post(s).")


if __name__ == "__main__":
    main()
