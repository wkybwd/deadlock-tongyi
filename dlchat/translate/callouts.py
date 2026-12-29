"""中英游戏喊话里的保留词和倒计时。"""

from __future__ import annotations

import re

from .prompt import MAX_HINT_TERMS


def chinese_to_english(direction: str, source_lang: str) -> bool:
    return direction == "zh->en" or (
        direction == "in->en" and (source_lang or "").lower().startswith("zh")
    )


def with_keep_hint(text: str, stash: dict[str, str]) -> str:
    """匹配结束后再告诉模型标记代表的原词，保留词不会再次触发术语匹配。"""
    if not stash:
        return text
    pairs = "; ".join(f"{key}={word}" for key, word in list(stash.items())[:MAX_HINT_TERMS])
    return f"KEEP: {pairs}\n{text}"


_DIGITS = "零一二三四五六七八九"
_DURATION = re.compile(
    # 「老七」是英雄别名，其后的七秒是独立数字；十七秒等复合数不能拆成七秒。
    r"(?:(?<=老七)|(?<![A-Za-z_\d.第零一二三四五六七八九十百千万两点]))"
    r"(?P<value>\d{1,5}(?:\.\d{1,3})?|[一二三四五六七八九]?十[一二三四五六七八九]?|[零一二三四五六七八九两])"
    r"\s*(?P<unit>秒钟?|分钟|小时|s(?:ecs?|econds?)?(?![A-Za-z]))(?!半)", re.I,
)
_ULT_DELAY = re.compile(_DURATION.pattern + r"\s*后(?:就)?(?=有大|没大|开大)", re.I)
_OTHER_NUMBER = re.compile(r"[\d零一二三四五六七八九十百千万两半几]")
_EN_NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()
_EN_NUMBER = re.compile(r"\b(?:\d+(?:\.\d+)?|" + "|".join(_EN_NUMBERS) + r")\b")
# 只有两边都是同一个肯定指令，才允许补回整段倒计时。不会拿这里的动词替换译文。
_ORDERS = (
    (r"开团|开打", r"engage|initiate|go in|start (?:a|the) fight"),
    (r"抱团|集合", r"group up|regroup"),
    (r"撤|撤退", r"back off|fall back|retreat"),
    (r"推|推进", r"push"),
    (r"推中路?|中推", r"push mid"),
    (r"转线|转点", r"rotate"),
)


def _value(word: str) -> str:
    if word[0].isdigit():
        return word
    if "十" in word:
        tens, ones = word.split("十")
        return str(_DIGITS.index(tens or "一") * 10 + _DIGITS.index(ones or "零"))
    return str(_DIGITS.index(word.replace("两", "二")))


def normalize_durations(source: str) -> str:
    """只规范带单位的数字，保留时间关系和其余原文供匹配、翻译。"""
    return _DURATION.sub(lambda m: _value(m["value"]) + m.group()[len(m["value"]):], source)


def hero_context(text: str) -> str:
    """仅供查词。让「机器人…秒后有大招」与「机器人有大招」共用原有的英雄消歧。"""
    return _ULT_DELAY.sub("", text)


def restore_duration(source: str, text: str) -> str:
    """仅在原文时长唯一、译文位置明确时补单位，不覆盖已有数值或推测多组倒计时。"""
    duration = _DURATION.search(source)
    if not duration:
        return text
    rest = source[:duration.start()] + " " + source[duration.end():]
    if _OTHER_NUMBER.search(rest.replace("老七", "")):
        return text
    value = _value(duration["value"])
    unit = {"分钟": "minute", "小时": "hour"}.get(duration["unit"], "second")
    if float(value) != 1:
        unit += "s"

    numbers = list(_EN_NUMBER.finditer(text))
    if not numbers:
        tail = source[duration.end():]
        order = text.rstrip(".!")
        if duration.start() == 0 and any(
                re.fullmatch(rf"后再?(?:{zh})[！。!]?", tail) and re.fullmatch(en, order, re.I)
                for zh, en in _ORDERS):
            return f"{order} in {value} {unit}{text[len(order):]}"
        return text
    if len(numbers) != 1:
        return text
    match = numbers[0]
    word = match.group()
    number = str(_EN_NUMBERS.index(word)) if word in _EN_NUMBERS else word
    if number != value:
        return text
    before, after = text[:match.start()], text[match.end():]
    # 「wait for seven」可能是在叫人等英雄 Seven，不能擅自改成等七秒。
    if word == "seven" and re.search(r"\bfor\s+$", before, re.I):
        return text
    time_context = re.search(
        r"\b(?:in|after|wait|(?:wait|hold|stall)(?: for me)? for)\s+$", before, re.I,
    )
    end_of_clause = re.fullmatch(r"[.!?…]*|[,;]\s+.*", after)
    remaining = re.fullmatch(r"\s+(?:left|remaining)[.!?…]*", after, re.I)
    if (time_context and end_of_clause) or remaining:
        return f"{before}{word} {unit}{after}"
    return text
