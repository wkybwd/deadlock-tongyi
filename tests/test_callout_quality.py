"""中英游戏喊话回归。离线模拟模型原始回包，经过实际翻译器和提示构造。"""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from dlchat.chat.glossary import Glossary
from dlchat.config import TranslateSection
from dlchat.translate.client import ChatTranslator
from dlchat.translate.prompt import build_system


class CalloutQualityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.glossary = Glossary()

    def run_call(self, source, raw, direction="zh->en", *, enabled=True):
        async def stream():
            for part in (raw[:3], raw[3:]):
                yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=part))])

        create = AsyncMock(return_value=stream())
        tr = ChatTranslator(TranslateSection(glossary=enabled, max_retries=0),
                            self.glossary, data_only=True)
        tr._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        lang = "en" if direction == "en->zh" else "zh"
        text, error = asyncio.run(tr.translate_one(source, direction, lang))
        self.assertFalse(error)
        create.assert_awaited_once()
        return text, create.await_args.kwargs["messages"]

    def test_countdown_in_a_callout_needs_both_the_action_and_the_unit(self):
        text, _ = self.run_call("七秒后开团", "initiate in 7")
        self.assertEqual(text, "initiate in 7 seconds")

    def test_time_numbers_and_punctuation(self):
        for source, raw, expected in [
                ("一秒后撤", "Back in 1!", "Back in 1 second!"),
                ("等两秒", "Wait 2.", "Wait 2 seconds."),
                ("十二秒后推", "Push in 12", "Push in 12 seconds"),
                ("还剩二十七秒", "27 left", "27 seconds left"),
                ("大招还有 1.5 秒", "Ult in 1.5", "Ult in 1.5 seconds"),
                ("三分钟后集合", "Group up in 3", "Group up in 3 minutes"),
                ("等我五秒钟", "Wait for me for 5", "Wait for me for 5 seconds"),
                ("四秒后走", "Go in four", "Go in four seconds"),
                ("大招还有七 秒", "Ult in 7", "Ult in 7 seconds"),
                ("电男七秒后有大招", "Seven has ult in 7", "Seven has ult in 7 seconds")]:
            with self.subTest(source=source):
                self.assertEqual(self.run_call(source, raw)[0], expected)

    def test_missing_whole_countdown_on_a_simple_delayed_action(self):
        for source, raw, expected in [
                ("六秒后再抱团", "Group up!", "Group up in 6 seconds!"),
                ("15秒后推中路", "Push mid", "Push mid in 15 seconds")]:
            with self.subTest(source=source):
                self.assertEqual(self.run_call(source, raw)[0], expected)

    def test_do_not_guess_or_repeat_units(self):
        for source, raw in [
                ("七秒后开团", "Engage in 7s"), ("七秒后开团", "Engage in 7 sec."),
                ("七秒后开团", "Engage in seven seconds."), ("七秒后开团", "go in 17"),
                ("七秒后开团", "engage in 7.5"), ("七秒后开团", "engage in 7k"),
                ("七秒后开团", "7% left"), ("七秒后开团", "wait for Seven"),
                ("二十七秒后再来", "back in 7"), ("再等7秒", "wait 7 minutes"),
                ("大招还有7秒", "7 kills"), ("一秒后到", "I'll be there in a second."),
                ("七秒后两个人去", "Send 2 players in 7"), ("七个击杀", "7 kills"),
                ("等7秒然后再等8秒", "Wait 7, then 8"), ("电男没大招", "Seven has no ult"),
                ("成就要七秒内击杀", "Kill in 7 hits"), ("七秒后开团", "Don't engage yet"),
                ("七秒后开团", "Engage now!"), ("七秒后开团", "Engage in a bit")]:
            with self.subTest(source=source, raw=raw):
                self.assertEqual(self.run_call(source, raw)[0], raw)

    def test_do_not_turn_ambiguous_fragments_into_timed_orders(self):
        # 模型漏掉了主语、否定或给出了不同动作时，不能擅自把时长接到错误指令上。
        for source, raw in [
                ("七秒后别开团", "Engage!"),
                ("七秒后敌人推中", "Push mid"),
                ("三秒后撤退", "Engage"),
                ("等电男七秒", "wait for seven"),
                ("等X7s过来", "Wait 7"),
                ("叫队友等ID_7s", "Wait 7"),
                ("七秒后等电男", "Wait for seven"),
                ("七秒后再来", "he got a kill for 7"),
                ("第七秒开团", "Engage in 7")]:
            with self.subTest(source=source):
                self.assertEqual(self.run_call(source, raw)[0], raw)

    def test_time_hint_cannot_change_a_different_source_language(self):
        tr = ChatTranslator(TranslateSection(), self.glossary, data_only=True)
        for lang, source in [("ja", "七秒後に集合"), ("fr", "encore 7s")]:
            with self.subTest(lang=lang):
                self.assertEqual(tr._prepare(source, "in->en", lang)[0], source)
                self.assertEqual(tr._postprocess("Group up in 7", {}, "in->en", source, lang),
                                 "Group up in 7")

    def test_unit_repair_is_scoped_to_english_and_term_mode(self):
        self.assertEqual(self.run_call("七秒后开团", "Go in 7", "in->en")[0], "Go in 7 seconds")
        out, messages = self.run_call("七秒后开团", "Go in 7", enabled=False)
        self.assertEqual(out, "Go in 7")
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[-1]["content"], "七秒后开团")
        self.assertEqual(self.run_call("七秒后开团", "Go in 7", "zh->ja")[0], "Go in 7")

    def test_prompt_keeps_units_and_distinguishes_seven_from_the_hero(self):
        for source in ("大招还有七 秒", "大招还有七s", "大招还有十七秒"):
            with self.subTest(source=source):
                _, messages = self.run_call(source, "Ult soon")
                self.assertNotIn("七=Seven", messages[-1]["content"])
                self.assertRegex(messages[0]["content"].lower(), r"\bunits?\b")
        _, messages = self.run_call("电男七秒后有大招", "Seven has ult in 7s")
        self.assertIn("电男=Seven", messages[-1]["content"])
        self.assertEqual(messages[0]["content"], build_system("zh->en", self.glossary.keep, source_lang="zh"))

    def test_hero_aliases_before_a_countdown_still_describe_the_hero(self):
        tr = ChatTranslator(TranslateSection(), self.glossary, data_only=True)
        for alias, hero in self.glossary.aliases.items():
            if len(alias) == 1 or self.glossary.terms[hero]["cat"] != "hero":
                continue
            with self.subTest(hero=alias):
                source = f"{alias}七 秒后有大招"
                prepared, _, locked = tr._prepare(source, "zh->en", "zh")
                hints = tr._hints_for(prepared, "zh->en", locked)
                self.assertIn((alias, hero), hints)
                self.assertNotIn(("七", "Seven"), hints)
                self.assertIn("7 秒后", prepared)
                raw = f"{hero} has ult in 7"
                self.assertEqual(tr._postprocess(raw, {}, "zh->en", source, "zh"),
                                 f"{hero} has ult in 7 seconds")

    def test_timed_hero_context_does_not_change_the_walker(self):
        for source, name in [("大机器人7秒后刷新", "walker"), ("机器人七秒后有大招", "Bebop"),
                             ("机器人7秒后到了", "walker")]:
            with self.subTest(source=source):
                _, messages = self.run_call(source, "Arrives in 7s")
                self.assertIn(f"机器人={name}", messages[-1]["content"])
                self.assertIn("7秒后", messages[-1]["content"])

    def test_warning_and_combat_hints_use_natural_verbs(self):
        hints = dict(self.glossary.terms_for("小心火男绕后", "zh->en"))
        self.assertEqual(hints["小心"], "watch out")
        self.assertEqual(hints["火男"], "Infernus")
        self.assertEqual(hints["绕后"], "flank")
        self.assertIn("watch out", dict(self.glossary.terms_for("小心绕后", "zh->en"))["小心绕后"])
        self.assertEqual(dict(self.glossary.terms_for("三秒后开团", "zh->en"))["开团"], "engage")
        self.assertEqual(dict(self.glossary.terms_for("千万别开团", "zh->en"))["别开团"], "don't engage")

    def test_protected_words_are_understandable_in_context(self):
        text, messages = self.run_call("Warden with Toxic Bullets is TOXIC",
                                       "出毒弹的沃督真 <KEEP_A>", "en->zh")
        self.assertEqual(text, "出毒弹的沃督真 TOXIC")
        last = messages[-1]["content"]
        self.assertIn("Toxic Bullets=毒弹", last)
        self.assertIn("<KEEP_A>=TOXIC", last)
        self.assertTrue(last.endswith("Warden with Toxic Bullets is <KEEP_A>"))
        _, second = self.run_call("another smurf is afk", "又有个 <KEEP_A> 在 <KEEP_B>", "en->zh")
        self.assertEqual(messages[0], second[0])
        self.assertIn("<KEEP_A>=smurf", second[-1]["content"])
        self.assertIn("<KEEP_B>=afk", second[-1]["content"])
        self.assertNotIn("=TOXIC", second[-1]["content"])

    def test_keep_hint_is_never_part_of_the_translation(self):
        out, _ = self.run_call("why so toxic", "KEEP: <KEEP_A>=toxic\n怎么这么 <KEEP_A>", "en->zh")
        self.assertEqual(out, "怎么这么 toxic")
        out, messages = self.run_call("why so toxic", "怎么这么毒舌", "en->zh", enabled=False)
        self.assertEqual((out, len(messages)), ("怎么这么毒舌", 2))
        self.assertEqual(messages[-1]["content"], "why so toxic")
        self.assertNotIn("KEEP:", messages[0]["content"])

    def test_protected_word_hint_skips_colliding_literal_marker(self):
        _, messages = self.run_call("<KEEP_A> stop being toxic", "别这么 <KEEP_B>", "en->zh")
        last = messages[-1]["content"]
        self.assertNotIn("<KEEP_A>=", last)
        self.assertIn("<KEEP_B>=toxic", last)
