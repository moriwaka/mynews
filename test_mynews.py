#!/usr/bin/env python3
"""Unit and integration tests for render_digest.py, publish.py, and build_index.py.

All tests run in isolated temporary directories and never modify production posts,
Obsidian notes, the news ledger, or git state.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MYNEWS_DIR = Path(__file__).resolve().parent
if str(MYNEWS_DIR) not in sys.path:
    sys.path.insert(0, str(MYNEWS_DIR))

import build_index  # noqa: E402
import publish  # noqa: E402
import render_digest  # noqa: E402


def sample_digest_data() -> dict:
    return {
        "date": "2026-12-31",
        "sections": [
            {
                "title": "セキュリティ・暗号・プライバシー",
                "items": [
                    {
                        "title": "NIST、耐量子暗号（PQC）移行スケジュールを前倒し",
                        "summary": "従来の `SP 800-131A` より前倒しし、A < B & C > D の条件で移行を進める。",
                        "source_date": "2026-12-30",  # Extra field must be ignored and never rendered
                        "links": [
                            {"label": "NIST CSRC 公式ページ", "url": "https://csrc.nist.gov/projects/crypto-transitions"},
                            {"label": "HN", "url": "https://news.ycombinator.com/item?id=51125724"},
                        ],
                        "topic_key": "NIST PQC transition",
                        "identifiers": ["FIPS 203", "FIPS 204"],
                        "urls": ["https://csrc.nist.gov/projects/crypto-transitions"],
                    }
                ],
            },
            {
                "title": "OS・Linux・デスクトップ環境",
                "items": [
                    {
                        "title": "Linux 7.5、dentry 参照カウントを刷新",
                        "summary": "`lockref` から `atomic_long_t` へ移行。\n\n最大 4.2 倍の高速化を達成した。",
                        "links": [
                            {"label": "Phoronix", "url": "https://www.phoronix.com/news/Linux-7.5-Dentry-Refcounts"},
                        ],
                        "update_note": "正式マージ",
                        "related_date": "2026-12-29",
                    }
                ],
            },
        ],
    }


class RenderDigestTests(unittest.TestCase):
    def test_validate_and_defaults(self) -> None:
        digest = render_digest.validate_digest(sample_digest_data())
        self.assertEqual(digest["date"], "2026-12-31")
        self.assertEqual(digest["tags"], ["news", "tech-digest"])
        self.assertEqual(
            digest["description"],
            "セキュリティ・暗号・プライバシー / OS・Linux・デスクトップ環境",
        )
        second_item = digest["sections"][1]["items"][0]
        self.assertEqual(second_item["topic_key"], "Linux 7.5、dentry 参照カウントを刷新")
        self.assertEqual(second_item["identifiers"], [])
        self.assertEqual(second_item["urls"], ["https://www.phoronix.com/news/Linux-7.5-Dentry-Refcounts"])

    def test_validate_cli_date_fallback_and_mismatch(self) -> None:
        data = sample_digest_data()
        del data["date"]
        digest = render_digest.validate_digest(data, cli_date="2026-01-05")
        self.assertEqual(digest["date"], "2026-01-05")
        self.assertEqual(render_digest.format_jp_date("2026-01-05"), "2026年1月5日")

        with self.assertRaises(render_digest.DigestValidationError):
            render_digest.validate_digest(sample_digest_data(), cli_date="2026-12-30")

    def test_validate_rejects_invalid_inputs(self) -> None:
        bad_cases = [
            [],
            {"date": "2026-02-30", "sections": sample_digest_data()["sections"]},
            {"date": "2026-12-31", "sections": []},
            {"date": "2026-12-31", "sections": [{"title": "A", "items": []}]},
            {
                "date": "2026-12-31",
                "sections": [
                    {
                        "title": "A",
                        "items": [
                            {
                                "title": "T",
                                "summary": "S",
                                "links": [{"label": "Bad", "url": "javascript:alert(1)"}],
                            }
                        ],
                    }
                ],
            },
        ]
        for bad in bad_cases:
            with self.assertRaises(render_digest.DigestValidationError):
                render_digest.validate_digest(bad)

    def test_render_html_structure_and_requirements(self) -> None:
        digest = render_digest.validate_digest(sample_digest_data())
        html_out = render_digest.render_html(digest)

        # noindex meta tags
        self.assertIn('<meta name="robots" content="noindex, nofollow, noarchive">', html_out)
        self.assertIn('<meta name="googlebot" content="noindex, nofollow, noarchive">', html_out)

        # Light/dark card CSS
        self.assertIn("@media (prefers-color-scheme: dark)", html_out)
        self.assertIn("font-size: 28px;", html_out)

        # Title & H1: date only, no "テックニュースまとめ"
        self.assertIn("<title>2026年12月31日</title>", html_out)
        self.assertIn("<h1>2026年12月31日</h1>", html_out)
        self.assertNotIn("テックニュースまとめ", html_out)

        # Primary source dates must NOT appear
        self.assertNotIn("item-date", html_out)
        self.assertNotIn("一次資料", html_out)
        self.assertNotIn("2026-12-30", html_out)

        # Reader View compatibility: single <main><article> and <div class="item">
        self.assertEqual(html_out.count("<main>"), 1)
        self.assertEqual(html_out.count("<article>"), 1)
        self.assertEqual(html_out.count("</article>"), 1)
        self.assertEqual(html_out.count('<div class="item">'), 2)

        # Escaping & inline code rendering
        self.assertIn("<code>SP 800-131A</code>", html_out)
        self.assertIn("A &lt; B &amp; C &gt; D", html_out)

        # build_index.py compatibility
        title, desc, count = build_index.extract_meta(html_out, "2026-12-31")
        self.assertEqual(title, "2026年12月31日")
        self.assertEqual(desc, "セキュリティ・暗号・プライバシー / OS・Linux・デスクトップ環境")
        self.assertEqual(count, 2)

    def test_render_markdown_structure_and_requirements(self) -> None:
        digest = render_digest.validate_digest(sample_digest_data())
        md_out = render_digest.render_markdown(digest)

        self.assertTrue(md_out.startswith("---\ndate: 2026-12-31\ntags: [news, tech-digest]\n---\n\n# 2026年12月31日\n"))
        self.assertNotIn("テックニュースまとめ", md_out)
        self.assertNotIn("一次資料", md_out)
        self.assertIn("## セキュリティ・暗号・プライバシー", md_out)
        self.assertIn("### NIST、耐量子暗号（PQC）移行スケジュールを前倒し", md_out)
        self.assertIn(
            "- 出典: [NIST CSRC 公式ページ](https://csrc.nist.gov/projects/crypto-transitions) / "
            "[HN](https://news.ycombinator.com/item?id=51125724)",
            md_out,
        )

    def test_extract_ledger_entries(self) -> None:
        digest = render_digest.validate_digest(sample_digest_data())
        entries = render_digest.extract_ledger_entries(digest)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["date"], "2026-12-31")
        self.assertEqual(entries[0]["topic_key"], "NIST PQC transition")
        self.assertEqual(entries[0]["identifiers"], ["FIPS 203", "FIPS 204"])
        self.assertEqual(entries[0]["urls"], ["https://csrc.nist.gov/projects/crypto-transitions"])
        self.assertEqual(entries[1]["update_note"], "正式マージ")
        self.assertEqual(entries[1]["related_date"], "2026-12-29")


class PublishIntegrationTests(unittest.TestCase):
    def test_cli_json_dry_run_variants(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            json_path = tmp / "digest.json"
            json_path.write_text(json.dumps(sample_digest_data(), ensure_ascii=False), encoding="utf-8")

            # Variant 1: publish.py <digest.json> --dry-run --out-dir
            out1 = tmp / "out1"
            res1 = subprocess.run(
                [sys.executable, str(MYNEWS_DIR / "publish.py"), str(json_path), "--dry-run", "--out-dir", str(out1)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res1.returncode, 0, res1.stderr)
            self.assertIn("[dry-run] mode=json date=2026-12-31 items=2 ledger_entries=2", res1.stdout)
            self.assertTrue((out1 / "2026-12-31.html").is_file())
            self.assertTrue((out1 / "2026-12-31.md").is_file())
            self.assertTrue((out1 / "2026-12-31-ledger.json").is_file())

            # Variant 2: publish.py <YYYY-MM-DD> <digest.json> --dry-run
            res2 = subprocess.run(
                [sys.executable, str(MYNEWS_DIR / "publish.py"), "2026-12-31", str(json_path), "--dry-run"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)

            # Variant 3: publish.py --json <digest.json> --date <YYYY-MM-DD> --dry-run
            res3 = subprocess.run(
                [sys.executable, str(MYNEWS_DIR / "publish.py"), "--json", str(json_path), "--date", "2026-12-31", "--dry-run"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res3.returncode, 0, res3.stderr)

            # Variant 4: Legacy mode dry-run
            res4 = subprocess.run(
                [
                    sys.executable,
                    str(MYNEWS_DIR / "publish.py"),
                    "2026-12-31",
                    str(out1 / "2026-12-31.html"),
                    str(out1 / "2026-12-31.md"),
                    str(out1 / "2026-12-31-ledger.json"),
                    "--dry-run",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res4.returncode, 0, res4.stderr)
            self.assertIn("[dry-run] mode=legacy date=2026-12-31 items=2 ledger_entries=2", res4.stdout)

    def test_isolated_full_publish_json_and_legacy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            posts_dir = tmp / "posts"
            obs_dir = tmp / "obsidian"
            ledger_path = tmp / "news-ledger.jsonl"
            lock_path = tmp / ".news-ledger.lock"
            ledger_path.write_text(
                json.dumps({"date": "2026-12-30", "title": "Old item", "topic_key": "old"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            json_path = tmp / "digest.json"
            json_path.write_text(json.dumps(sample_digest_data(), ensure_ascii=False), encoding="utf-8")

            with (
                mock.patch.object(publish, "POSTS_DIR", posts_dir),
                mock.patch.object(publish, "OBSIDIAN_DIR", obs_dir),
                mock.patch.object(publish, "LEDGER_PATH", ledger_path),
                mock.patch.object(publish, "LOCK_PATH", lock_path),
                mock.patch.object(publish.subprocess, "run") as mock_run,
            ):
                rc = publish.main([str(json_path), "--no-git"])
                self.assertEqual(rc, 0)
                mock_run.assert_called_once()  # build_index.py

                self.assertTrue((posts_dir / "2026-12-31.html").is_file())
                self.assertTrue((obs_dir / "2026-12-31.md").is_file())
                records = [json.loads(l) for l in ledger_path.read_text(encoding="utf-8").splitlines() if l.strip()]
                self.assertEqual(len(records), 3)

                # Re-running must deduplicate ledger entries
                rc2 = publish.main([str(json_path), "--no-git"])
                self.assertEqual(rc2, 0)
                records2 = [json.loads(l) for l in ledger_path.read_text(encoding="utf-8").splitlines() if l.strip()]
                self.assertEqual(len(records2), 3)

                # Legacy mode write test in isolated temp dirs
                legacy_html = tmp / "legacy.html"
                legacy_md = tmp / "legacy.md"
                legacy_html.write_text("<html><title>2026年12月29日</title></html>", encoding="utf-8")
                legacy_md.write_text("# 2026年12月29日\n", encoding="utf-8")
                rc3 = publish.main(["2026-12-29", str(legacy_html), str(legacy_md), "--no-git"])
                self.assertEqual(rc3, 0)
                self.assertEqual((posts_dir / "2026-12-29.html").read_text(encoding="utf-8"), legacy_html.read_text(encoding="utf-8"))
                self.assertEqual((obs_dir / "2026-12-29.md").read_text(encoding="utf-8"), legacy_md.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
