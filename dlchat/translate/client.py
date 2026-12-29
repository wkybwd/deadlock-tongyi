"""翻译客户端：OpenAI 兼容接口（本地 Ollama / 云端 DeepSeek 等都走这里）。

与 fanyi-v5 的语音翻译器相比，这里多了三件事：
1. 整句短语直译（聊天轮盘）——命中就零延迟返回，不烧模型
2. 术语约束（官方术语表 + 社区俚语 + 保留英文清单）
3. 译后清洗——小模型常见毛病：漏控制符、加引号、加"翻译："、输出拼音
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import AsyncIterator
from urllib.parse import urlsplit

import httpx
from openai import AsyncOpenAI

from . import callouts
from ..chat.glossary import Glossary
from ..config import TranslateSection
from .prompt import MAX_HINT_TERMS, build_messages, is_receive_direction, target_of

logger = logging.getLogger(__name__)

# 本地后端地址（这些要走直连，绕开系统代理）
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

# DeepSeek 官方端点。只有它认 thinking 开关；别的 OpenAI 兼容端点收到未知字段
# 有的会直接 400，所以必须按端点分流，不能无脑发。
DEEPSEEK_HOST = "api.deepseek.com"


def is_local_url(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host in _LOCAL_HOSTS or host.startswith("127.") or host.endswith(".local")


def is_deepseek_url(url: str) -> bool:
    """是不是 DeepSeek 官方端点（决定要不要发 thinking / 报云端错误文案）。"""
    host = (urlsplit(url).hostname or "").lower()
    return host == DEEPSEEK_HOST or host.endswith("." + DEEPSEEK_HOST)


def describe_error(exc: BaseException) -> str:
    """把后端异常翻译成"玩家看得懂、能照着修"的一句话。

    背景：以前所有失败都汇成一句 ``translate_failed``，云端配错了（key 没填 / 余额空 /
    限流）在游戏里完全看不出来 —— 而这是本工具唯一需要用户自己配的东西。
    状态码优先（最准），拿不到再退回关键词匹配。
    """
    status = getattr(exc, "status_code", None)
    if status is None:
        resp = getattr(exc, "response", None)
        status = getattr(resp, "status_code", None)
    if status == 401 or status == 403:
        return "API Key 无效或未设置（在 http://localhost:8791/settings 里填）"
    if status == 402:
        return "账户余额不足，请到 DeepSeek 平台充值"
    if status == 429:
        return "请求被限流（稍后会自动恢复；也可在面板切回本地 Ollama）"
    if isinstance(status, int) and 500 <= status < 600:
        return f"DeepSeek 服务端错误（HTTP {status}），稍后重试"

    text = f"{type(exc).__name__}: {exc}"
    low = text.lower()
    if "401" in low or "invalid_api_key" in low or "authentication" in low:
        return "API Key 无效或未设置（在 http://localhost:8791/settings 里填）"
    if "402" in low or "insufficient balance" in low:
        return "账户余额不足，请到 DeepSeek 平台充值"
    if "429" in low or "rate limit" in low:
        return "请求被限流（稍后会自动恢复；也可在面板切回本地 Ollama）"
    if "timeout" in low or "timed out" in low:
        return "请求超时（云端要能出网：检查系统代理是否在跑）"
    if "connect" in low or "getaddrinfo" in low or "name resolution" in low:
        return "连不上后端（网络/代理问题）"
    return text[:160]


def build_http_client(base_url: str, timeout_s: float,
                      direct_deepseek: bool = True) -> httpx.AsyncClient | None:
    """按端点决定是否绕过系统代理直连。

    1) 本地后端（Ollama）：必须绕过系统代理，否则开着 v2rayN/Clash 时请求会被塞进代理报 503。
    2) DeepSeek 官方端点：当 direct_deepseek=True（默认）时也绕过系统代理直连，避免国内玩家
       挂海外代理/加速器把本该 0.4s 返回的国内接口绕到海外变成 2~3s；若处于必须走代理的
       网络环境，可在浏览器设置页关闭「DeepSeek 直连」。
    3) 其他海外云端端点（OpenAI/OpenRouter 等）：返回 None，保留系统代理行为。
    """
    if is_local_url(base_url):
        return httpx.AsyncClient(trust_env=False, timeout=timeout_s)
    if direct_deepseek and is_deepseek_url(base_url):
        return httpx.AsyncClient(trust_env=False, timeout=timeout_s)
    return None

# 小模型可能漏出来的控制符 / 特殊 token
_CONTROL_RE = re.compile(r"<[｜|][^>]*[｜|]>|<\|[^|]*\|>|</?s>|<eos>|<pad>")
# 模型把提示词里的 "TERMS: a=b; c=d" / "LOCKED: ..." 那行当正文抄进译文了
# （实测 1.8B 会这样）
_TERMS_LEAK_RE = re.compile(
    r"^\s*(?:(?:TERMS|LOCKED)\s*[:：]|KEEP\s*[:：]\s*<KEEP_[A-Z]+>\s*=).*$", re.I | re.M,
)
# 连同 LOCKED 下面那句中文说明一起吃掉（模型偶尔会连着抄）
_LOCKED_NOTE_RE = re.compile(r"^\s*（LOCKED[^）]*）\s*$", re.M)
# 模型爱加的前缀
_PREFIX_RE = re.compile(
    r"^\s*(翻译|译文|中文|英文|translation|translated|output|english|chinese)\s*[:：]\s*",
    re.I,
)
_QUOTE_CHARS = "\"'“”‘’「」『』"
# 玩家也会道歉或说自己做不到。只过滤模型自述和明确拒绝翻译、处理请求的回复。
_REFUSAL_RE = re.compile(
    r"作为(?:一个|一名)?(?:AI|人工智能|语言模型)|\bas an? (?:AI|language model)\b"
    r"|(?:无法|不能|没法)(?:为[你您]|帮[你您])?(?:提供|完成|进行|继续|处理|满足|执行)?"
    r"(?:这[个段项句话份]?|[该此]|[你您]的)?(?:翻译|译文|请求)"
    r"|\bI (?:cannot|can['’]t|am unable to) (?:translate\b|provide (?:a |the )?translation\b"
    r"|(?:help|assist|comply) with (?:that\b|(?:this|your|the) request\b))",
    re.I,
)


@dataclass
class TranslationResult:
    """一条请求独享的最终结果和诊断。缓存和游戏回包不保存提示内容。"""
    clean: str = ""
    error: str = ""
    method: str = ""
    terms: list[tuple[str, str]] = field(default_factory=list)
    locked: list[tuple[str, str]] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


class ChatTranslator:
    def __init__(self, cfg: TranslateSection, glossary: Glossary,
                 data_only: bool = False):
        self.cfg = cfg
        self.glossary = glossary
        self._client: AsyncOpenAI | None = None
        self._http_client: httpx.AsyncClient | None = None
        self._history: dict[str, deque] = {}
        self._last_request = 0.0
        self._lock = asyncio.Lock()
        self._ready = False
        self.last_clean = ""
        # 上一次失败的原因（人话，见 describe_error）。桥把它原样带给 mod 面板，
        # 否则游戏里只能看到一句笼统的"翻译失败"。
        self.last_error = ""
        if not data_only:
            direct_ds = bool(getattr(cfg, "direct_deepseek", True))
            self._http_client = build_http_client(cfg.base_url, cfg.timeout_s,
                                                  direct_deepseek=direct_ds)
            if self._http_client is not None:
                kind = "本地后端" if is_local_url(cfg.base_url) else "DeepSeek 直连"
                logger.info("%s %s：已绕过系统代理直连", kind, cfg.base_url)
            self._client = AsyncOpenAI(
                api_key=cfg.api_key or "none",
                base_url=cfg.base_url,
                timeout=cfg.timeout_s,
                max_retries=0,  # 自己控制重试节奏
                http_client=self._http_client,
            )

    # ---------- 公共 API ----------

    async def translate(self, text: str, direction: str,
                        source_lang: str = "en") -> AsyncIterator[str]:
        """流式调用保留原 token 接口，结束后可以读 last_clean。"""
        result = TranslationResult()
        async for token in self._translate(text, direction, source_lang, result):
            yield token
        self.last_clean, self.last_error = result.clean, result.error

    async def translate_one(self, text: str, direction: str,
                            source_lang: str = "en", *,
                            trace: TranslationResult | None = None) -> tuple[str, str]:
        """单条和批量共用同一条流水线，结果不依赖并发请求共享的 last_*。"""
        result = trace if trace is not None else TranslationResult()
        async for _ in self._translate(text, direction, source_lang, result):
            pass
        return result.clean, result.error

    async def translate_full(self, text: str, direction: str,
                             source_lang: str = "en") -> str:
        """非流式便捷接口，保留 last_clean 和 last_error 供旧调用方读取。"""
        clean, error = await self.translate_one(text, direction, source_lang)
        self.last_clean, self.last_error = clean, error
        return clean

    async def _translate(self, text: str, direction: str, source_lang: str,
                         result: TranslationResult) -> AsyncIterator[str]:
        text = (text or "").strip()
        if not text:
            return
        exact = self._exact(text, direction)
        if exact is not None:
            result.method, result.clean = "direct", exact
            yield exact
            return

        prepared, stash, locked = self._prepare(text, direction, source_lang)
        result.kept = list(stash.values())
        # 只允许确实改写过的英文短句就地返回。俄/日/韩等本来也没有拉丁字母。
        if (stash or locked) and not self.glossary.has_untranslated_words(prepared, stash):
            done = re.sub(r"\s{2,}", " ", self.glossary.restore(prepared, stash)).strip()
            done = re.sub(r"(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff])", "", done)
            if done:
                result.method, result.clean = "dictionary", done
                yield done
                return

        terms = self._hints_for(prepared, direction, locked)
        result.method = "model"
        result.locked = locked[:MAX_HINT_TERMS]
        result.terms = terms
        messages = build_messages(
            callouts.with_keep_hint(prepared, stash), direction, terms,
            keep_all=self.glossary.keep if self.cfg.glossary else [],
            history=self._history_for(direction),
            extra=self.cfg.system_extra,
            locked=result.locked,
            source_lang=source_lang,
            glossary_enabled=self.cfg.glossary,
        )

        for attempt in range(self.cfg.max_retries + 1):
            raw = ""
            result.error = ""
            try:
                await self._rate_limit()
                stream = await self._client.chat.completions.create(
                    model=self.cfg.model,
                    messages=messages,
                    temperature=self.cfg.temperature,
                    top_p=self.cfg.top_p,
                    max_tokens=self.cfg.max_tokens,
                    stream=True,
                    extra_body=self._extra_body(),
                )
                async for chunk in stream:
                    if not chunk.choices:
                        continue
                    piece = getattr(chunk.choices[0].delta, "content", None)
                    if piece:
                        raw += piece
                        yield piece
            except Exception as e:  # noqa: BLE001
                result.error = describe_error(e)
                logger.warning("翻译失败(第 %d 次): %s", attempt + 1, result.error)
                if getattr(e, "status_code", None) in (400, 401, 402, 403, 429):
                    return
                if "timeout" in type(e).__name__.lower() or "timed out" in str(e).lower():
                    return
            else:
                cleaned = self._postprocess(raw, stash, direction, text,
                                            source_lang=source_lang, terms=terms)
                if cleaned:
                    self._remember(direction, text, cleaned)
                    result.clean = cleaned
                    return
                logger.warning("空译文(第 %d 次): %r", attempt + 1, text)
            if attempt < self.cfg.max_retries:
                await asyncio.sleep(0.4 * (attempt + 1))

        if not result.error and is_deepseek_url(self.cfg.base_url):
            if getattr(self.cfg, "thinking", "auto") != "off":
                result.error = ("模型只输出了思考过程，没有译文："
                                "把 config.yaml 的 translate.thinking 设成 off")
            else:
                result.error = "模型返回空译文（换一个模型试试）"

    def reset_context(self, direction: str | None = None) -> None:
        if direction is None:
            self._history.clear()
        else:
            self._history.pop(direction, None)

    async def prewarm(self) -> bool:
        """预热：让 Ollama 把模型载入显存，避免第一条消息等好几秒。"""
        try:
            # gg 在术语开启时会直接走保留词路径，不能用它验证本地模型是否已加载。
            out = await self.translate_full("hello there", "en->zh")
            self.reset_context()
            self._ready = bool(out)
            return self._ready
        except Exception as e:  # noqa: BLE001
            logger.warning("翻译后端预热失败: %s", e)
            return False

    async def ping(self) -> tuple[bool, str]:
        """自检：返回 (是否可用, 说明)。"""
        try:
            models = await self._client.models.list()
            names = [m.id for m in getattr(models, "data", [])][:6]
            return True, f"后端可用，模型示例: {', '.join(names) if names else '(未列出)'}"
        except Exception as e:  # noqa: BLE001
            return False, f"连不上翻译后端: {e}"

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None
        if self._http_client is not None:
            try:
                await self._http_client.aclose()
            except Exception:  # noqa: BLE001
                pass
            self._http_client = None

    # ---------- 内部 ----------

    def _extra_body(self) -> dict | None:
        """按端点分流附加参数（发错了会被拒参，所以不能合并成一个 dict）。

        · 本地 Ollama：keep_alive —— 默认空闲 5 分钟就把模型从显存卸载，下次翻译要
          重新载入（实测 5~40 秒），游戏里表现为"隔一会儿第一条特别慢"。设长一点，
          整局游戏模型都常驻。云端接口不认这个字段。
        · DeepSeek：thinking=disabled —— 它**默认开启思考模式且 effort=high**，一句
          "mid no" 会先产出几百上千 token 的思维链，直接撞 timeout；而且思考模式下
          temperature 被忽略、top_p 被抬到 >=0.95。游戏聊天翻译不需要思考。
        """
        extra: dict = {}
        if is_local_url(self.cfg.base_url):
            if getattr(self.cfg, "keep_alive", ""):
                extra["keep_alive"] = self.cfg.keep_alive
        elif is_deepseek_url(self.cfg.base_url):
            if getattr(self.cfg, "thinking", "auto") == "off":
                extra["thinking"] = {"type": "disabled"}
        return extra or None

    def _exact(self, text: str, direction: str) -> str | None:
        if not self.cfg.glossary or not self.cfg.exact_match:
            return None
        hit = self.glossary.exact_name(text, direction) or self.glossary.exact_phrase(text, direction)
        if hit:
            logger.debug("短语直译命中: %r -> %r", text, hit)
        return hit

    def _prepare(self, text: str, direction: str,
                 source_lang: str = "en") -> tuple[str, dict[str, str],
                                                   list[tuple[str, str]]]:
        """译前改写。返回 (改写后文本, 占位符表, 已预先译好的词表)。"""
        if (self.cfg.glossary and target_of(direction) == "zh"
                and (source_lang or "en").lower().startswith("en")):
            return self.glossary.apply_slang(text)
        if self.cfg.glossary and callouts.chinese_to_english(direction, source_lang):
            text = callouts.normalize_durations(text)
        return text, {}, []

    def _hints_for(self, prepared: str, direction: str,
                   locked: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """给提示词准备**术语表命中**项（不含 locked，那一份单独传给 build_messages）。

        `locked` 里的词已经在译前被替换成中文了，属于最高优先级的约束
        （就是它们决定了正文里那几个中文字的读法），由 prompt 层单独渲染成 LOCKED 行；
        这里只负责把术语表命中项去重后给它 —— 同一个来源词不能两个地方都出现，
        否则提示行逐字重复，白烧 token 还容易让模型当成两件事。

        以前这里只查术语表，而正文已经被改写 —— 结果最该锁术语的那些短句
        （"push mid and get urn"）一条 TERMS 都拿不到。
        """
        if not self.cfg.glossary:
            return []
        limit = min(max(int(self.cfg.max_glossary_terms), 0), MAX_HINT_TERMS)
        if not limit:
            return []
        taken = {src.lower() for src, _ in locked}
        out: list[tuple[str, str]] = []
        lookup = callouts.hero_context(prepared) if direction in ("zh->en", "in->en") else prepared
        for src, dst in self.glossary.terms_for(lookup, direction,
                                                limit=limit + len(taken)):
            if lookup != prepared and src not in prepared:
                continue
            if src.lower() in taken:
                continue
            taken.add(src.lower())
            out.append((src, dst))
            if len(out) >= limit:
                break
        return out

    def _history_for(self, direction: str) -> list[tuple[str, str]]:
        # 对称地：发送方向不带上文（见 _remember）
        if self.cfg.context_window <= 0 or not is_receive_direction(direction):
            return []
        hist = self._history.get(direction)
        return list(hist) if hist else []

    def _remember(self, direction: str, src: str, dst: str) -> None:
        # 只给**接收**方向记上下文：发送方向是"我自己要说的话"，
        # 屏幕上别人的聊天历史对它没有消歧价值，只会白烧 token。
        if self.cfg.context_window <= 0 or not is_receive_direction(direction):
            return
        hist = self._history.get(direction)
        if hist is None:
            hist = deque(maxlen=self.cfg.context_window)
            self._history[direction] = hist
        hist.append((src, dst))

    async def _rate_limit(self) -> None:
        if self.cfg.min_request_interval_s <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            wait = self.cfg.min_request_interval_s - (now - self._last_request)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request = time.monotonic()

    def _postprocess(self, raw: str, stash: dict[str, str], direction: str,
                     source: str = "", source_lang: str = "en",
                     terms: list[tuple[str, str]] | None = None) -> str:
        text = _CONTROL_RE.sub("", raw or "").strip()
        text = _TERMS_LEAK_RE.sub("", text).strip()   # 去掉被抄进来的 TERMS/LOCKED 行
        text = _LOCKED_NOTE_RE.sub("", text).strip()
        text = _PREFIX_RE.sub("", text)
        text = text.strip(_QUOTE_CHARS).strip()
        text = re.sub(r"\s*\n+\s*", " ", text)
        text = re.sub(r"[ \t]{2,}", " ", text).strip()
        if terms and self.cfg.glossary:
            text = self.glossary.localize_names(text, direction, terms)
        if stash:
            text = self.glossary.restore(text, stash)
        if not text:
            return ""
        if _REFUSAL_RE.search(text):
            logger.warning("疑似模型拒绝翻译，丢弃: %r", text[:60])
            return ""
        # 任意语言 -> 中文（简/繁）：整句没有一个汉字，多半是复读原文或输出拼音
        # -> 当失败处理（会触发重试）。俄语方向尤其重要：西里尔字母被原样
        # 带回来时，玩家看到的是一串看不懂的俄文，比"翻译失败"更糟。
        if (target_of(direction) in ("zh", "zh-TW") and len(text) > 12
                and not re.search(r"[\u4e00-\u9fff]", text)):
            logger.warning("译文疑似未翻译（无汉字，源语言 %s），丢弃: %r",
                           source_lang, text[:60])
            return ""
        if self.cfg.glossary and callouts.chinese_to_english(direction, source_lang):
            text = callouts.restore_duration(source, text)
        return text
