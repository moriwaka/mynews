#!/usr/bin/env python3
"""Fetch HN Top 50 + RSS/Atom feeds since last run, plus article lead excerpts."""

import argparse
import html
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

JST = timezone(timedelta(hours=9))
DEFAULT_STATE = Path("/home/moriwaka/.orca/bots/bot/memory/news-state.md")
CACHE_DIR = Path("/home/moriwaka/.orca/bots/bot/.cache")
DEFAULT_OUT = CACHE_DIR / "mynews_fetched.json"
DEFAULT_URLS_FILE = CACHE_DIR / "mynews_urls.txt"
DEFAULT_PRIMARY_OUT = CACHE_DIR / "mynews_primary.json"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36"

RSS_FEEDS = {
    "GIGAZINE": "https://gigazine.net/news/rss_2.0/",
    "LWN": "https://lwn.net/headlines/rss",
    "Phoronix": "https://www.phoronix.com/rss.php",
    "xkcd": "https://xkcd.com/rss.xml",
    "p2ptk": "https://p2ptk.org/feed",
}
ATOM_FEEDS = {
    "SimonWillison": "https://simonwillison.net/atom/everything/",
}


def fetch_bytes(url: str, timeout: int = 12, limit: int | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit) if limit else r.read()


def strip_tags(s: str) -> str:
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def read_last_run(state_path: Path) -> datetime:
    now = datetime.now(JST)
    if state_path.exists():
        text = state_path.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"Last run:\s*(\S+)", text)
        if m:
            try:
                dt = datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=JST)
                return dt
            except Exception:
                pass
    return now - timedelta(hours=24)


