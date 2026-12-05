#!/usr/bin/env python3
"""Offline unit tests for moss-image-prompt-engineering Layout tools and skill structure."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from check_prompt import check  # noqa: E402
from compile_prompt import compile_prompt  # noqa: E402


class TestLayoutCompilerAndExamples(unittest.TestCase):
    def _extract_json_blocks(self, markdown_path):
        text = markdown_path.read_text(encoding="utf-8")
        return re.findall(r"```json\n(.*?)\n```", text, flags=re.DOTALL)

    def test_examples_json_blocks_are_valid_compiled_single_line_layouts(self):
        blocks = self._extract_json_blocks(SKILL_DIR / "references" / "examples.md")
        self.assertEqual(len(blocks), 5)
        for idx, block in enumerate(blocks):
            self.assertNotIn("\n", block, f"Example JSON block {idx} must be single-line")
            data = json.loads(block)
            self.assertEqual(
                set(data.keys()),
                {"summary", "items", "bbox_coord_space", "bbox_format"},
            )
            self.assertEqual(data["bbox_coord_space"], "abs_centralized")
            self.assertEqual(data["bbox_format"], "yxyx")
            self.assertNotIn("width", data)
            self.assertNotIn("height", data)
            for item in data["items"]:
                self.assertIn(item["label"], ("character", "object", "text"))
                self.assertEqual(len(item["bbox"]), 4)
                self.assertTrue(all(type(v) is int for v in item["bbox"]))
                if item["label"] == "text":
                    self.assertTrue(isinstance(item.get("text"), str) and item["text"].strip())

    def test_roundtrip_all_three_layout_examples_from_xyxy_drafts(self):
        blocks = self._extract_json_blocks(SKILL_DIR / "references" / "examples.md")
        # 1. Portrait exhibition poster (1536x1024)
        portrait_expected = json.loads(blocks[0])
        portrait_draft = {
            "width": 1536,
            "height": 1024,
            "bbox_coord_space": "abs",
            "bbox_format": "xyxy",
            "summary": portrait_expected["summary"],
            "items": [
                {**portrait_expected["items"][0], "bbox": [40, 40, 740, 984]},
                {**portrait_expected["items"][1], "bbox": [860, 200, 1420, 420]},
            ],
        }
        self.assertEqual(
            json.loads(check(portrait_draft, width=1536, height=1024)),
            portrait_expected,
        )

        # 2. Anime station duo (1536x1024) - EN & ZH
        for block in blocks[1:3]:
            expected = json.loads(block)
            draft = {
                "width": 1536,
                "height": 1024,
                "bbox_coord_space": "abs",
                "bbox_format": "xyxy",
                "summary": expected["summary"],
                "items": [
                    {**expected["items"][0], "bbox": [100, 180, 600, 960]},
                    {**expected["items"][1], "bbox": [936, 180, 1436, 960]},
                    {**expected["items"][2], "bbox": [660, 690, 876, 910]},
                ],
            }
            self.assertEqual(
                json.loads(check(draft, width=1536, height=1024)),
                expected,
            )

        # 3. Anime cafe poster "星海咖啡" (1024x1024) - EN & ZH
        for block in blocks[3:5]:
            expected = json.loads(block)
            draft = {
                "width": 1024,
                "height": 1024,
                "bbox_coord_space": "abs",
                "bbox_format": "xyxy",
                "summary": expected["summary"],
                "items": [
                    {**expected["items"][0], "bbox": [160, 48, 864, 200]},
                    {**expected["items"][1], "bbox": [100, 320, 440, 760]},
                    {**expected["items"][2], "bbox": [584, 320, 924, 760]},
                ],
            }
            self.assertEqual(
                json.loads(check(draft, width=1024, height=1024)),
                expected,
            )

    def test_fractional_rounding_and_caption_draft(self):
        caption_draft = {"caption": "自然光时尚人像写真，细腻肤质与克制的胶片色彩。"}
        self.assertEqual(check(caption_draft), caption_draft["caption"])
        with self.assertRaises(ValueError):
            check(caption_draft, width=1024, height=1024)

        frac_draft = {
            "width": 1024,
            "height": 1024,
            "bbox_coord_space": "abs",
            "bbox_format": "xyxy",
            "summary": {"caption": "A test poster."},
            "items": [
                {
                    "label": "object",
                    "caption": "Red cup",
                    "bbox": [100.8, 320.9, 439.2, 759.1],
                }
            ],
        }
        compiled = json.loads(compile_prompt(frac_draft))
        # floor(320.9)-512 = -192, floor(100.8)-512 = -412, ceil(759.1)-512 = 248, ceil(439.2)-512 = -72
        self.assertEqual(compiled["items"][0]["bbox"], [-192, -412, 248, -72])

    def test_invalid_layout_drafts_are_rejected(self):
        base = {
            "width": 1024,
            "height": 1024,
            "bbox_coord_space": "abs",
            "bbox_format": "xyxy",
            "summary": {"caption": "Test summary.", "canvas": "single"},
            "items": [{"label": "object", "caption": "Cup", "bbox": [100, 100, 300, 300]}],
        }

        cases = [
            {**base, "width": 1000},  # not multiple of 16
            {**base, "style": "extra"},  # forbidden root key
            {**base, "items": [{"label": "panel", "caption": "P1", "bbox": [0, 0, 512, 512]}]},
            {**base, "items": [{"label": "text", "caption": "Title", "bbox": [10, 10, 500, 100]}]},  # missing text
            {**base, "items": [{"label": "object", "caption": "Cup", "bbox": [0, 0, 1025, 300]}]},  # out of bounds
            {**base, "items": [{"label": "object", "caption": "Cup", "bbox": [100, 100, 100, 300]}]},  # zero width
            {
                **base,
                "items": [
                    {"label": "object", "caption": "Cup", "bbox": [100, 100, 300, 300], "children": []}
                ],
            },
        ]
        for bad in cases:
            with self.assertRaises(ValueError):
                compile_prompt(bad)

        with self.assertRaises(ValueError):
            check(base, width=1536, height=1024)

    def test_cli_compile_and_check_roundtrip(self):
        draft = {
            "width": 1024,
            "height": 1024,
            "bbox_coord_space": "abs",
            "bbox_format": "xyxy",
            "summary": {"caption": "日式动漫海报。上方深绿色中文标题。", "canvas": "single"},
            "items": [
                {
                    "label": "text",
                    "caption": "顶部居中的深绿色中文大标题。",
                    "text": "星海咖啡\n手冲馆",
                    "bbox": [160, 48, 864, 240],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            draft_path = Path(tmp) / "draft.json"
            out_path = Path(tmp) / "prompt.txt"
            draft_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")

            res1 = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "compile_prompt.py"), str(draft_path), "--output", str(out_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res1.returncode, 0, res1.stderr)
            res2 = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "check_prompt.py"),
                    str(draft_path),
                    "--compiled",
                    str(out_path),
                    "--width",
                    "1024",
                    "--height",
                    "1024",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)
            compiled = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(compiled["items"][0]["text"], "星海咖啡\n手冲馆")


class TestSkillPackaging(unittest.TestCase):
    def test_frontmatter_and_openai_yaml(self):
        skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---", skill_md, flags=re.DOTALL)
        self.assertIsNotNone(m, "SKILL.md must have YAML frontmatter")
        fm = m.group(1)
        self.assertIn("name: moss-image-prompt-engineering", fm)
        self.assertIn("description:", fm)

        openai_yaml = (SKILL_DIR / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("display_name:", openai_yaml)
        self.assertIn("short_description:", openai_yaml)
        self.assertIn("$moss-image-prompt-engineering", openai_yaml)

    def test_relative_markdown_links_resolve(self):
        md_files = [SKILL_DIR / "SKILL.md"] + sorted((SKILL_DIR / "references").glob("*.md"))
        link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        for md in md_files:
            content = md.read_text(encoding="utf-8")
            for target in link_re.findall(content):
                if target.startswith(("http://", "https://", "#")):
                    continue
                rel = target.split("#", 1)[0]
                resolved = (md.parent / rel).resolve()
                self.assertTrue(
                    resolved.exists(),
                    f"Broken link in {md.relative_to(SKILL_DIR)}: {target}",
                )


if __name__ == "__main__":
    unittest.main()
