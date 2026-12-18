import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import sync_credly as sync


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (128).to_bytes(4, "big") * 2 + b"x" * 100


def badge(identifier, issued, expiry=None, name="Credential"):
    return {
        "id": identifier,
        "issued_at_date": issued,
        "expires_at_date": expiry,
        "image_url": "https://images.credly.com/images/test/blob",
        "issuer": {"entities": [{"primary": True, "entity": {"name": "GitHub"}}]},
        "badge_template": {"name": name, "skills": [{"name": "GitHub"}]},
    }


ONE = "11111111-1111-4111-8111-111111111111"
TWO = "22222222-2222-4222-8222-222222222222"


class CredlySyncTests(unittest.TestCase):
    def test_paginated_collection_and_inconsistent_metadata(self):
        def page(number, total=2):
            return json.dumps({"data": [badge(ONE if number == 1 else TWO, "2026-01-01")],
                               "metadata": {"current_page": number, "total_count": total,
                                            "total_pages": 2, "count": 1}}).encode()

        with patch.object(sync, "fetch", side_effect=[page(1), page(2)]):
            self.assertEqual(len(sync.fetch_badges()), 2)
        with patch.object(sync, "fetch", side_effect=[page(1), page(2, 3)]):
            with self.assertRaisesRegex(ValueError, "pagination"):
                sync.fetch_badges()
        with patch.object(sync, "fetch", return_value=json.dumps({
            "data": [], "metadata": {"current_page": 1, "total_count": 0, "total_pages": 0, "count": 0}
        }).encode()):
            with self.assertRaisesRegex(ValueError, "empty"):
                sync.fetch_badges()

    def test_snapshot_sort_statistics_expiration_and_stable_output(self):
        raw = [badge(ONE, "2025-01-01", "2026-01-01"),
               badge(TWO, "2026-01-01", "2026-01-02", 'New & "verified"')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "README.md").write_text("Before\n\n" + sync.START + "old\n" + sync.END + "\nAfter\n")
            with patch.object(sync, "fetch_badges", return_value=raw), patch.object(sync, "fetch", return_value=PNG):
                sync.synchronize(root, date(2026, 1, 2), 2, 1)
                first = (root / "README.md").read_text()
                before_files = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
                sync.synchronize(root, date(2026, 1, 2), 2, 1)
                self.assertEqual(before_files, {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()})
            saved = json.loads((root / sync.ASSETS / "badges.json").read_text())["badges"]
            self.assertEqual([b["id"] for b in saved], [TWO, ONE])
            self.assertIn('alt="New &amp; &quot;verified&quot;"', first)
            self.assertIn(f"https://www.credly.com/badges/{TWO}", first)
            self.assertTrue(first.startswith("Before\n\n"))
            self.assertTrue(first.endswith("\n## What drives me\nAfter\n"))
            self.assertEqual(sync.stats(saved, date(2026, 1, 2)), {"total": 2, "active": 1, "issuers": 1, "skills": 1})

    def test_incomplete_or_failed_sync_preserves_previous_snapshot(self):
        raw = [badge(ONE, "2025-01-01"), badge(TWO, "2026-01-01")]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "README.md").write_text(sync.START + "old\n" + sync.END)
            with patch.object(sync, "fetch_badges", return_value=raw), patch.object(sync, "fetch", return_value=PNG):
                sync.synchronize(root, date(2026, 1, 2))
            before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
            with patch.object(sync, "fetch_badges", return_value=raw[:1]):
                with self.assertRaisesRegex(ValueError, "missing"):
                    sync.synchronize(root, date(2026, 1, 2))
            with patch.object(sync, "fetch_badges", return_value=raw), patch.object(sync, "fetch", side_effect=RuntimeError("network")):
                with self.assertRaisesRegex(RuntimeError, "network"):
                    sync.synchronize(root, date(2026, 1, 2))
            self.assertEqual(before, {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()})

    def test_invalid_images_and_duplicate_badges_fail(self):
        with self.assertRaisesRegex(ValueError, "truncated"):
            sync.image_extension(b"\x89PNG\r\n\x1a\n")
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(sync, "fetch_badges", return_value=[badge(ONE, "2026-01-01")] * 2):
                with self.assertRaisesRegex(ValueError, "duplicate"):
                    sync.synchronize(Path(temp), date(2026, 1, 2))


if __name__ == "__main__":
    unittest.main()
