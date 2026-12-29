"""术语表：官方本地化（自动生成）+ 社区俚语（手工）+ 保留英文清单。

整句和独立专名可以直译。其余按原文位置匹配，完整专名先于保留词和俚语，
只在互不重叠的位置做替换或注入译名。
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .. import paths

logger = logging.getLogger(__name__)

DEFAULT_DATA_DIR = paths.data_dir()


# 本地化文件里的碎片（单字母、缩写、代词）当术语只会污染提示词：
# 实测出现过 "s=秒"（因为 he's）、"You=我"、"They're=他们" 这种噪声。
_TERM_STOPLIST = {
    "s", "m", "n", "t", "d", "re", "ve", "ll", "e", "g", "kg", "cm", "mm", "km",
    "you", "your", "yours", "they", "them", "their", "we", "us", "our", "he", "him",
    "his", "she", "her", "it", "its", "i", "me", "my", "the", "a", "an", "of", "to",
    "and", "or", "is", "are", "was", "were", "be", "been", "do", "does", "did",
    "this", "that", "these", "those", "there", "here", "all", "any", "some",
    "on", "in", "at", "by", "for", "with", "from", "as", "so", "if", "but", "not",
}


def contains_word(text: str, term: str) -> bool:
    """按词边界匹配（避免 miss 命中 missing 之类的误伤）。"""
    if not term:
        return False
    if re.search(r"[\u4e00-\u9fff]", term):
        return term in text
    pattern = r"(?<![A-Za-z0-9_])" + re.escape(term.translate(_PUNCT)) + r"(?![A-Za-z0-9_])"
    return re.search(pattern, text.translate(_PUNCT), re.I) is not None


def name_aliases(terms: dict[str, dict]) -> dict[str, str]:
    """中文别名 -> 唯一的英文名字。重名只用于检索，正式中文名不能被别名覆盖。"""
    names = {en: item for en, item in terms.items() if item.get("cat") in ("hero", "item")}
    canonical = {v["zh"] for v in names.values()}
    canonical.update(v["ability_zh"] for v in terms.values() if v.get("ability_zh"))
    choices: dict[str, set[str]] = defaultdict(set)
    for en, item in names.items():
        for alias in item.get("aliases", []):
            if alias and alias not in canonical:
                choices[alias].add(en)
    return {word: next(iter(keys)) for word, keys in choices.items() if len(keys) == 1}


@dataclass(frozen=True)
class _Match:
    start: int
    end: int
    src: str
    dst: str
    kind: str


_EN_START = re.compile(r"(?<![a-z0-9_])(?:[a-z]+|[-+](?=[a-z0-9]))")
_EN_END = re.compile("[a-z0-9_]")
_PUNCT = str.maketrans("’‘‐‑–", "''---")
_EN_NORMALIZE = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZÉ’‘‐‑–", "abcdefghijklmnopqrstuvwxyzé''---")
_ZH_HERO_CONTEXT = re.compile(r"没大|有大|开大|残血|绕后|不见|消失|抓|杀|帮|对面|我方|队友|打野|出装|大招")
_ZH_BUY_CONTEXT = re.compile(r"买|出装|出了|装备|合成|卖|升级")
_COMMON_ITEM_ALIASES = {"近战", "高速", "弹匣", "魔力", "干扰", "扰动", "突击", "净化"}
_URN_DELIVERY = re.compile(r"(?:护送|运送|送|运|交)(?:一下|完|个|下|这个|那个|了)?(?:魂瓮|灵瓮|瓮)")
_BUY_CONTEXT = re.compile(r"\b(?:buy|bought|sell|sold|build|get|rush|equip|item|shop|upgrade|has)\b")
_ABILITY_CONTEXT = re.compile(r"\b(?:ability|skill|cast|casts|casting|cooldown|level up)\b")


def _select_spans(matches: list[_Match]) -> list[_Match]:
    """同一位置只取完整词，另一处独立出现的短词仍可命中。"""
    occupied: set[int] = set()
    out: list[_Match] = []
    for match in sorted(matches, key=lambda m: (
            m.kind not in ("name", "ability", "alias", "abbrev", "detail"), m.start - m.end, m.start)):
        span = range(match.start, match.end)
        if occupied.isdisjoint(span):
            out.append(match)
            occupied.update(span)
    return sorted(out, key=lambda m: m.start)


def _name_in_context(text: str, start: int, end: int, name: str) -> bool:
    """对容易和日常用法混淆的专名，只排除明确的普通词语境。"""
    before, after = text[:start].rstrip(), text[end:].lstrip()
    if name == "seven":
        if re.match(r"(?:seconds?|secs?|s|minutes?|mins?|hours?|days?|times?|kills?|"
                    r"players?|people|souls?|items?|left|hundred|thousand|more|of|vs|versus)\b", after):
            return False
        if re.search(r"\b(?:have|has|got|in|after|about|around|only|six|vs|versus)$", before) and not after:
            return False
    if name == "pocket" and (re.search(r"\b(?:my|your|his|her|in the)$", before)
                             or re.match(r"(?:money|change|watch)\b", after)):
        return False
    if name == "silver" and (re.match(r"(?:rank|medal|lining|tier|coin|bullet|[0-9])\b", after)
                             or re.search(r"\b(?:rank|gold or|gold and)$", before)):
        return False
    if name == "ivy" and before.endswith("poison"):
        return False
    if name == "haze" and re.search(r"\b(?:weather|fog|in a|through the|thick)$", before):
        return False
    return True


class Glossary:
    def __init__(self, data_dir: str | Path = DEFAULT_DATA_DIR):
        self.data_dir = Path(data_dir)
        self.terms: dict[str, dict] = {}
        self.phrases: dict[str, str] = {}
        self.slang: dict[str, str] = {}
        self.keep: list[str] = []
        self.meta: dict = {}
        self._load()
        # 中->英方向的黑名单（见 data/zh_term_blocklist.json 的说明）：
        # 中文没有词边界，单字/常用词条目会大面积误命中，把提示词带偏。
        # 必须在任何 terms_for 调用之前就绪，所以放在 _load() 紧后面。
        raw_block = self._read_json("zh_term_blocklist.json", {})
        self._zh_block: set[str] = {
            # lstrip("\ufeff")：防止用记事本编辑后 BOM 混进第一个词条（那会让它漏网）
            k.lstrip("\ufeff").strip()
            for k in (raw_block.get("block") or [])
            if isinstance(k, str) and k.strip()
        }

        # 正式专名优先。同名排序键 Doorman 不应覆盖 The Doorman。
        self.names = {en: v["zh"] for en, v in self.terms.items() if v.get("cat") in ("hero", "item")}
        self.abilities = {en: v["ability_zh"] for en, v in self.terms.items() if v.get("ability_zh")}
        self.aliases = name_aliases(self.terms)
        self._names_en = {en.lower().translate(_PUNCT): zh
                          for en, zh in {**self.abilities, **self.names}.items()}
        self._names_zh: dict[str, str] = {}
        for en, zh in [*self.names.items(), *self.abilities.items()]:
            self._names_zh.setdefault(zh, en)
        self._zh_index: dict[str, str] = {}
        for en, item in self.terms.items():
            self._zh_index.setdefault(item["zh"], en)
        for en, zh in self.slang.items():
            self._zh_index.setdefault(zh, en)

        # 人工审校的 中文->英文 词条（data/deadlock_zh2en.json，结构是
        # {"送": {"en": "feed", "kind": "slang"}}）。
        # 这一层**允许单字**（送=feed 这种），因为它是我们逐条整理过的；
        # 而下面 _zh_index 的兜底匹配仍然只认 ≥2 字，避免"上=Up"这类噪音。
        #
        # 这里曾经读 data/glossary_zh.json —— 那是同一份数据的扁平副本
        # （104 条逐条相同、零冲突），两份并存等于"改一份不会同步另一份"。
        # 已于 2026-09-20 合并到这一份（它多了 kind 字段，信息更全）。
        raw_zh = self._read_json("deadlock_zh2en.json", {})
        self.zh_terms: dict[str, str] = {}
        for k, v in raw_zh.items():
            if k.startswith("_") or not isinstance(v, dict):
                continue
            en = v.get("en")
            if isinstance(en, str) and en:
                self.zh_terms[k] = en
        self._build_indexes()
        # 中->英整句直译：手写的中文常用语命中就直接返回，不叫模型（否则模型会瞎翻，
        # 例如 "别送了" 被翻成 "skip urn"）。这条优先于反向术语表。
        self.phrases_zh: dict[str, str] = {
            k: v for k, v in self._read_json("phrases_zh.json", {}).items()
            if not k.startswith("_")
        }
        self._phrases_rev = {v: k for k, v in self.phrases.items()}
        self._phrases_rev.update(self.phrases_zh)

    # ---- 加载 ----

    def _read_json(self, name: str, default):
        path = self.data_dir / name
        if not path.exists():
            logger.warning("术语文件缺失: %s", path)
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            logger.error("术语文件解析失败 %s: %s", path, e)
            return default

    def _load(self) -> None:
        data = self._read_json("glossary.json", {})
        self.terms = data.get("terms", {})
        self.meta = data.get("meta", {})
        self.phrases = self._read_json("phrases.json", {})
        # ⚠️ templates.json（带 {hero_name} 这类占位符的整句）**故意不读**：
        # 它是生成器的产物、目前没有任何消费者 —— 聊天轮盘里带占位符的句子
        # 在 mod 方案下根本不会以英文形态出现在聊天行里（游戏早就把它本地化了）。
        # 需要"把 {s:param_1} 填进去再整句直译"时，从这里 read_json 回来即可，
        # 数据一直由 build_glossary.py 维护着。
        self.slang = {k: v for k, v in self._read_json("slang.json", {}).items()
                      if not k.startswith("_")}
        keep = self._read_json("keep_as_is.json", {})
        self.keep = [w for w in keep.get("keep", []) if w]
        # 保留英文清单与俚语表的**矛盾**要在这里判定：同一个词两边都有时，stash 先跑，
        # 词被换成占位符 → 模型根本看不到它 → 俚语那条规则永远不会生效
        # （实测 afk/ult/b/ks/wp 等 15 个词全是这个下场：既不翻也不解释）。
        #
        # 规矩：**keep_as_is 优先**。它是逐词人工写下来的，比通用俚语表更贴近中文玩家的
        # 实际说法（中文玩家就是打 afk/ult/b/ks/wp，不会打「大招」「挂机」）。
        # 文件层面已经清过一遍（slang.json 不再重复这些词），这里再兜一道：
        # 真遇到重叠就丢掉俚语那条并打日志 —— 沉默地让两条规则同时失效是最坏的结果。
        overrides = {str(w).lower() for w in (keep.get("_slang_overrides") or [])}
        clash = sorted({w.lower() for w in self.keep} & {k.lower() for k in self.slang})
        if clash:
            keep_set = {w.lower() for w in self.keep}
            unnamed = sorted(set(clash) - overrides)
            if unnamed:
                logger.warning("slang.json 与 keep_as_is 重叠（按保留英文处理，建议清理数据）: %s",
                               ", ".join(unnamed))
            self.slang = {k: v for k, v in self.slang.items()
                          if k.lower() not in keep_set}
        # 英->中方向的黑名单（见 data/en_term_blocklist.json 的说明）
        raw_en_block = self._read_json("en_term_blocklist.json", {})
        self._en_block: set[str] = {
            k.lstrip("\ufeff").strip().lower()
            for k in (raw_en_block.get("block") or [])
            if isinstance(k, str) and k.strip()
        }
        logger.info("术语表: %d 术语 / %d 整句 / %d 俚语 / %d 保留词",
                    len(self.terms), len(self.phrases), len(self.slang), len(self.keep))

    def _build_indexes(self) -> None:
        # 只枚举这一句里出现的首词或首字。避免每句创建四千多个正则并重排中文索引。
        by_key: dict[str, tuple[str, str, str]] = {}
        abbreviations: dict[str, set[str]] = defaultdict(set)
        for en, item in self.terms.items():
            kind = "detail" if item.get("cat") in ("ability", "status") else "term"
            if en in self.names:
                kind = "name"
            elif en in self.abilities:
                kind = "ability"
            if not self._is_noise_term(en):
                by_key[en.lower().translate(_PUNCT)] = (en, item["zh"], kind)
            for alias in item.get("en_aliases", []):
                abbreviations[alias].add(en)
        for en, zh in self.slang.items():
            by_key[en.lower().translate(_PUNCT)] = (en, zh, "slang")
        for en in self.keep:
            by_key[en.lower()] = (en, en, "keep")
        for alias, choices in abbreviations.items():
            key = alias.lower()
            if len(choices) != 1 or key in _TERM_STOPLIST or key in self._en_block:
                continue
            # TB/WS 等重名缩写只在词库页展示，保留词和现有完整词始终优先。
            by_key.setdefault(key, (alias, self.names[next(iter(choices))], "abbrev"))
        self._en_index: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
        for key, (src, dst, kind) in by_key.items():
            first = _EN_START.match(key)
            if first:
                self._en_index[first.group()].append((key, src, dst, kind))

        # 正名 > 人工审校 > 无歧义别名 > 普通反向索引。
        zh_map = {}
        for zh, en in self._zh_index.items():
            if self._zh_allowed(zh):
                category = self.terms.get(en, {}).get("cat")
                zh_map[zh] = (en, "detail" if category in ("ability", "status") else "term")
        zh_map.update({zh: (en, "alias") for zh, en in self.aliases.items() if zh not in self._zh_block})
        zh_map.update({zh: (en, "curated") for zh, en in self.zh_terms.items()
                       if self._zh_allowed(zh, curated=True)})
        zh_map.update({zh: (en, "ability" if self.abilities.get(en) == zh else "name")
                       for zh, en in self._names_zh.items()})
        self._zh_by_first: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        for zh, (en, kind) in zh_map.items():
            if zh:
                self._zh_by_first[zh[0]].append((zh, en, kind))

    def _english_matches(self, text: str) -> list[_Match]:
        # 只折叠 ASCII 大小写，避免 İ 等字符 lower() 扩展后把后续原文下标挤偏。
        norm = text.translate(_EN_NORMALIZE)
        matches = []
        for first in _EN_START.finditer(norm):
            start = first.start()
            for key, src, dst, kind in self._en_index.get(first.group(), ()):
                end = start + len(key)
                if not norm.startswith(key, start) or _EN_END.match(norm, end):
                    continue
                if kind == "name" and not _name_in_context(norm, start, end, key):
                    continue
                if kind == "abbrev" and (not _BUY_CONTEXT.search(norm)
                                         or (len(src) <= 3 and text[start:end] != src)):
                    continue
                if kind == "name" and src in self.abilities and _ABILITY_CONTEXT.search(norm):
                    # 同名技能和装备（如 Grit）默认保留装备义，明确谈技能时切换。
                    dst, kind = self.abilities[src], "ability"
                matches.append(_Match(start, end, src, dst, kind))
        return _select_spans(matches)

    def _chinese_matches(self, text: str) -> list[_Match]:
        matches = [_Match(m.start(), m.end(), m.group(), "deliver the urn", "curated")
                   for m in _URN_DELIVERY.finditer(text)]
        for start, ch in enumerate(text):
            for zh, en, kind in self._zh_by_first.get(ch, ()):
                if not text.startswith(zh, start):
                    continue
                end = start + len(zh)
                if (zh == "机器人" and zh in self.aliases and not text[:start].endswith("大")
                        and re.match(r"没大|有大|开大|绕后|出装|勾|钩", text[end:])):
                    en, kind = self.aliases[zh], "alias"
                if kind == "alias":
                    item = self.terms[en]["cat"] == "item"
                    if item and (len(zh) == 1 or zh in _COMMON_ITEM_ALIASES) and not _ZH_BUY_CONTEXT.search(text):
                        continue
                    if not item and len(zh) == 1 and not _ZH_HERO_CONTEXT.search(text):
                        continue
                    if zh == "七" and re.match(r"[十百千万秒分钟个次人级点]", text[end:]):
                        continue
                if zh == "口袋" and (text[:start].endswith("的") or text[end:].startswith(("里", "中"))):
                    continue
                if zh == "我的" and text[end:end + 1].isalpha():
                    continue
                if zh in ("送", "送了") and (
                        text[max(0, start - 1):start] in {"传", "发", "护", "运", "赠", "接"}
                        or re.match(r"货|给|信|达|[他她你我]|(?:个|份)?礼物", text[end:])):
                    continue
                matches.append(_Match(start, end, zh, en, kind))
        return _select_spans(matches)

    def exact_name(self, text: str, direction: str) -> str | None:
        """先查完整专名，再忽略句尾语气标点。Grand Finale! 的感叹号属于技能名。"""
        raw = text.strip()
        if direction in ("en->zh", "out->zh"):
            key = raw.lower().translate(_PUNCT)
            return self._names_en.get(key) or self._names_en.get(key.rstrip(".!。！"))
        if direction in ("zh->en", "in->en"):
            if raw in self._names_zh:
                return self._names_zh[raw]
            key = raw.rstrip(".!。！")
            if key in self._names_zh:
                return self._names_zh[key]
            if (len(key) > 1 and key not in self.zh_terms and key not in self._zh_block
                    and key not in _COMMON_ITEM_ALIASES):
                return self.aliases.get(key)
        return None

    # ---- 查询 ----

    def exact_phrase(self, text: str, direction: str = "en->zh") -> str | None:
        """整句命中聊天轮盘等固定短语（仅英↔简中支持零延迟词典直译，其他目标语言交由模型）。"""
        if direction not in ("en->zh", "out->zh", "zh->en", "in->en"):
            return None
        key = text.strip().rstrip(".!。！").lower()
        table = self.phrases if direction in ("en->zh", "out->zh") else self._phrases_rev
        for src, dst in table.items():
            if src.strip().rstrip(".!。！").lower() == key:
                return dst
        return None

    def keep_tokens(self, text: str) -> list[str]:
        return sorted({text[m.start:m.end] for m in self._english_matches(text) if m.kind == "keep"})

    @property
    def phrase_keys(self) -> set[str]:
        """已知的聊天短语/词（给小写比较用），供 HUD 过滤判断"像不像人话"。"""
        keys = {p.strip().lower() for p in self.phrases}
        keys |= {s.strip().lower() for s in self.slang}
        keys |= {k.strip().lower() for k in self.keep}
        return {k for k in keys if k}

    @property
    def zh_ui_strings(self) -> set[str]:
        """游戏官方本地化里的中文串：OCR 出来的这些多半是界面文字而不是聊天。"""
        return {item["zh"] for item in self.terms.values() if item.get("zh")}

    def terms_for(self, text: str, direction: str = "en->zh",
                  limit: int = 12) -> list[tuple[str, str]]:
        """只为实际命中且未重叠的词提供提示。专名优先占用提示额度。"""
        if limit <= 0:
            return []
        tgt = direction.partition("->")[2].lower() or "zh"
        if tgt.startswith("zh") and not direction.startswith("zh->"):
            matches = self._english_matches(text)
        elif not tgt.startswith("zh") and (direction.startswith("zh->") or re.search(r"[\u4e00-\u9fff]", text)):
            matches = self._chinese_matches(text)
        else:
            return []
        result: list[tuple[str, str]] = []
        seen: set[str] = set()
        for m in sorted(matches, key=lambda m: (
                m.kind not in ("name", "ability", "alias", "abbrev"), m.kind == "term")):
            if m.kind == "keep" or m.src.lower() in seen:
                continue
            result.append((m.src, m.dst))
            seen.add(m.src.lower())
            if len(result) >= limit:
                break
        return result

    def _zh_allowed(self, zh: str, curated: bool = False) -> bool:
        """中->英方向：这个中文术语允不允许被注入提示词。

        两道闸（都是实测踩坑后加的，别删）：
          1. 黑名单（data/zh_term_blocklist.json）——「上」命中「马上到/早上好/上路」，
             「他们」是菜单文本里的代词（英文写成 "They're"），这类一律不注入。
          2. 单字只认**人工审校层**（deadlock_zh2en.json，逐条确认过「送=feed」）：
             兜底反向索引里的单字一律不注入 —— 中文没有词边界，做不到"只有独立成句
             才算黑话"，实测「上=go」会把「马上到」带偏。
        """
        if not zh or zh in self._zh_block:
            return False
        return len(zh) >= 2 or curated

    def localize_names(self, text: str, direction: str,
                       hints: list[tuple[str, str]]) -> str:
        """只替换模型原样留下、且本句确实提示过的专名。不猜测或补写遗漏内容。"""
        if direction in ("en->zh", "out->zh"):
            matches = self._english_matches(text)
            names = {src: dst for src, dst in hints
                     if dst in (self.names.get(src), self.abilities.get(src))}
        elif direction in ("zh->en", "in->en"):
            matches = self._chinese_matches(text)
            names = {src: dst for src, dst in hints
                     if dst in (self._names_zh.get(src), self.aliases.get(src))}
        else:
            return text
        # 使用原文消歧后的译名。译文可能已把 cast 翻成「施放」，不能在译文里改回装备义。
        for m in reversed(matches):
            if m.src in names:
                text = text[:m.start] + names[m.src] + text[m.end:]
        return text

    def apply_slang(self, text: str) -> tuple[str, dict[str, str], list[tuple[str, str]]]:
        """只改写未被完整专名占用的原文区间，不在替换结果上继续做子串替换。"""
        stash: dict[str, str] = {}
        locked: dict[str, str] = {}
        pieces: list[str] = []
        cursor = 0
        marker = 0
        matches = self._english_matches(text)
        has_hero = any(m.kind == "name" and self.terms[m.src]["cat"] == "hero" for m in matches)
        for m in matches:
            if m.kind not in ("keep", "slang"):
                continue
            pieces.append(text[cursor:m.start])
            cursor = m.end
            if m.kind == "keep":
                # 隔离的数字占位符容易被小模型当成击杀数。用字母标签，避开玩家原文。
                while True:
                    suffix = chr(65 + marker % 26) * (1 + marker // 26)
                    key = f"<KEEP_{suffix}>"
                    marker += 1
                    if key not in text:
                        break
                stash[key] = text[m.start:m.end]
                pieces.append(key)
            else:
                dst = "不见了" if has_hero and m.src in ("miss", "missing") else m.dst
                pieces.append(dst)
                locked[m.src] = dst
        pieces.append(text[cursor:])
        return "".join(pieces), stash, list(locked.items())

    @staticmethod
    def has_untranslated_words(text: str, stash: dict[str, str]) -> bool:
        for marker in stash:
            text = text.replace(marker, "")
        return bool(re.search(r"[A-Za-z]", text))

    @staticmethod
    def restore(text: str, stash: dict[str, str]) -> str:
        for key, token in stash.items():
            text = text.replace(key, token)
        return text

    def reverse_slang(self, text: str) -> str:
        """供离线调用者复用同一套匹配规则。"""
        out = text
        for match in reversed(self._chinese_matches(text)):
            out = out[:match.start] + " " + match.dst + " " + out[match.end:]
        return re.sub(r"\s{2,}", " ", out).strip()

    def _is_noise_term(self, term: str) -> bool:
        """判断某个"术语"是不是本地化碎片/日常词，不值得注入提示词。

        四道闸（每一道都有实测依据）：
          1. 停用词表：本地化文件里有 "You=我"、"They're=他们" 这种代词条目；
          2. 黑名单（data/en_term_blocklist.json）：键本身就是日常英语词 ——
             "their shrine is down" 注入 Down=下、"nice fight" 注入 Fight=进攻；
          3. 排除撇号缩写，保留正式专名和多词技能名；
          4. 长度/符号碎片：实测出现过 "s=秒"（因为 he's）、"+ DPS and +m radius"。
        """
        t = term.strip().lower().rstrip("'’")
        if not t:
            return True
        if t.translate(_PUNCT) in self._names_en:
            return False
        if t in self._en_block:
            return True
        cat = self.terms.get(term, {}).get("cat")
        if cat in ("ability", "status") and re.match(r"^[-+](?:\d+%? )?[a-z]", t):
            return False
        if ("'" in term or "’" in term) and not (cat in ("ability", "status") and " " in t):
            return True
        if t in _TERM_STOPLIST:
            return True
        # 单个拉丁字母 / 纯符号
        if len(t) == 1 and t.isalpha():
            return True
        # 只有 2 个字符且不是常见游戏词（hp/ap/cd 这类由 slang 负责）
        if len(t) == 2 and t.isalpha() and t not in {"hp", "mp", "ap", "ad", "cd", "tp"}:
            return True
        # 其他数字/符号开头的碎片（"+ DPS and +m radius" 等）
        if not t[0].isalpha():
            return True
        return False