def parse_dt(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except Exception:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def grab_excerpt(url: str) -> dict:
    try:
        raw = fetch_bytes(url, timeout=8, limit=120000).decode("utf-8", errors="ignore")
        m_desc = re.search(
            r'<meta[^>]+(?:name=["\']description["\']|property=["\']og:description["\'])[^>]+content=["\']([^"\']+)["\']',
            raw,
            re.I,
        )
        if not m_desc:
            m_desc = re.search(
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:name=["\']description["\']|property=["\']og:description["\'])',
                raw,
                re.I,
            )
        meta = html.unescape(m_desc.group(1)).strip()[:300] if m_desc else ""
        body = re.sub(r"<(script|style|nav|header|footer|aside)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
        paras = [
            re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", p))).strip()
            for p in re.findall(r"<p[^>]*>(.*?)</p>", body, flags=re.S | re.I)
        ]
        paras = [p for p in paras if len(p) > 40][:3]
        return {"meta": meta, "excerpt": " || ".join(paras)[:500]}
    except Exception as e:
        return {"meta": "", "excerpt": "", "error": str(e)}


def fetch_hn_top50(with_excerpts: bool = True) -> list[dict]:
    ids = json.loads(fetch_bytes("https://hacker-news.firebaseio.com/v0/topstories.json"))[:50]

    def get_item(idx_id):
        idx, i = idx_id
        try:
            d = json.loads(fetch_bytes(f"https://hacker-news.firebaseio.com/v0/item/{i}.json"))
            item_id = d.get("id")
            hn_url = f"https://news.ycombinator.com/item?id={item_id}"
            url = d.get("url") or hn_url
            entry = {
                "rank": idx,
                "id": item_id,
                "title": d.get("title", ""),
                "url": url,
                "hn_url": hn_url,
                "score": d.get("score", 0),
                "descendants": d.get("descendants", 0),
                "type": d.get("type", ""),
            }
            if with_excerpts and url != hn_url:
                entry.update(grab_excerpt(url))
            return entry
        except Exception as e:
            return {"rank": idx, "id": i, "error": str(e)}

    with ThreadPoolExecutor(max_workers=15) as ex:
        items = list(ex.map(get_item, enumerate(ids, 1)))
    return sorted(items, key=lambda x: x["rank"])


def fetch_rss(name: str, url: str, cutoff: datetime) -> list[dict]:
    out = []
    try:
        root = ET.fromstring(fetch_bytes(url))
        ns = {"dc": "http://purl.org/dc/elements/1.1/"}
        for it in root.findall(".//item"):
            pub = (it.findtext("pubDate") or it.findtext("dc:date", namespaces=ns) or "").strip()
            dt = parse_dt(pub)
            if dt and dt < cutoff:
                continue
            raw_desc = it.findtext("description") or ""
            out.append(
                {
                    "source": name,
                    "published": dt.astimezone(JST).isoformat() if dt else pub,
                    "title": (it.findtext("title") or "").strip(),
                    "url": (it.findtext("link") or "").strip(),
                    "description": strip_tags(raw_desc)[:500],
                    "raw_description": raw_desc[:500] if name == "xkcd" else "",
                }
            )
    except Exception as e:
        out.append({"source": name, "error": str(e)})
    return out


def fetch_atom(name: str, url: str, cutoff: datetime) -> list[dict]:
    out = []
    try:
        root = ET.fromstring(fetch_bytes(url))
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for e in root.findall("a:entry", ns):
            pub = (e.findtext("a:updated", namespaces=ns) or e.findtext("a:published", namespaces=ns) or "").strip()
            dt = parse_dt(pub)
            if dt and dt < cutoff:
                continue
            link_el = e.find("a:link", ns)
            link = link_el.attrib.get("href", "") if link_el is not None else ""
            raw_desc = e.findtext("a:summary", namespaces=ns) or e.findtext("a:content", namespaces=ns) or ""
            out.append(
                {
                    "source": name,
                    "published": dt.astimezone(JST).isoformat() if dt else pub,
                    "title": (e.findtext("a:title", namespaces=ns) or "").strip(),
                    "url": link,
                    "description": strip_tags(raw_desc)[:500],
                }
            )
    except Exception as e:
        out.append({"source": name, "error": str(e)})
    return out


def fetch_url_detail(url: str) -> dict:
    """Fetch a page for primary-source verification: title, published date, text, and outbound links."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=12) as r:
            final_url = r.geturl()
            raw = r.read(250000).decode("utf-8", errors="ignore")
        m_title = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
        title = strip_tags(m_title.group(1)) if m_title else ""
        m_pub = re.search(
            r'(?:article:published_time|datePublished|publish_date|pubdate)["\'][^>]*content=["\']([^"\']+)["\']',
            raw,
            re.I,
        )
        if not m_pub:
            m_pub = re.search(r'"datePublished"\s*:\s*"([^"]+)"', raw, re.I)
        if not m_pub:
            m_pub = re.search(r'<time[^>]+datetime=["\']([^"\']+)["\']', raw, re.I)
        published = m_pub.group(1).strip() if m_pub else ""

        m_desc = re.search(
            r'<meta[^>]+(?:name=["\']description["\']|property=["\']og:description["\'])[^>]+content=["\']([^"\']+)["\']',
            raw,
            re.I,
        )
        meta = html.unescape(m_desc.group(1)).strip()[:300] if m_desc else ""

        body = re.sub(r"<(script|style|nav|header|footer|aside)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
        # Extract outbound http(s) links from main/article/body
        links = []
        seen = set()
        for href in re.findall(r'href=["\'](https?://[^"\'#\s]+)["\']', body, re.I):
            if href not in seen and not any(
                skip in href.lower()
                for skip in ("twitter.com/intent", "facebook.com/sharer", "fonts.googleapis", "doubleclick", ".css", ".png", ".jpg", ".svg", ".ico")
            ):
                seen.add(href)
                links.append(href)
            if len(links) >= 15:
                break

        paras = [
            re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", p))).strip()
            for p in re.findall(r"<(?:p|li|h[1-3])[^>]*>(.*?)</(?:p|li|h[1-3])>", body, flags=re.S | re.I)
        ]
        paras = [p for p in paras if len(p) > 25]
        text = "\n".join(paras)[:4000]
        return {
            "url": url,
            "final_url": final_url,
            "title": title,
            "published": published,
            "meta": meta,
            "text": text,
            "links": links,
        }
    except Exception as e:
        return {"url": url, "error": str(e)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch daily news sources or primary-source URLs.")
    parser.add_argument("--since", help="ISO8601 cutoff timestamp (default: read from news-state.md)")
    parser.add_argument("--out", help="Output JSON path")
    parser.add_argument("--no-excerpts", action="store_true", help="Skip fetching HN article excerpts")
    parser.add_argument("--urls-file", help="Path to a text file with one URL per line to fetch primary sources")
    args = parser.parse_args()

    urls_file = Path(args.urls_file) if args.urls_file else DEFAULT_URLS_FILE
    if args.urls_file or (not args.since and not args.no_excerpts and urls_file.is_file()):
        urls = [line.strip() for line in urls_file.read_text(encoding="utf-8").splitlines() if line.strip() and not line.strip().startswith("#")]
        with ThreadPoolExecutor(max_workers=10) as ex:
            pages = list(ex.map(fetch_url_detail, urls))
        out_path = Path(args.out or str(DEFAULT_PRIMARY_OUT))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({"fetched_at": datetime.now(JST).isoformat(), "pages": pages}, ensure_ascii=False, indent=2), encoding="utf-8")
        if not args.urls_file and urls_file.is_file():
            urls_file.unlink()
        ok = sum(1 for p in pages if "error" not in p)
        print(f"Saved {out_path} | Fetched {ok}/{len(pages)} primary source pages")
        return

    now = datetime.now(JST)
    cutoff = parse_dt(args.since) if args.since else read_last_run(DEFAULT_STATE)
    if cutoff is None:
        cutoff = now - timedelta(hours=24)

    result = {
        "fetched_at": now.isoformat(),
        "cutoff": cutoff.astimezone(JST).isoformat(),
        "hn": fetch_hn_top50(with_excerpts=not args.no_excerpts),
        "feeds": {},
    }
    for name, url in RSS_FEEDS.items():
        result["feeds"][name] = fetch_rss(name, url, cutoff)
    for name, url in ATOM_FEEDS.items():
        result["feeds"][name] = fetch_atom(name, url, cutoff)

    out_path = Path(args.out or str(DEFAULT_OUT))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    counts = {k: len(v) for k, v in result["feeds"].items()}
    print(f"Saved {out_path} | HN: {len(result['hn'])} | Feeds: {counts}")


if __name__ == "__main__":
    main()
