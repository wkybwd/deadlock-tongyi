"""游戏词库回归。调用真实翻译器，只替换出站模型和用户设置目录。"""

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from dlchat import paths
from dlchat.bridge.server import BridgeApp
from dlchat.chat.glossary import Glossary
from dlchat.config import Config, TranslateSection
from dlchat.settings import AppSettings, load_settings
from dlchat.translate.client import ChatTranslator, TranslationResult
from dlchat.translate.prompt import MAX_HINT_TERMS


class GameTermsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = Glossary()

    def test_all_official_names_survive_preprocessing(self):
        for en, zh in self.g.names.items():
            with self.subTest(name=en):
                self.assertEqual(self.g.exact_name(en, "en->zh"), zh)
                reverse = self.g.exact_name(zh, "zh->en")
                self.assertEqual(self.g.names.get(reverse), zh)
                prepared, stash, locked = self.g.apply_slang(en)
                self.assertEqual((prepared, stash, locked), (en, {}, []))
                self.assertEqual(self.g.terms_for(en), [(en, zh)])
        self.assertEqual(self.g.exact_name("门侍", "zh->en"), "The Doorman")
        self.assertEqual(self.g.exact_name("柒！", "zh->en"), "Seven")
        self.assertIsNone(self.g.exact_name("柒", "zh->ja"))
        self.assertIsNone(self.g.exact_name("Warden", "in->zh-TW"))

    def test_conflicting_keep_slang_and_possessives(self):
        for name in ("Toxic Bullets", "Guardian Ward", "Veil Walker", "Warp Stone",
                     "Diviner's Kevlar", "Hunter's Aura", "Enchanter's Emblem",
                     "Patron's Healing", "Grit", "Leech", "Decay",
                     "Toxic building...", "-Fire Rate", "-Spirit Damage"):
            with self.subTest(name=name):
                prepared, stash, locked = self.g.apply_slang(name.replace("'", "’"))
                self.assertEqual(self.g.terms_for(prepared), [(name, self.g.terms[name]["zh"])])
                self.assertFalse(stash or locked)
        prepared, stash, locked = self.g.apply_slang("İ toxic, get Toxic Bullets and push mid")
        self.assertEqual(list(stash.values()), ["toxic"])
        self.assertIn("Toxic Bullets", prepared)
        self.assertIn(("mid", "中路"), locked)

    def test_full_ability_beats_nested_item_or_hero(self):
        for en, zh in self.g.abilities.items():
            with self.subTest(name=en):
                self.assertIn((en, zh), self.g.terms_for("cast " + en))
                self.assertIn((zh, en), self.g.terms_for(zh, "zh->en"))
                self.assertEqual(self.g.exact_name(zh, "zh->en"), en)
                self.assertEqual(self.g.exact_name(en, "en->zh"), self.g.names.get(en, zh))
        self.assertEqual(self.g.terms_for("Baba’s Brew"), [("Baba's Brew", "婆婆泡茶")])
        self.assertEqual(self.g.terms_for("buy Grit"), [("Grit", "刚毅")])
        self.assertEqual(self.g.terms_for("cast Grit"), [("Grit", "隐忍")])
        self.assertEqual(self.g.terms_for("Crackshot"), [("Crackshot", "神枪手")])

    def test_punctuation_in_official_ability_names(self):
        self.assertEqual(self.g.exact_name("Grand Finale!", "en->zh"), "终极大秀！")
        self.assertEqual(self.g.exact_name("人造巨灵！", "zh->en"), "The Great Homunculus!")
        self.assertEqual(self.g.exact_name("back off!", "en->zh"), "退后！")
        self.assertEqual(self.g.exact_name("统治，拉塔尼亚！", "zh->en"), "Rule, Ratannia!")
        self.assertEqual(self.g.exact_name("Warden!", "en->zh"), "沃督")
        self.assertEqual(self.g.terms_for("Grand Finale"), [("Grand Finale", "终结乐章")])

    def test_full_status_beats_embedded_item_and_ability(self):
        for key in ("Ricochet Damage", "Glass Cannon +1", "Reduced bullet armor",
                    "Hexafoil Ward Broken!", "Djinn's Mark Duration", "Petrify Damage",
                    "-Bullet Resist", "+2 Ability Charges", "+35% Extra Souls"):
            zh = self.g.terms[key]["zh"]
            self.assertEqual(self.g.terms_for(key), [(key, zh)])
            self.assertIn((zh, key), self.g.terms_for(zh, "zh->en"))
        self.assertNotIn("Gain infinite ammo and .", self.g.terms)

    def test_aliases_need_a_unique_target(self):
        for word, en in self.g.aliases.items():
            with self.subTest(word=word):
                sample = word + "没大招" if self.g.terms[en]["cat"] == "hero" else "买个" + word
                self.assertIn((word, en), self.g.terms_for(sample, "zh->en"))
        for word in ["警长", "奶奶", "爆头", "打野刀"]:
            self.assertNotIn(word, self.g.aliases)
        for word, en in [("火男", "Infernus"), ("保安", "Warden"), ("蓝牛", "Abrams"),
                         ("刀姐", "Yamato"), ("电男", "Seven"), ("米娜", "Mina")]:
            self.assertEqual(self.g.exact_name(word, "zh->en"), en)
        self.assertIn(("机器人", "Bebop"), self.g.terms_for("机器人没大招", "zh->en"))
        self.assertIn(("大机器人", "walker"), self.g.terms_for("大机器人没了", "zh->en"))

    def test_acronyms_require_context_and_no_collision(self):
        self.assertIn(("HVR", "高速弹"), self.g.terms_for("buy HVR"))
        self.assertIn(("QSR", "魔力装填"), self.g.terms_for("get QSR"))
        self.assertEqual(self.g.terms_for("buy debuff remover"), [("debuff remover", "驱散魔法")])
        self.assertEqual(self.g.terms_for("debuff"), [("Debuff", "减益")])
        for text in ("we can use QSR", "buy TB", "buy WS", "buy hvr"):
            self.assertFalse({"TB", "WS", "HVR", "QSR"} & dict(self.g.terms_for(text)).keys())

    def test_plain_words_and_numbers_do_not_force_names(self):
        for text in ("seven seconds left", "seven vs seven", "my pocket is empty",
                     "silver rank", "thick haze", "outside the wardenhouse"):
            self.assertFalse(set(dict(self.g.terms_for(text))) & self.g.names.keys(), text)
        for text in ("七秒后开团", "我有七个技能点", "我的口袋里有钱", "近战打断"):
            self.assertFalse(set(dict(self.g.terms_for(text, "zh->en")).values())
                             & self.g.names.keys(), text)
        self.assertIn(("Seven", "柒"), self.g.terms_for("focus seven"))
        self.assertEqual(self.g.terms_for("Haze", limit=0), [])

    def test_delivery_and_feeding_are_distinct(self):
        for text in ("打完大怪再送魂瓮", "护送魂瓮", "我去送灵瓮", "来帮忙送个魂瓮"):
            values = dict(self.g.terms_for(text, "zh->en")).values()
            self.assertIn("deliver the urn", values)
            self.assertNotIn("feed", values)
        for text in ("传送石", "发送消息", "送给你", "送他回家", "送个礼物"):
            self.assertNotIn(("送", "feed"), self.g.terms_for(text, "zh->en"))
        self.assertEqual(self.g.exact_phrase("别送了", "zh->en"), "stop feeding")
        self.assertIn(("is fed", "发育很好"), self.g.apply_slang("their abrams is fed")[2])

    def test_multiword_callouts_beat_shorter_keep_tokens(self):
        for text, expected in [("seven no ult", "seven 没大招"), ("im back", "我回来了"),
                               ("my ult is on cd", "my 大招还在冷却"),
                               ("stop feeding", "别送人头了")]:
            prepared, stash, _ = self.g.apply_slang(text)
            self.assertEqual(prepared, expected)
            self.assertFalse(stash)
        text = "<KEEP_A> last game had a smurf and two afk"
        prepared, stash, _ = self.g.apply_slang(text)
        self.assertEqual(list(stash.values()), ["smurf", "afk"])
        self.assertNotIn("<KEEP_A>", stash)
        self.assertEqual(self.g.restore(prepared, stash), text)


