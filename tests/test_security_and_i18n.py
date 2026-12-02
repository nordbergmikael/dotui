#!/usr/bin/env python3
"""Security, UI safety, vertical-bar, and i18n parity regression tests for DotUI."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import dotui_bridge as bridge  # noqa: E402


class TestSecurityAndI18n(unittest.TestCase):
    def test_sanitize_js_neutralizes_markup_and_formats_duration(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        js_src = (ROOT / "components" / "Sanitize.js").read_text(encoding="utf-8")
        js_src = re.sub(r"^\s*\.pragma\s+library\s*$", "", js_src, flags=re.MULTILINE)
        runner = (
            js_src
            + "\n"
            + """
const assert = require("assert");
const img = plainText('<img src="https://evil.invalid/tracker"> Track');
assert(!img.includes("<") && !img.includes(">"), "angle brackets must be neutralized: " + img);
assert(img.includes("&lt;img"), "expected escaped tag: " + img);

const script = plainText('<script>alert(1)</script> & "ok"\\x00\\x1b[31m');
assert(!script.includes("<") && !script.includes(">"));
assert(!/[\\x00-\\x1f\\x7f]/.test(script));

const longStr = plainText("A".repeat(400), 50);
assert.strictEqual(longStr.length, 50);

assert.strictEqual(clipText("Rock & Roll\\x00\\n  Live", 80), "Rock & Roll Live");
assert.strictEqual(clipText("A".repeat(100), 10).length, 10);

assert.strictEqual(formatDuration(0), "0:00");
assert.strictEqual(formatDuration(65000), "1:05");
assert.strictEqual(formatDuration(3661000), "1:01:01");
console.log("SANITIZE_OK");
"""
        )
        proc = subprocess.run([node, "-e", runner], capture_output=True, text=True, check=True)
        self.assertIn("SANITIZE_OK", proc.stdout)

    def test_bridge_queue_and_url_bounds(self) -> None:
        state = bridge.SoloistState()
        huge_queue = [
            {
                "source": "context",
                "item": {
                    "uri": f"spotify:track:t{i:010d}",
                    "decorations": {
                        "identity": {"name": "X" * 500},
                        "visual_identity": {
                            "cover": [
                                {"url": "file:///etc/passwd", "size": "large"},
                                {"url": "javascript:alert(1)", "size": "medium"},
                            ]
                        },
                    },
                },
            }
            for i in range(150)
        ]
        state.apply_event({"type": "queue_changed", "upcoming": huge_queue})
        snap = state.snapshot()
        self.assertEqual(len(snap["queueItems"]), bridge.MAX_QUEUE_ITEMS)
        self.assertLessEqual(len(snap["queueItems"][0]["title"]), bridge.MAX_TEXT_LEN)
        self.assertEqual(snap["queueItems"][0]["artUrl"], "")

    def test_qml_plain_text_and_motion_rules(self) -> None:
        qml_files = list(ROOT.glob("*.qml")) + list((ROOT / "components").glob("*.qml"))
        self.assertGreater(len(qml_files), 0)
        for path in qml_files:
            text = path.read_text(encoding="utf-8")
            if path.name != "PlainText.qml":
                self.assertIsNone(
                    re.search(r"^\s*Text\s*\{", text, flags=re.MULTILINE),
                    f"Raw Text element found in {path.relative_to(ROOT)} — use PlainText instead",
                )
            for m in re.finditer(r"\bduration\s*:\s*([0-9]+)\b", text):
                self.fail(f"Bare animation duration '{m.group(0)}' in {path.relative_to(ROOT)} — use Style.duration(...)")

    def test_panel_tooltip_sanitized_and_vertical_bar_compatible(self) -> None:
        panel_src = (ROOT / "Panel.qml").read_text(encoding="utf-8")
        self.assertIn("Sanitize.plainText(", panel_src)
        self.assertIn("implicitWidth: barButton.implicitWidth", panel_src)
        self.assertIn("implicitHeight: barButton.implicitHeight", panel_src)
        self.assertIn("Component.onDestruction:", panel_src)

    def test_no_vu_meter_references_in_qml(self) -> None:
        qml_files = list(ROOT.glob("*.qml")) + list((ROOT / "components").glob("*.qml"))
        for path in qml_files:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("vuLeft", text, f"Stale VU property in {path.relative_to(ROOT)}")
            self.assertNotIn("vuContainer", text, f"Stale VU container in {path.relative_to(ROOT)}")

    def test_no_symlinks_in_plugin_tree(self) -> None:
        for dirpath, dirnames, filenames in os.walk(ROOT):
            if ".git" in dirnames:
                dirnames.remove(".git")
            for name in list(dirnames) + list(filenames):
                full = Path(dirpath) / name
                self.assertFalse(full.is_symlink(), f"Symlink not allowed in plugin folder: {full}")

    def test_i18n_en_and_sv_catalog_parity(self) -> None:
        en = json.loads((ROOT / "i18n" / "en.json").read_text(encoding="utf-8"))
        sv = json.loads((ROOT / "i18n" / "sv.json").read_text(encoding="utf-8"))
        self.assertEqual(set(en.keys()), set(sv.keys()), "en.json and sv.json keys must match")

        placeholder_re = re.compile(r"%[1-9]")
        for key in en:
            en_val, sv_val = en[key], sv[key]
            self.assertEqual(type(en_val), type(sv_val), f"Type mismatch for i18n key {key}")
            if isinstance(en_val, str):
                self.assertTrue(en_val.strip() and sv_val.strip(), f"Empty translation for {key}")
                self.assertEqual(
                    sorted(placeholder_re.findall(en_val)),
                    sorted(placeholder_re.findall(sv_val)),
                    f"Placeholder mismatch for {key}",
                )
            elif isinstance(en_val, dict):
                self.assertIn("one", en_val)
                self.assertIn("other", en_val)
                self.assertIn("one", sv_val)
                self.assertIn("other", sv_val)
                for form in ("one", "other"):
                    self.assertEqual(
                        sorted(placeholder_re.findall(en_val[form])),
                        sorted(placeholder_re.findall(sv_val[form])),
                        f"Plural placeholder mismatch for {key}.{form}",
                    )

        qml_corpus = "\n".join(
            p.read_text(encoding="utf-8")
            for p in list(ROOT.glob("*.qml")) + list((ROOT / "components").glob("*.qml"))
        )
        unused = [k for k in sorted(en.keys()) if f'"{k}"' not in qml_corpus]
        self.assertEqual(unused, [], f"Unused i18n keys found: {unused}")

    def test_omarchy_plugin_validate_passes(self) -> None:
        validator = shutil.which("omarchy")
        if not validator:
            self.skipTest("omarchy CLI not available")
        proc = subprocess.run([validator, "plugin", "validate", str(ROOT)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
