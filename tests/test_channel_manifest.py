"""Tests for ChannelRegistry, ChannelManifest export, and email channel filtering."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.channels import CHANNELS, build_channel_manifest, write_channel_manifest
from src.render_email import resolve_channels as resolve_email_channels


class ChannelManifestTest(unittest.TestCase):
    def test_all_registered_channels_have_valid_taxonomy_and_metadata(self) -> None:
        self.assertGreaterEqual(len(CHANNELS), 3)
        for channel_id, spec in CHANNELS.items():
            self.assertEqual(channel_id, spec.id)
            self.assertIn(spec.fallback_category, spec.color_by_category)
            self.assertTrue(spec.feeds)
            self.assertTrue(spec.dashboard_title)
            self.assertTrue(spec.dashboard_subtitle)
            self.assertTrue(spec.headline_label)
            self.assertTrue(spec.sources_meta)

    def test_build_channel_manifest_derives_category_counts_and_urls(self) -> None:
        manifest = build_channel_manifest()
        self.assertEqual(manifest["defaultChannel"], "ai")
        channels = manifest["channels"]
        self.assertEqual([c["id"] for c in channels], ["ai", "pdp", "design"])

        by_id = {c["id"]: c for c in channels}
        self.assertEqual(by_id["ai"]["dataUrl"], "./data/latest.json")
        self.assertEqual(by_id["ai"]["categoryCount"], 5)
        self.assertEqual(by_id["ai"]["donutSub"], "本期 5 大维度")
        self.assertTrue(by_id["ai"]["includeInEmail"])

        self.assertEqual(by_id["pdp"]["dataUrl"], "./data/pdp_latest.json")
        self.assertEqual(by_id["pdp"]["categoryCount"], 4)
        self.assertEqual(by_id["pdp"]["donutSub"], "本期 4 大维度")
        self.assertTrue(by_id["pdp"]["includeInEmail"])

        self.assertEqual(by_id["design"]["dataUrl"], "./data/design_latest.json")
        self.assertEqual(by_id["design"]["categoryCount"], 4)
        self.assertEqual(by_id["design"]["donutSub"], "本期 4 大维度")
        self.assertFalse(by_id["design"]["includeInEmail"])

    def test_email_channel_resolution_respects_include_in_email_by_default(self) -> None:
        default_channels = resolve_email_channels(None)
        self.assertEqual([ch.id for ch in default_channels], ["ai", "pdp"])

        explicit_channels = resolve_email_channels(["design"])
        self.assertEqual([ch.id for ch in explicit_channels], ["design"])

    def test_write_channel_manifest_writes_valid_json_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = write_channel_manifest(Path(tmpdir))
            self.assertEqual(out_path.name, "channels.json")
            self.assertTrue(out_path.exists())
            self.assertFalse(out_path.with_suffix(".json.tmp").exists())

            loaded = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded, build_channel_manifest())

    def test_build_channel_manifest_rejects_empty_list(self) -> None:
        with self.assertRaises(ValueError):
            build_channel_manifest([])


if __name__ == "__main__":
    unittest.main()