class _Backend:
    def __init__(self):
        self.calls = []
        self.answer = "测试译文"
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **params):
        self.calls.append(params["messages"])
        text = self.answer

        async def tokens():
            await asyncio.sleep(0)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])

        return tokens()

    async def close(self):
        pass


class TermPipelineTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = Glossary()

    def make(self, **settings):
        tr = ChatTranslator(TranslateSection(**settings), self.g, data_only=True)
        tr._client = _Backend()
        return tr

    async def test_default_and_disabled_all_routes(self):
        self.assertTrue(TranslateSection().glossary and AppSettings().glossary)
        tr = self.make()
        for text, direction, expected in [
                ("Haze", "en->zh", "岚梦"), ("保安", "zh->en", "Warden"),
                ("别送了", "zh->en", "stop feeding"), ("push mid", "en->zh", "推进中路"),
                ("gg wp", "en->zh", "gg wp"), ("Lurking Terrors", "en->zh", "惊惧潜伏")]:
            self.assertEqual(await tr.translate_full(text, direction), expected)
        self.assertFalse(tr._client.calls)
        tr = self.make(glossary=False)
        for text, direction in [("Haze", "en->zh"), ("别送了", "zh->en"),
                                ("gg wp", "en->zh"), ("Warden is low, push mid", "en->zh")]:
            trace = TranslationResult()
            self.assertEqual(await tr.translate_one(text, direction, trace=trace), ("测试译文", ""))
            self.assertFalse(trace.terms or trace.locked or trace.kept)
            messages = tr._client.calls[-1]
            self.assertEqual(len(messages), 2)
            self.assertNotIn("TERMS", messages[0]["content"])
            self.assertEqual(messages[-1]["content"], text)
        tokens = [t async for t in tr.translate("urn", "en->zh")]
        self.assertEqual(tokens, ["测试译文"])
        self.assertEqual(tr._client.calls[-1][-1]["content"], "urn")

    async def test_model_left_name_intact_and_no_invented_name(self):
        tr = self.make()
        tr._client.answer = "Haze有Toxic Bullets，Warden在附近"
        text = "Haze has Toxic Bullets"
        self.assertEqual(await tr.translate_full(text, "en->zh"), "岚梦有毒弹，Warden在附近")
        tr._client.answer = "他有毒弹"
        self.assertEqual(await tr.translate_full(text, "en->zh"), "他有毒弹")
        tr._client.answer = "施放Grit"
        self.assertEqual(await tr.translate_full("cast Grit", "en->zh"), "施放隐忍")
        tr._client.answer = "火男 is flanking"
        self.assertEqual(await tr.translate_full("火男绕后了", "zh->en", "zh"), "Infernus is flanking")

    async def test_concurrent_diagnostics_match_actual_prompt_limits(self):
        tr = self.make(max_glossary_terms=100)
        a, b = TranslationResult(), TranslationResult()
        await asyncio.gather(tr.translate_one("Warden is low, push mid", "en->zh", trace=a),
                             tr.translate_one("火男绕后了", "zh->en", "zh", trace=b))
        self.assertIn(("Warden", "沃督"), a.terms)
        self.assertIn(("low", "残血"), a.locked)
        self.assertIn(("火男", "Infernus"), b.terms)
        self.assertFalse(b.locked)
        trace = TranslationResult()
        await tr.translate_one(", ".join(list(self.g.names)[:20]), "en->zh", trace=trace)
        self.assertEqual(len(trace.terms), MAX_HINT_TERMS)
        line = tr._client.calls[-1][-1]["content"].splitlines()[0]
        self.assertEqual(line, "TERMS: " + "; ".join(f"{s}={d}" for s, d in trace.terms))


class TermBridgeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.backend = _Backend()
        for patch in (mock.patch.object(paths, "user_dir", return_value=Path(tmp.name)),
                      mock.patch("dlchat.translate.client.AsyncOpenAI", return_value=self.backend),
                      mock.patch("dlchat.translate.client.build_http_client", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.cfg = Config(translate=TranslateSection(
            model="test-model", base_url="http://127.0.0.1:11434/v1", api_key="none"))
        self.app = BridgeApp(self.cfg)
        self.addCleanup(self.app.close)

    def test_all_direct_names_and_phrases_through_batch_without_model(self):
        g = self.app.glossary
        incoming = {**g.abilities, **g.names, **g.phrases}
        outgoing = {}
        for en, zh in [*g.names.items(), *g.abilities.items()]:
            outgoing.setdefault(zh, en)
        outgoing.update(g.phrases_zh)
        for target, table in (("incoming", incoming), ("outgoing", outgoing)):
            entries = list(table.items())
            for start in range(0, len(entries), 4):
                group = entries[start:start + 4]
                items = [{"text": src, "targetLanguage": target} for src, _ in group]
                result = self.app.translate_batch(items, compact=True)
                self.assertEqual([r["translation"] for r in result["results"]],
                                 [dst for _, dst in group], group)
        self.assertFalse(self.backend.calls)

    def test_toggle_rebuilds_cache_and_persists_for_single_and_batch(self):
        app = self.app
        self.assertTrue(app.health(compact=True)["gloss"])
        self.assertTrue(app.config_view()["config"]["dictionary"]["enabled"])
        self.assertTrue(app.translate("别送了", target="outgoing")["viaCache"])
        self.assertEqual(app.translate("Haze")["translation"], "岚梦")
        self.assertFalse(self.backend.calls)
        self.assertTrue(app.update_settings({"glossary": False})["modelReloaded"])
        self.assertFalse(load_settings(self.cfg).glossary)
        self.assertFalse(app.health(compact=True)["gloss"])
        self.assertFalse(app.config_view()["config"]["dictionary"]["enabled"])
        self.assertEqual(app.warm_cache(), 0)
        self.assertEqual(app.translate("Haze")["translation"], "测试译文")
        items = [{"text": "别送了", "targetLanguage": "outgoing"},
                 {"text": "Guardian Ward", "targetLanguage": "incoming"}]
        self.assertEqual([r["translation"] for r in app.translate_batch(items)["results"]],
                         ["测试译文", "测试译文"])
        self.assertEqual(len(self.backend.calls), 3)
        for messages in self.backend.calls:
            self.assertNotIn("TERMS", str(messages))
            self.assertNotIn("LOCKED", str(messages))
        app.update_settings({"glossary": True})
        self.assertEqual([r["translation"] for r in app.translate_batch(items)["results"]],
                         ["stop feeding", "护卫结界"])
        self.assertEqual(len(self.backend.calls), 3)

    def test_restart_respects_saved_off_and_reset_defaults_to_on(self):
        self.app.update_settings({"glossary": False})
        app = BridgeApp(self.cfg)
        self.addCleanup(app.close)
        self.assertFalse(app.translator.cfg.glossary)
        self.assertFalse(app.translate("别送了", target="outgoing").get("viaCache"))
        self.assertTrue(app.update_settings({"reset": True})["ok"])
        self.assertTrue(app.translator.cfg.glossary)
        self.assertTrue(app.translate("别送了", target="outgoing")["viaCache"])

    def test_failed_reload_cannot_publish_a_switch_that_did_not_take_effect(self):
        with mock.patch("dlchat.translate.client.AsyncOpenAI", side_effect=ValueError("bad config")):
            result = self.app.update_settings({"glossary": False})
        self.assertFalse(result["ok"])
        self.assertTrue(load_settings(self.cfg).glossary)
        self.assertTrue(self.app.translator.cfg.glossary)
        self.assertTrue(self.app.translate("别送了", target="outgoing")["viaCache"])

    def test_pending_result_cannot_prime_a_new_cache_after_switch(self):
        previous = self.app._run_async

        def switch_during_call(coro):
            self.app.update_settings({"glossary": False})
            return previous(coro)

        with mock.patch.object(self.app, "_run_async", side_effect=switch_during_call):
            self.assertEqual(self.app.translate("Haze")["translation"], "岚梦")
        self.assertEqual(self.app.translate("Haze")["translation"], "测试译文")
        self.assertEqual(len(self.backend.calls), 1)

    def test_no_warm_cache_when_exact_matching_disabled(self):
        self.cfg.translate.exact_match = False
        app = BridgeApp(self.cfg)
        self.addCleanup(app.close)
        self.assertEqual(app.warm_cache(), 0)
        self.assertEqual(app.translate("Missing Blue")["translation"], "测试译文")

    def test_cache_preserves_the_original_case_of_protected_tokens(self):
        self.assertEqual(self.app.translate("gg wp")["translation"], "gg wp")
        self.assertEqual(self.app.translate("GG WP")["translation"], "GG WP")
        self.assertTrue(self.app.translate("GG WP")["viaCache"])
        self.assertFalse(self.backend.calls)

    def test_sandbox_reports_only_actual_terms_and_checks_output(self):
        self.backend.answer = "沃督残血了"
        test = self.app.settings_test("Warden is low, push mid")
        self.assertEqual(test["method"], "model")
        self.assertIn("Warden=沃督", test["terms"])
        self.assertIn("low=残血", test["locked"])
        self.assertIn("Warden=沃督", test["matchedTerms"])
        self.assertIn("mid=中路", test["missingTerms"])
        self.assertIn("沃督残血了", self.backend.calls[1][-1]["content"])
        cached = self.app.settings_test("Warden is low, push mid")
        self.assertEqual(cached["method"], "cache")
        self.assertFalse(cached["terms"] or cached["locked"] or cached["matchedTerms"])
        self.assertEqual(self.app.settings_test("Haze")["method"], "direct")
        self.app.update_settings({"glossary": False})
        test = self.app.settings_test("Warden is low, push mid")
        self.assertFalse(test["glossaryEnabled"] or test["terms"] or test["locked"])

    def test_dictionary_search_and_disambiguation(self):
        items = self.app.glossary_view("item", "HVR")["items"]
        self.assertIn("High-Velocity Rounds", [v["en"] for v in items])
        items = self.app.glossary_view("ability", "Grit")["items"]
        self.assertIn("隐忍", [v["zh"] for v in items])

    def test_sandbox_reports_a_dropped_keep_word(self):
        self.backend.answer = "怎么这样"
        result = self.app.settings_test("why so toxic")
        self.assertEqual(result["missingKept"], ["toxic"])
        self.backend.answer = "又一个<KEEP_A>"
        result = self.app.settings_test("another smurf")
        self.assertEqual(result["translation"], "又一个smurf")
        self.assertFalse(result["missingKept"])
