"""用小型离线 Valve 本地化样本验证版本和提取规则。"""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import build_glossary as generator
from scripts.build_gamenames import build_names


class TermGenerationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.game = self.root / "common" / "Deadlock" / "game"
        self.loc = self.game / "citadel" / "resource" / "localization"
        self.loc.mkdir(parents=True)
        self.manifest = self.root / "appmanifest_1422450.acf"
        self.manifest.write_text(
            '"appid" "1422450"\n"installdir" "Deadlock"\n"StateFlags" "4"\n'
            '"buildid" "101"\n"TargetBuildID" "0"', encoding="utf-8")
        (self.game / "citadel" / "steam.inf").write_text(
            "appID=1422450\nClientVersion=12\nSourceRevision=987\n", encoding="utf-8")

    def pair(self, name, rows):
        for n, lang in enumerate(("english", "schinese"), 1):
            path = self.loc / "nested" / name / f"{name}_{lang}.txt"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(f'"{row[0]}" "{row[n]}"' for row in rows),
                            encoding="utf-8-sig")

    def test_build_validation_and_privacy(self):
        self.assertEqual(generator.game_metadata(self.game), {
            "build_id": "101", "client_version": "12", "source_revision": "987"})
        self.manifest.write_text(self.manifest.read_text().replace('"0"', '"102"'), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "更新"):
            generator.game_metadata(self.game)

    def test_wrong_build_and_partial_files_leave_outputs_intact(self):
        out = self.root / "output"
        out.mkdir()
        target = out / "glossary.json"
        target.write_text("previous", encoding="utf-8")
        for build_id, reason in (("102", "需要 102"), ("101", "缺少核心")):
            argv = ["build_glossary.py", "--game", str(self.game), "--out", str(out),
                    "--expect-build", build_id]
            err = io.StringIO()
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(err), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                generator.main()
            self.assertIn(reason, err.getvalue())
            self.assertEqual(target.read_text(), "previous")

    def test_nested_sources_name_search_and_canonical_collisions(self):
        self.pair("citadel_gc_hero_names", [
            ("hero_a:n", "Infernus", "炽焱"),
            ("hero_a_search:n", "Infernus", "炽焱 火男 huonan 米娜 奶奶"),
            ("hero_b:n", "Mina", "米娜"),
            ("hero_b_search:n", "Mina", "米娜 奶奶")])
        self.pair("citadel_gc_mod_names", [
            ("upgrade_grit", "Grit", "刚毅"),
            ("upgrade_ext", "Extended Magazine", "扩容弹匣"),
            ("upgrade_ext_search", "Extended Magazine XM EM Ext Mag", "扩容弹匣 扩容")])
        self.pair("citadel_christmas_items", [
            ("upgrade_a", "A Long Name With Six Words", "节日道具"),
            ("upgrade_a_search", "A Long Name With Six Words", "节日道具"),
            ("bonus_label", "Winter Bonus", "冬日加成")])
        self.pair("citadel_heroes", [
            ("hero_tag", "Crackshot", "神  射  手"),
            ("ability_1", "Crackshot", "神枪手"),
            ("ability_1_desc", "Use {s:skill}", "使用{s:skill}"),
            ("ability_2", "Grit", "隐忍"),
            ("ability_2_t1_desc", "Upgrade {s:skill}", "提升{s:skill}")])
        self.pair("new_module", [("new_thing", "New Term", "新词条")])
        self.pair("citadel_generated_vo", [("dialogue", "Some dialogue", "一段对话")])
        terms, _, _, stats, _ = generator.build(self.game)
        names = build_names(terms)
        self.assertEqual(names["火男"], "炽焱")
        self.assertNotIn("奶奶", names)
        self.assertNotIn("米娜", terms["Infernus"]["aliases"])
        self.assertEqual(terms["Extended Magazine"]["en_aliases"], ["XM", "EM", "Ext Mag"])
        self.assertEqual(terms["A Long Name With Six Words"]["cat"], "item")
        self.assertEqual(terms["Winter Bonus"]["cat"], "status")
        self.assertEqual(terms["Grit"]["zh"], "刚毅")
        self.assertEqual(terms["Grit"]["ability_zh"], "隐忍")
        self.assertEqual(terms["Crackshot"]["zh"], "神枪手")
        self.assertEqual(stats["new_module"], 1)
        self.assertNotIn("Some dialogue", terms)

    def test_templates_cannot_leak_into_static_phrases_or_terms(self):
        self.pair("citadel_main", [
            ("chatwheel_static", "Push Blue", "推进蓝路"),
            ("chatwheel_valid", "Attack {hero}", "攻击{hero}"),
            ("chatwheel_bad", "Help {hero}", "帮忙"),
            ("chatwheel_invalid", "Ping {hero}", "标记{other}")])
        terms, phrases, templates, _, _ = generator.build(self.game)
        self.assertEqual(phrases["Push Blue"], "推进蓝路")
        self.assertEqual(templates, {"Attack {hero}": "攻击{hero}"})
        for fragment in ["Attack", "Help", "Ping"]:
            self.assertNotIn(fragment, phrases)
            self.assertNotIn(fragment, terms)
