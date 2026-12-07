"""本地翻译桥：给 BabelTower 的 Deadlock 游戏内 mod 当"大脑"。

## 为什么要写这个

BabelTower(https://github.com/c1375rick/BabelTower, GPL-3.0) 证明了这条路可行：
游戏内 Panorama 读聊天行 → 通过**隐藏 HTML 面板**访问本地 HTTP 桥 → 译文追加显示在
游戏里。它把"读"和"显示"解决了，但翻译用的是 **Bing 公共接口**（限流、会挂、把聊天
发到微软服务器）或需要 Azure/DeepL 的 Key，词典 2801 条。

我们不改它的 UI（那部分要在游戏里反复调试，且它已经稳定），只**把桥换成我们自己的**：

| 维度 | BabelTower 桥(Node.js) | 本桥(Python) |
|---|---|---|
| 引擎 | Bing 公共接口 / Azure / DeepL / OpenAI | **本地 Ollama Hy-MT2-7B**（默认），可切云端 |
| 隐私 | 聊天内容发往第三方 | **不出本机** |
| 成本 | 限流 / 按量计费 | 0 |
| 术语 | 2801 条内置词典 | **3926 条**（游戏本地化自动生成）+ 118 条整句直译 + 俚语 + 保留英文清单 |
| 术语约束 | 查表替换 | 查表 + 提示词注入 + 译后校验 |
| 运行时 | 需要 Node.js | Python（本机已有），复用既有 translator 代码 |

## 协议（与 BabelTower 兼容，逐字节对齐）

游戏侧不做 HTTP（Deadlock 移除了 `$.WebRequest`），而是让隐藏 HTML 面板加载
`GET /bridge?id=..&op=..&text=..&source=..&target=..`，页面内 JS 同源 fetch 本桥的
受限 API，再把结果写进 `document.title`（`LCT<id>` + JSON），Panorama 轮询读取。

端点：
    GET  /bridge                   隐藏面板页面（结果写回 document.title）
    GET  /api/v1/health            健康检查（mod 用它判断"桥是否在运行"）
    GET  /api/v1/gamenames         英雄/物品名表（mod 启动时同步，用于名称保护）
    POST /api/v1/translate         {text, sourceLanguage, targetLanguage} -> {ok, translation}
    POST /api/v1/test              固定文本试翻
    GET|POST /api/v1/config        读写配置（面板用；本桥只读展示）
    POST /api/v1/log               聊天日志（本桥接受但忽略）
    GET|POST 均支持：游戏侧 $.AsyncWebRequest 只能发 GET，故也接受 ?d=<JSON>

踩过的坑（沿用 BabelTower 的经验）：**必须同时绑 127.0.0.1 和 ::1**。
Windows 上 `localhost` 可能解析成 IPv6 回环，只绑 IPv4 会让游戏判定"桥未运行"。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import socket
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .. import __version__ as APP_VERSION
from .. import paths
from ..chat.glossary import Glossary
from ..config import Config
from ..settings import (MODEL_FIELDS, PROVIDERS, TARGET_LANG_CHOICES, AppSettings,
                        apply_to_config, effective_view, is_key_set, key_status_label,
                        load_settings, provider_label, provider_models, reset_settings,
                        save_settings, separator_text, settings_path)
from .settings_page import PAGE as SETTINGS_PAGE
from .image_ipc import (IPCError, ImageIPC, MAX_FRAME, MAX_PARTS,
                        Q16_PROBE_UNITS, Q16_START_UNITS, Q16_STEP,
                        png_bytes, q16_png_dims, validate_id)
from ..translate.cache import TranslationCache
from ..translate.client import ChatTranslator, describe_error
from ..translate.prompt import is_receive_direction, normalize_target, target_of

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8791
FALLBACK_PORTS = (8791, 8792, 8793)
MAX_BODY = 64 * 1024           # 与 BabelTower 一致的请求体上限
MAX_TEXT = 4000                # 单条文本上限
MAX_BATCH = 6                  # 单次批量并发翻译上限（防单包过大或瞬时触发上游限流）
BRIDGE_VERSION = "1.0.0"

# 回给游戏侧译文的**字符预算**。这不是审美问题，是通道的硬约束：
#   1) 早期 HTML 文档标题通道所有非 ASCII 都被转成 \uXXXX，约 479 字符就会截断，
#      因此保留保守预算（64/56 字）供旧通道兼容；
#   2) 现役图片压缩通道（compact=True，LZSS + 64 槽并发）可稳定承载 ~8KB 帧，
#      使用 IMAGE_TRANSLATION_BUDGET 放宽到中文 110 字 / 英文 120 字符，减少战术长句被截断。
TRANSLATION_BUDGET = {
    "en->zh": 64, "zh->en": 56, "zh->ja": 56, "zh->ko": 56, "zh->ru": 56, "zh->th": 56,
    "zh": 64, "zh-TW": 64, "en": 56, "ja": 56, "ko": 56, "ru": 56, "th": 56,
}
IMAGE_TRANSLATION_BUDGET = {
    "en->zh": 110, "zh->en": 120, "zh->ja": 110, "zh->ko": 110, "zh->ru": 120, "zh->th": 110,
    "zh": 110, "zh-TW": 110, "en": 120, "ja": 110, "ko": 110, "ru": 120, "th": 110,
}
# 截断标记刻意用**纯 ASCII**：整包会被转义成 \uXXXX，一个非 ASCII 字符要占 6 个字符，
# 用 "…" 反而会把预算吃掉 6 个位置（等于白白少显示 5 个汉字）。ASCII 标记 = 1 个字符。
TRUNCATION_SUFFIX = " ..."


def fit_translation(text: str, direction: str, relaxed: bool = False) -> tuple[str, bool]:
    """把译文压进通道预算；返回 (文本, 是否截断)。

    截断位置按**目标语言**选断点：
      · 中文/日文没有词边界，认中日标点（。！？；、）；
      · 英文/韩/俄/泰认空格和 ASCII 标点，保证不切断单词。
    实在找不到断点就硬截 —— 宁可少半句，也不要让玩家看到"翻译失败"。
    """
    tgt = target_of(direction)
    table = IMAGE_TRANSLATION_BUDGET if relaxed else TRANSLATION_BUDGET
    default_budget = 110 if relaxed else 56
    budget = table.get(direction, table.get(tgt, default_budget)) - len(TRUNCATION_SUFFIX)
    if len(text) <= budget + len(TRUNCATION_SUFFIX):
        return text, False
    head = text[:budget]
    marks = "。！？；、" if tgt in ("zh", "zh-TW", "ja") else " \t.!?;,\n"
    cut = max(head.rfind(ch) for ch in marks)
    if cut >= budget // 2:            # 找到一个像句尾/词尾的位置
        head = head[:cut + 1]
    return head.rstrip() + TRUNCATION_SUFFIX, True


def _detect_system_proxy() -> str:
    """只读探测当前系统代理（供诊断页展示，剥离可能存在的账号密码，绝不发起网络请求）。"""
    try:
        proxies = urllib.request.getproxies() or {}
    except Exception:  # noqa: BLE001
        return "未知"
    for scheme in ("https", "http", "all"):
        raw = str(proxies.get(scheme) or "").strip()
        if not raw:
            continue
        try:
            parsed = urlparse(raw if "://" in raw else f"http://{raw}")
            host = parsed.hostname or ""
            port = f":{parsed.port}" if parsed.port else ""
            if host:
                return f"{parsed.scheme}://{host}{port}"
        except Exception:  # noqa: BLE001
            pass
        return raw.split("@")[-1][:48]
    return "未检测到"


def _normalize_mod_version(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    if "/" in text:
        text = text.rsplit("/", 1)[-1].strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "", text)[:32]
    return cleaned

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
# 非拉丁字母的语言（亚服/欧服混排里俄/日/韩/希/泰/阿拉伯语以及带重音的拉丁语系都很常见）。
# ⚠ 假名（日文）和谚文（韩文）必须在汉字之前判断：日文常含汉字（如「中路助けて」），
# 先查 CJK 会把日文误判成中文从而静默跳过。
KANA_RE = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
GREEK_RE = re.compile(r"[\u0370-\u03ff]")
THAI_RE = re.compile(r"[\u0e00-\u0e7f]")
ARABIC_RE = re.compile(r"[\u0600-\u06ff]")
ACCENTED_LATIN_RE = re.compile(r"[\u00c0-\u024f\u1e00-\u1eff]")
_FOREIGN_LANGS = ("ru", "ja", "ko", "el", "th", "ar", "latin")
_PUNCT_SPACE_RE = re.compile(r"[\s.,!?;:'\"`~()\[\]{}。，！？；：、“”‘’（）【】·…—\-]+")


def _same_text(a: str, b: str) -> bool:
    """规范化后比对译文与原文是否一致（防止已是目标语言的内容被重复渲染）。"""
    na = _PUNCT_SPACE_RE.sub("", (a or "").strip().lower())
    nb = _PUNCT_SPACE_RE.sub("", (b or "").strip().lower())
    return bool(na) and na == nb

# 来源在游戏通道里的单字母编码（字段名和取值都要短，见 settings_view 的注释）
_PROVIDER_CODE = {"local": "l", "deepseek": "d", "openai": "o"}
_PROVIDER_BY_CODE = {v: k for k, v in _PROVIDER_CODE.items()}

# 双语分隔符的单字母编码（同样是为了省标题通道的长度）
_SEPARATOR_CODE = {"pipe": "p", "full": "f", "dot": "d", "arrow": "a", "space": "s"}
_SEPARATOR_BY_CODE = {v: k for k, v in _SEPARATOR_CODE.items()}

# 气泡视觉主题与字号的紧凑编码（如 "n4" = noir + 14px，仅占 2 字符）
_BUBBLE_THEME_CODE = {"noir": "n", "soul": "s", "parchment": "p"}
_BUBBLE_THEME_BY_CODE = {v: k for k, v in _BUBBLE_THEME_CODE.items()}


def encode_bubble_style(theme: str, font_size: int) -> str:
    """把 (气泡主题, 字号 13..16) 压成 2 字符短码，例如 'n4'。"""
    code = _BUBBLE_THEME_CODE.get(theme, "n")
    clamped = max(13, min(16, int(font_size or 14)))
    return f"{code}{clamped - 10}"


def decode_bubble_style(raw: Any) -> tuple[str | None, int | None]:
    """解开短码（如 'n4'）或完整主题名；认不出的部分返回 None。"""
    text = str(raw or "").strip().lower()
    if not text:
        return None, None
    if text in _BUBBLE_THEME_CODE:
        return text, None
    theme = _BUBBLE_THEME_BY_CODE.get(text[0])
    size: int | None = None
    if len(text) == 2 and text[1] in "3456":
        size = 10 + int(text[1])
    return theme, size


def decode_separator(raw: Any) -> str | None:
    """认单字母码、也认真名；认不出返回 None（= 不变）。"""
    text = str(raw or "").strip()
    if not text:
        return None
    if text in _SEPARATOR_BY_CODE:
        return _SEPARATOR_BY_CODE[text]
    if text in _SEPARATOR_CODE:
        return text
    return None


def decode_provider(raw: Any) -> str | None:
    """把面板传来的来源解开：认单字母码、也认真名。认不出就返回 None（= 不变）。"""
    text = str(raw or "").strip()
    if not text:
        return None
    if text in _PROVIDER_BY_CODE:
        return _PROVIDER_BY_CODE[text]
    if text in _PROVIDER_CODE:
        return text
    return None


# compact 响应的长度上限（字符）。游戏侧是把它写进 HTML 文档标题再读回来的，
# 实测 479 字符会被截断成半截 JSON —— 前端只解析出 {"ok":true}，面板上一片
# undefined，而且看起来像"设置全丢了"。所以这里主动兜底：宁可少几个统计字段，
# 也不能让包被路截断。字段按"丢了不心疼"的顺序往外扔。
#
# 注意 compact 用的是**短键**（recv/send/hover/disp/out/trig/keep/gloss/prv），
# 不是 AppSettings 里的字段名：一个字符就是一个字符，长键名加起来能吃掉 60 多个，
# 而那些位置本该留给用户自己起的模型名。mod 那边有对应的解码表。
COMPACT_SOFT_LIMIT = 440
COMPACT_DROP_ORDER = ("vram", "loaded", "latOut", "latIn", "hit", "req", "persisted")


def _fit_compact(payload: dict[str, Any]) -> dict[str, Any]:
    """把 compact 包压到上限以内。

    两段式：先按"丢了不心疼"的顺序扔可选统计，再压模型名的显示长度。核心字段
    （开关 / 来源 / 显示方式 / 触发键）一个都不丢 —— 少了它们面板会以为响应被截断
    而整块不渲染，那才是真正不能用的情况。
    """
    if len(json.dumps(payload, ensure_ascii=False)) < COMPACT_SOFT_LIMIT:
        return payload

    def size() -> int:
        return len(json.dumps(payload, ensure_ascii=False))

    trimmed = False
    for key in COMPACT_DROP_ORDER:
        if size() < COMPACT_SOFT_LIMIT:
            return payload
        if key in payload:
            payload.pop(key, None)
            trimmed = True

    # 统计字段全扔了还超长 -> 只可能是模型名本身太长（用户自己起的，70+ 字符很正常）
    model = str(payload.get("model") or "")
    for keep in (96, 64, 48, 32, 24):
        if size() < COMPACT_SOFT_LIMIT:
            break
        if len(model) <= keep:
            break
        payload["model"] = model[:keep - 1] + "…"
        trimmed = True

    if trimmed:
        # trimmed 自己也占字符：得算进预算里，否则会出现"裁完刚好又超一点"。
        payload["trimmed"] = True
        if size() >= COMPACT_SOFT_LIMIT:
            logger.warning("compact 响应仍然偏长（%d 字符，模型名 %d 字符）："
                           "面板可能只解析出半截 JSON", size(), len(model))
        else:
            logger.warning("compact 响应过长，已裁剪（模型名 %d 字符，最终 %d 字符）",
                           len(model), size())
    return payload


def _no_proxy_opener() -> urllib.request.OpenerDirector:
    """访问本机服务（Ollama）时显式绕过系统代理。

    这台机器上有 v2rayN 在 127.0.0.1:10808 上做系统代理，httpx/urllib 默认可能
    把本地请求也塞进代理，表现是"偶发 503 / 卡住"。项目里对翻译客户端已经这么做了，
    这里保持一致。
    """
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


class BridgeApp:
    """桥的业务逻辑（与 HTTP 层分开，便于单测）。"""

    def __init__(self, cfg: Config, glossary: Glossary | None = None):
        self.cfg = cfg
        self.glossary = glossary or Glossary()
        self.cache = TranslationCache(max_size=2048)
        # 用户设置（覆盖层）：模型/provider/开关/显示方式等
        self.settings = load_settings(cfg)
        self._latencies: dict[str, list[float]] = {"en->zh": [], "zh->en": []}
        self._models_cache: tuple[float, list[str]] = (0.0, [])
        # 桥走"低延迟档"：聊天行彼此独立，不需要多轮上下文（省 prefill），
        # 输出也短（一条消息没几个字），把 max_tokens 收紧。
        # 实测：中→英 中位 169ms，英→中 中位 1216ms（游戏在跑、GPU 被抢的情况下）。
        self.translator = ChatTranslator(
            apply_to_config(cfg, self.settings).translate, self.glossary)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self.stats = {"requests": 0, "cache_hits": 0, "errors": 0}
        self.app_version: str = APP_VERSION
        self.port: int = int(getattr(getattr(cfg, "bridge", None), "port", DEFAULT_PORT) or DEFAULT_PORT)
        self.configured_port: int = self.port
        self.port_auto_switched: bool = False
        self.last_error: str = ""
        self.last_error_at: float = 0.0
        self._settings_rev: int = 1
        self._mod_version: str = ""
        self._mod_last_seen: float = 0.0
        # 游戏侧（Panorama JS）没法直接看 console，于是把诊断信息 POST 到 /api/v1/log，
        # 这里留一份环形缓冲 + 落盘，联调时用 `python scripts/mod_log.py` 直接读。
        self.game_log: list[dict[str, Any]] = []
        self._log_path = paths.log_dir() / "mod.log"
        self.access_log_path = paths.log_dir() / "http.log"
        self._last_activity = 0.0        # 上次真正翻译的时间（keep-alive 用）
        self._keepalive_stop = threading.Event()
        self.warm_cache()

    def _settings_url(self) -> str:
        return f"http://localhost:{self.port}/settings"

    def record_mod_heartbeat(self, mod_version: Any) -> None:
        ver = _normalize_mod_version(mod_version)
        if ver:
            self._mod_version = ver
        self._mod_last_seen = time.time()

    def _record_error(self, detail: str) -> None:
        msg = str(detail or "").strip()
        if msg:
            self.last_error = msg[:160]
            self.last_error_at = time.time()

    def _clear_error(self) -> None:
        self.last_error = ""
        self.last_error_at = 0.0

    def warm_cache(self) -> int:
        """把词典整句直接灌进缓存：这些命中就是 0ms，不用等模型。

        · phrases.json（英→中，118 条聊天轮盘/快捷语）
        · phrases_zh.json（中→英，50 条中文常用语）
        """
        count = 0
        for en, zh in self.glossary.phrases.items():
            self.cache.put(en, "en->zh", zh)
            count += 1
        for zh, en in self.glossary.phrases_zh.items():
            self.cache.put(zh, "zh->en", en)
            count += 1
        logger.info("桥缓存预热 %d 条词典整句（命中即 0ms）", count)
        return count

    # ---------- 生命周期 ----------

    def start_loop(self) -> None:
        """在后台线程跑一个 asyncio 事件循环（translator 是 async 的）。"""
        if self._loop is not None:
            return
        ready = threading.Event()

        def _run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            ready.set()
            loop.run_forever()

        threading.Thread(target=_run, daemon=True, name="bridge-loop").start()
        ready.wait(5)

    def close(self) -> None:
        if self._loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self.translator.close(), self._loop).result(3)
        except Exception:  # noqa: BLE001
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._loop = None

    def warmup(self) -> bool:
        """预热翻译后端（把模型载入显存），避免游戏里第一条等太久。

        云端没配密钥时**直接跳过**：否则启动会干等一次完整的超时（几十秒），
        而玩家看到的只是"桥起不来"。
        """
        if not is_key_set(self.settings):
            logger.warning("跳过预热：%s 还没配 API Key"
                           "（浏览器打开 %s 填一次）",
                           provider_label(self.settings.provider),
                           self._settings_url())
            return False
        try:
            return bool(self._run_async(self.translator.prewarm()))
        except Exception as e:  # noqa: BLE001
            logger.warning("桥预热失败: %s", e)
            return False

    # ---------- 翻译 ----------

    def translate(self, text: str, source: str = "auto",
                  target: str = "zh-Hans", channel: str = "",
                  relaxed_budget: bool = False) -> dict[str, Any]:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty_text"}
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT]
        self.stats["requests"] += 1

        raw_tgt = (target or "").strip().lower()
        eff_channel = channel
        eff_target = target
        if raw_tgt in ("incoming", "receive"):
            eff_channel = "in"
            eff_target = self.settings.receive_target_lang
        elif raw_tgt in ("outgoing", "send") or (
            (source or "").lower().startswith("zh")
            and raw_tgt in ("", "auto")
        ):
            eff_channel = "out"
            eff_target = self.settings.send_target_lang

        # 通道开关优先判断（对称支持任意目标语言，避免 receive_target_lang=en 时误判成 send）
        if eff_channel == "in" and not self.settings.receive_enabled:
            return {"ok": True, "translation": text, "skipped": "receive_disabled",
                    **self._ui_hints()}
        if eff_channel == "out" and not self.settings.send_enabled:
            return {"ok": True, "translation": text, "skipped": "send_disabled",
                    **self._ui_hints()}

        src_lang = self._detect_language(text)
        direction = self._direction(text, source, eff_target, channel=eff_channel)
        if not eff_channel and direction:
            if is_receive_direction(direction) and not self.settings.receive_enabled:
                return {"ok": True, "translation": text, "skipped": "receive_disabled",
                        **self._ui_hints()}
            if not is_receive_direction(direction) and not self.settings.send_enabled:
                return {"ok": True, "translation": text, "skipped": "send_disabled",
                        **self._ui_hints()}
        if direction is None:                      # 已经是目标语言 -> 不用翻
            return {"ok": True, "translation": text,
                    "detectedLanguage": src_lang,
                    "skipped": "already_target_language", **self._ui_hints()}

        # 接收方向目标是英文且原文已是已知英文常用短语/保留词：0ms 跳过，不耗模型
        if (eff_channel == "in" and target_of(direction) == "en"
                and src_lang == "en"
                and text.strip().rstrip(".!").lower() in self.glossary.phrase_keys):
            return {"ok": True, "translation": text,
                    "detectedLanguage": "en",
                    "skipped": "already_target_language", **self._ui_hints()}

        # 没选模型时直接说清楚。否则请求会带着空模型名出去，拿回一句
        # "model is required" —— 玩家看不懂，也猜不到要回面板点一下模型。
        if not (self.settings.model or "").strip():
            msg = f"还没选翻译模型：浏览器打开 {self._settings_url()} 选择翻译模型"
            self._record_error(msg)
            return {"ok": False, "error": msg, **self._ui_hints()}

        started = time.perf_counter()
        cached = self.cache.get(text, direction)
        if cached:
            self.stats["cache_hits"] += 1
            self._clear_error()
            if _same_text(cached, text):
                return {"ok": True, "translation": text,
                        "detectedLanguage": self._detected(direction, src_lang),
                        "viaCache": True, "skipped": "already_target_language",
                        **self._ui_hints()}
            cached_out, cached_trunc = fit_translation(cached, direction,
                                                       relaxed=relaxed_budget)
            res_hit: dict[str, Any] = {
                "ok": True, "translation": cached_out,
                "detectedLanguage": self._detected(direction, src_lang),
                "viaCache": True, **self._ui_hints(),
            }
            if cached_trunc:
                res_hit["truncated"] = True
            return res_hit

        try:
            out = self._run_async(self.translator.translate_full(text, direction,
                                                                 src_lang))
        except Exception as e:  # noqa: BLE001
            self.stats["errors"] += 1
            detail = describe_error(e)
            self._record_error(detail)
            logger.warning("桥翻译失败: %s", detail)
            return {"ok": False, "error": f"translate_failed: {detail}",
                    **self._ui_hints()}

        if not out:
            self.stats["errors"] += 1
            # 具体原因（key 错 / 欠费 / 限流 / 超时 / 只输出了思考）由 client 归类好，
            # 原样带到游戏面板 —— 这是本工具唯一需要用户自己配的东西，不能只说"失败"。
            detail = (getattr(self.translator, "last_error", "")
                      or "模型返回空译文")
            self._record_error(detail)
            return {"ok": False, "error": detail, **self._ui_hints()}
        self.cache.put(text, direction, out)
        self._clear_error()
        self._record_latency(direction, (time.perf_counter() - started) * 1000)
        self._last_activity = time.time()      # keep-alive 用它判断"刚翻译过"
        if _same_text(out, text):
            return {"ok": True, "translation": text,
                    "detectedLanguage": self._detected(direction, src_lang),
                    "skipped": "already_target_language", **self._ui_hints()}
        raw_len = len(out)
        out, truncated = fit_translation(out, direction, relaxed=relaxed_budget)
        if truncated:
            logger.info("译文超出通道预算，已截断（%s，%d -> %d 字）",
                        direction, raw_len, len(out))
        result = {"ok": True, "translation": out,
                  "detectedLanguage": self._detected(direction, src_lang), **self._ui_hints()}
        if truncated:
            # 前端据此提示"译文过长，已截断"——以前这种情况直接是通道截断 +
            # "翻译失败/未知原因"，玩家完全不知道发生了什么
            result["truncated"] = True
        return result

    def _prepare_translate_item(
        self, text: str, source: str, target: str, channel: str, relaxed_budget: bool
    ) -> tuple[dict[str, Any] | None, tuple[str, str, str] | None]:
        """预处理单条翻译：能本地 0ms 决定的直接给结果，否则返回 (None, (text, direction, src_lang))。"""
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty_text"}, None
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT]
        self.stats["requests"] += 1

        raw_tgt = (target or "").strip().lower()
        eff_channel = channel
        eff_target = target
        if raw_tgt in ("incoming", "receive"):
            eff_channel = "in"
            eff_target = self.settings.receive_target_lang
        elif raw_tgt in ("outgoing", "send") or (
            (source or "").lower().startswith("zh")
            and raw_tgt in ("", "auto")
        ):
            eff_channel = "out"
            eff_target = self.settings.send_target_lang

        if eff_channel == "in" and not self.settings.receive_enabled:
            return {"ok": True, "translation": text, "skipped": "receive_disabled",
                    **self._ui_hints()}, None
        if eff_channel == "out" and not self.settings.send_enabled:
            return {"ok": True, "translation": text, "skipped": "send_disabled",
                    **self._ui_hints()}, None

        src_lang = self._detect_language(text)
        direction = self._direction(text, source, eff_target, channel=eff_channel)
        if not eff_channel and direction:
            if is_receive_direction(direction) and not self.settings.receive_enabled:
                return {"ok": True, "translation": text, "skipped": "receive_disabled",
                        **self._ui_hints()}, None
            if not is_receive_direction(direction) and not self.settings.send_enabled:
                return {"ok": True, "translation": text, "skipped": "send_disabled",
                        **self._ui_hints()}, None
        if direction is None:
            return {"ok": True, "translation": text,
                    "detectedLanguage": src_lang,
                    "skipped": "already_target_language", **self._ui_hints()}, None

        if (eff_channel == "in" and target_of(direction) == "en"
                and src_lang == "en"
                and text.strip().rstrip(".!").lower() in self.glossary.phrase_keys):
            return {"ok": True, "translation": text,
                    "detectedLanguage": "en",
                    "skipped": "already_target_language", **self._ui_hints()}, None

        if not (self.settings.model or "").strip():
            msg = f"还没选翻译模型：浏览器打开 {self._settings_url()} 选择翻译模型"
            self._record_error(msg)
            return {"ok": False, "error": msg, **self._ui_hints()}, None

        cached = self.cache.get(text, direction)
        if cached:
            self.stats["cache_hits"] += 1
            self._clear_error()
            if _same_text(cached, text):
                return {"ok": True, "translation": text,
                        "detectedLanguage": self._detected(direction, src_lang),
                        "viaCache": True, "skipped": "already_target_language",
                        **self._ui_hints()}, None
            cached_out, cached_trunc = fit_translation(cached, direction,
                                                       relaxed=relaxed_budget)
            res_hit: dict[str, Any] = {
                "ok": True, "translation": cached_out,
                "detectedLanguage": self._detected(direction, src_lang),
                "viaCache": True, **self._ui_hints(),
            }
            if cached_trunc:
                res_hit["truncated"] = True
            return res_hit, None

        return None, (text, direction, src_lang)

    def translate_batch(
        self, items: list[dict[str, Any]], compact: bool = False
    ) -> dict[str, Any]:
        """批量并发翻译：团战刷屏时把多条消息在同一次事件循环内并发请求上游模型。"""
        if not items:
            return {"ok": False, "error": "empty_batch"}
        clipped = items[:MAX_BATCH]
        results: list[dict[str, Any] | None] = [None] * len(clipped)
        pending: list[tuple[int, str, str, str]] = []
        relaxed = bool(compact)

        for idx, item in enumerate(clipped):
            if not isinstance(item, dict):
                results[idx] = {"ok": False, "error": "bad_item"}
                continue
            immediate, need = self._prepare_translate_item(
                str(item.get("text") or ""),
                str(item.get("sourceLanguage") or "auto"),
                str(item.get("targetLanguage") or "zh-Hans"),
                str(item.get("channel") or ""),
                relaxed_budget=relaxed,
            )
            if immediate is not None:
                results[idx] = immediate
            elif need is not None:
                pending.append((idx, need[0], need[1], need[2]))

        if pending:
            started = time.perf_counter()
            use_safe = isinstance(self.translator, ChatTranslator)

            async def _run_batch() -> list[tuple[str, str]]:
                async def _one(t: str, d: str, s: str) -> tuple[str, str]:
                    try:
                        if use_safe:
                            return await self.translator.translate_one(t, d, s)
                        val = await self.translator.translate_full(t, d, s)
                        if val:
                            return val, ""
                        return "", (getattr(self.translator, "last_error", "") or "模型返回空译文")
                    except Exception as exc:  # noqa: BLE001
                        return "", f"translate_failed: {describe_error(exc)}"

                return list(await asyncio.gather(*(_one(t, d, s) for _, t, d, s in pending)))

            outcomes = self._run_async(_run_batch())
            elapsed_ms = (time.perf_counter() - started) * 1000
            for (idx, text, direction, src_lang), (out, err) in zip(pending, outcomes):
                if not out:
                    self.stats["errors"] += 1
                    detail = err or "模型返回空译文"
                    self._record_error(detail)
                    results[idx] = {"ok": False, "error": detail, **self._ui_hints()}
                    continue
                self.cache.put(text, direction, out)
                self._clear_error()
                self._record_latency(direction, elapsed_ms)
                self._last_activity = time.time()
                if _same_text(out, text):
                    results[idx] = {
                        "ok": True, "translation": text,
                        "detectedLanguage": self._detected(direction, src_lang),
                        "skipped": "already_target_language", **self._ui_hints(),
                    }
                    continue
                fitted, truncated = fit_translation(out, direction, relaxed=relaxed)
                entry: dict[str, Any] = {
                    "ok": True, "translation": fitted,
                    "detectedLanguage": self._detected(direction, src_lang),
                    **self._ui_hints(),
                }
                if truncated:
                    entry["truncated"] = True
                results[idx] = entry

        final_items = [
            _compact_translate_result(r) if compact else r
            for r in (r or {"ok": False, "error": "internal_error"} for r in results)
        ]
        out_payload: dict[str, Any] = {"ok": True, "results": final_items}
        if not is_key_set(self.settings):
            out_payload["keySet"] = False
        return out_payload

    def _record_latency(self, direction: str, ms: float) -> None:
        key = "en->zh" if is_receive_direction(direction) else "zh->en"
        bucket = self._latencies.setdefault(key, [])
        bucket.append(ms)
        if len(bucket) > 200:
            del bucket[:-200]

    def _ui_hints(self) -> dict[str, Any]:
        """随每次响应带回去的渲染提示：mod 不用重新打包就能跟随设置变化。"""
        return {
            "displayMode": self.settings.display_mode,
            "showOriginal": self.settings.show_original_on_hover,
            "outgoingMode": self.settings.outgoing_mode,
            "rtl": self.settings.receive_target_lang,
            "stl": self.settings.send_target_lang,
            "receiveEnabled": self.settings.receive_enabled,
            "sendEnabled": self.settings.send_enabled,
            "trigger": self.settings.trigger,
            # 双语模式下中英之间拼什么（mod 拼输入框那串字时用它）
            "separator": separator_text(self.settings.separator),
            # 气泡主题与字号（单短码如 "n4"，节省通道字节并免重打包实时生效）
            "bt": encode_bubble_style(self.settings.bubble_theme,
                                      self.settings.bubble_font_size),
            # 翻译来源 + 密钥是否配好：mod 的面板据此显示"云端（缺 Key）"并点出来
            "provider": self.settings.provider,
            "keySet": is_key_set(self.settings),
        }

    # ---------- 设置 ----------

    def settings_view(self, compact: bool = False,
                      with_backend: bool = True) -> dict[str, Any]:
        """compact=True 时只回游戏内面板必需的小字段。

        为什么需要 compact：游戏内那条通道是把响应写进 HTML 文档标题再读回来的，
        标题有长度限制，字段一多就会被截断 -> JSON 解析失败（表现是"读取失败：bad_json"）。
        所以核心字段和模型列表分开取，模型列表等玩家真的要选模型时再单独要一次。
        """
        view = effective_view(self.settings, dict(self.stats), self._latencies)
        if compact:
            lat = (view.get("resource") or {}).get("latencyMs") or {}
            stats = (view.get("resource") or {}).get("stats") or {}
            be = self.backend_status() if with_backend else {}
            # 这个包会经 HTML 文档标题传给游戏，**长度就是硬约束**：
            # 之前塞进完整 backend 对象把长度推到 479 字符，结果被截断 ->
            # 前端只解析出 {"ok":true} -> 面板上一片 undefined。
            # 所以这里只放短键 + 数字，最后再过一道 _fit_compact 兜底
            # （模型名是用户自己起的，长度由不得我们）。
            payload = {
                "ok": True,
                "recv": view["receive_enabled"],
                "send": view["send_enabled"],
                "disp": view["display_mode"],
                "out": view["outgoing_mode"],
                "hover": view["show_original_on_hover"],
                "trig": view["trigger"],
                "keep": view["keep_alive"],
                "gloss": view["glossary"],
                # 上下文轮数（0/1/2）：短句消歧用，游戏内面板可改。
                # 短键 ctx —— 这个包要经 HTML 标题通道传回，长度是硬约束。
                "ctx": view["context_rounds"],
                "model": view["model"],
                # 来源用单字母码 "l"/"d"/"o"：见 COMPACT_SOFT_LIMIT 上面的注释
                "prv": _PROVIDER_CODE.get(self.settings.provider, "o"),
                # 双语模式中英之间拼什么（"p" 竖线 / "f" 全角 / "d" 轻点 / "a" 箭头 / "s" 空格）
                "sep": _SEPARATOR_CODE.get(self.settings.separator, "p"),
                # 气泡视觉预设 + 字号短码（如 "n4" = 墨曜暖金 14px）
                "bt": encode_bubble_style(self.settings.bubble_theme,
                                          self.settings.bubble_font_size),
                # 云端没配密钥时面板要明说（这一个字符组的代价换"少走一趟弯路"）
                "keySet": is_key_set(self.settings),
                "persisted": settings_path().exists(),
                "req": stats.get("requests", 0),
                "hit": stats.get("cache_hits", 0),
                "latIn": lat.get("en->zh", 0),
                "latOut": lat.get("zh->en", 0),
                "vram": be.get("vramPercent", -1),
            }
            if be.get("modelLoaded") is not None:
                payload["loaded"] = be.get("modelLoaded")
            return _fit_compact(payload)
        view["models"] = self.local_models().get("models", [])
        view["backend"] = self.backend_status()
        view["diagnostics"] = self.diagnostics_view(backend=view["backend"])
        view["resource"]["glossary"] = {
            "terms": len(self.glossary.terms),
            "phrases": len(self.glossary.phrases),
            "phrasesZh": len(self.glossary.phrases_zh),
            "slang": len(self.glossary.slang),
            "keep": len(self.glossary.keep),
        }
        view["ok"] = True
        return view

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        """保存并热应用。只有影响模型调用的字段变化时才重建 translator。"""
        is_reset = bool(payload.get("reset"))
        if is_reset:
            reset_settings()
            new = load_settings(self.cfg)
        else:
            raw = self.settings.model_dump()
            # 显式清空密钥（网页端「清空」按钮用）；普通保存时留空 = 保留当前生效值。
            clear_key = bool(payload.get("clear_api_key"))
            if not clear_key and not str(payload.get("api_key") or "").strip():
                payload = {k: v for k, v in payload.items() if k != "api_key"}
            # mod 面板把来源发成单字母码。**必须先把 payload 里那个键取出来**：
            # raw 里本来就有 provider 字段（当前生效值），如果只是"payload 有的键拷进 raw"，
            # prv 会因为不是 AppSettings 字段而被丢掉，接着去读 raw["provider"] 又会读到
            # 那个旧值 —— 结果就是"接口回 ok、来源没变"的静默失败（实测踩到过）。
            want_provider = decode_provider(payload.get("prv")
                                            or payload.get("pv")
                                            or payload.get("provider"))
            explicit_base = str(payload.get("base_url") or "").strip()
            explicit_model = str(payload.get("model") or "").strip()
            for key, value in payload.items():
                if key in raw:
                    raw[key] = value
            if clear_key:
                raw["api_key"] = ""
            # 短键解码（兼容游戏面板发的单字母/双字符短码）
            if "sep" in payload and "separator" not in payload:
                dec_sep = decode_separator(payload.get("sep"))
                if dec_sep:
                    raw["separator"] = dec_sep
            if "bt" in payload:
                bt_theme, bt_size = decode_bubble_style(payload.get("bt"))
                if bt_theme and "bubble_theme" not in payload:
                    raw["bubble_theme"] = bt_theme
                if bt_size and "bubble_font_size" not in payload:
                    raw["bubble_font_size"] = bt_size
            if want_provider:
                raw["provider"] = want_provider
                if explicit_base:
                    raw["base_url"] = explicit_base
                elif want_provider != self.settings.provider or not raw.get("base_url"):
                    raw["base_url"] = ((PROVIDERS.get(want_provider) or {}).get("base_url")
                                       or raw.get("base_url", ""))
                # 换了来源之后，原来那个模型名多半在新来源里不存在（本地那串
                # hf.co/tencent/... 发给云端只会换回一个看不懂的报错），换成该来源第一个。
                # 自定义 OpenAI 兼容端点（openai）允许任意自定义模型名，不能拿 Ollama 列表盖掉。
                preset = provider_models(want_provider)
                if want_provider == "openai":
                    if explicit_model:
                        raw["model"] = explicit_model
                elif raw.get("model") not in preset:
                    if preset:
                        raw["model"] = preset[0]
                    elif want_provider == "local":
                        # 本地 Ollama 没有固定清单：问一下它装了哪些模型，取第一个。
                        # 留空的话，下一次翻译会直接 400 "model is required"。
                        raw["model"] = (self._ollama_models(
                            raw.get("base_url")
                            or (PROVIDERS.get("local") or {}).get("base_url") or "")
                            or [""])[0]
            try:
                new = AppSettings(**raw)
            except Exception as e:  # noqa: BLE001  pydantic ValidationError
                return {"ok": False, "error": f"invalid_settings: {e}"}
            save_settings(new)

        model_changed = any(
            getattr(new, f) != getattr(self.settings, f)
            for f in MODEL_FIELDS if hasattr(new, f))
        self.settings = new
        self._settings_rev += 1
        if model_changed:
            self._rebuild_translator()
        elif is_reset:
            self._clear_error()

        # 落盘并**当场回读校验**：设置这种"用户以为存住了"的东西，
        # 不允许出现"接口说成功、磁盘上没有"的静默失败。
        # 注意"恢复默认"是删文件，不适用这条校验（自检就抓到过这个误报）。
        path = settings_path()
        if not is_reset:
            try:
                back = load_settings(self.cfg)
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "error": f"verify_failed: {e}"}
            if not path.exists():
                return {"ok": False, "error": "settings_file_missing_after_save"}
            if back.model_dump() != new.model_dump():
                return {"ok": False, "error": "settings_not_persisted"}

        self.record_game_log({"op": "settings-saved" if not is_reset else "settings-reset",
                              "msg": "设置已写入" if not is_reset else "已恢复默认",
                              "path": str(path), "model": new.model,
                              "modelReloaded": model_changed})
        # 回执必须是**小包**：游戏侧通道是把响应写进 HTML 文档标题再读回来的，
        # 太长会被截断（实测 897 字符的回执会截断成非法 JSON，前端报 event_bad_json）。
        return {"ok": True, "modelReloaded": model_changed,
                "saved": not is_reset,
                # 回执不带 backend（显存信息）：加了就会超过 500 字符上限被通道截断，
                # 自检的门禁就是这么抓到的。读取设置时才带。
                "settings": self.settings_view(compact=True, with_backend=False)}

    def _rebuild_translator(self) -> None:
        """换模型/换端点后重建 translator，并清空缓存（否则旧译文继续命中）。"""
        old = self.translator
        try:
            self.translator = ChatTranslator(
                apply_to_config(self.cfg, self.settings).translate, self.glossary)
        except Exception as e:  # noqa: BLE001
            logger.warning("重建 translator 失败: %s", e)
            self.translator = old
            return
        self.cache = TranslationCache(max_size=2048)
        self._clear_error()
        # 模型清单缓存也要作废：它按来源缓存，换了来源还留着旧来源的列表，
        # 面板上就会列出"选了必然报错"的模型名。
        self._models_cache = (0.0, [])
        self.warm_cache()
        try:
            if self._loop is not None:
                asyncio.run_coroutine_threadsafe(old.close(), self._loop)
        except Exception:  # noqa: BLE001
            pass

    def settings_test(self, text: str = "he is low, dive him",
                      source: str = "auto", target: str = "") -> dict[str, Any]:
        """设置页的"试翻一句"：默认双向各来一次，也支持网页沙盒任意语种试翻。"""
        out: dict[str, Any] = {"ok": True, "provider": self.settings.provider,
                               "model": self.settings.model}
        if not is_key_set(self.settings):
            out["keySet"] = False
            out["hint"] = (f"{provider_label(self.settings.provider)} 需要 API Key："
                           f"在 {self._settings_url()} 里填一次，永久生效")
            # 没配密钥就别去发请求：那一下必然 401，还要白等一个网络往返，
            # 而"ok:true + 一段提示"更容易被当成"能用"。
            return {"ok": False, "error": "API Key 未配置", "keySet": False,
                    "hint": out["hint"], "provider": self.settings.provider,
                    "model": self.settings.model}
        detected = self._detect_language(text)
        default_recv = self.settings.receive_target_lang or "zh"
        default_send = self.settings.send_target_lang or "en"
        raw_t = (target or "").strip()
        if not raw_t or raw_t.lower() == "auto":
            # 沙盒自动模式：输入是接收目标语种时改走发送目标，否则走接收目标
            if detected == default_recv or (default_recv == "zh-TW" and detected == "zh"):
                tgt_code = default_send
                channel = "out"
            else:
                tgt_code = default_recv
                channel = "in"
        elif raw_t.lower() in ("incoming", "receive"):
            tgt_code = default_recv
            channel = "in"
        elif raw_t.lower() in ("outgoing", "send"):
            tgt_code = default_send
            channel = "out"
        else:
            tgt_code = normalize_target(raw_t)
            if tgt_code not in TARGET_LANG_CHOICES:
                tgt_code = default_recv
            channel = "out"
        direction = self._direction(text, source or "auto", tgt_code, channel=channel) or f"{detected}->{tgt_code}"
        t0 = time.perf_counter()
        fwd = self.translate(text, source or "auto", tgt_code, channel=channel)
        out["ms"] = round((time.perf_counter() - t0) * 1000)
        if not fwd.get("ok"):
            return {"ok": False, "error": fwd.get("error", "unknown"),
                    "provider": self.settings.provider,
                    "model": self.settings.model,
                    "keySet": is_key_set(self.settings)}
        out["translation"] = fwd.get("translation")
        out["detectedLanguage"] = fwd.get("detectedLanguage") or detected
        out["targetLanguage"] = tgt_code
        out["direction"] = direction
        if fwd.get("skipped"):
            out["skipped"] = fwd["skipped"]
        out["terms"] = [f"{s}={d}" for s, d in self.glossary.terms_for(text, direction, limit=6)]
        t1 = time.perf_counter()
        back_src = "he is low, dive him" if tgt_code != default_recv else "他残血，上"
        back_tgt = default_recv if tgt_code != default_recv else default_send
        back = self.translate(back_src, "auto", back_tgt, channel="in" if back_tgt == default_recv else "out")
        out["backMs"] = round((time.perf_counter() - t1) * 1000)
        out["back"] = back.get("translation") if back.get("ok") else back.get("error")
        return out

    def list_models(self, provider: str | None = None) -> dict[str, Any]:
        """给 mod 的模型下拉用的模型列表，**按来源分流**。

        以前这里写死查 Ollama 的 /api/tags：一旦来源切到云端，面板上列出的还是本机
        Ollama 的模型名，选了必然报错。云端没有"列出可用模型"的可靠接口，所以用
        settings.PROVIDERS 里的固定清单 —— 顺便省掉游戏内那次几百毫秒的串行往返
        （游戏通道是单槽串行，每次请求都要等前一个落地）。

        返回里的 provider 是**解析后**的来源，面板据此确定该显示什么。
        """
        want = provider or self.settings.provider
        if want == "local":
            if provider and provider != self.settings.provider:
                # 面板停在"本地"、但还没保存时点开列表：按面板上的来源去问 Ollama，
                # 别用当前生效的 base_url（那是云端的，问了也是空）。
                base = ((PROVIDERS.get("local") or {}).get("base_url") or "").rstrip("/")
            else:
                base = (self.settings.base_url or "").rstrip("/")
            return {"ok": True, "provider": "local",
                    "models": self._ollama_models(base)}
        models = provider_models(want)
        return {"ok": True, "provider": want, "models": models,
                "cloud": True, "labels": [provider_label(want)]}

    def _ollama_models(self, base: str) -> list[str]:
        """列出本机 Ollama 已安装的模型。失败返回空表，不抛错。"""
        now = time.time()
        cached_at, cached = self._models_cache
        if cached and now - cached_at < 30:
            return cached
        root = base[:-3] if base.endswith("/v1") else base
        models: list[str] = []
        if root:
            try:
                with _no_proxy_opener().open(root + "/api/tags", timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                models = sorted(m.get("name", "") for m in data.get("models", [])
                                if m.get("name"))
            except Exception as e:  # noqa: BLE001
                logger.debug("读取 Ollama 模型列表失败: %s", e)
        self._models_cache = (now, models)
        return models

    def local_models(self) -> dict[str, Any]:
        """兼容旧调用（测试与 /api/v1/models 的默认路径）。"""
        return self.list_models()

    # ---------- 后端 / 显存状态 ----------

    def backend_status(self) -> dict[str, Any]:
        """问 Ollama：模型现在在不在显存里、跑在 GPU 还是 CPU。

        用途：出现"连续超时"时，最可能的原因是显存被游戏挤爆、模型被丢到 CPU。
        把这个报出来，游戏内面板就能直接显示，不用靠猜。
        """
        if self.settings.provider != "local":
            return {}                 # 云端没有 Ollama /api/ps，不能绕过代理去探测它
        base = (self.settings.base_url or "").rstrip("/")
        root = base[:-3] if base.endswith("/v1") else base
        if not root:
            return {}
        try:
            with _no_proxy_opener().open(root + "/api/ps", timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            return {"reachable": False, "error": str(e)[:80]}
        mine = None
        for m in data.get("models", []):
            if m.get("name") == self.settings.model:
                mine = m
        total = (mine or {}).get("size") or 0
        vram = (mine or {}).get("size_vram") or 0
        # Ollama 有的版本不给 processor 字段，用 size/size_vram 自己算更靠得住：
        # 全部在显存 -> 100%；只放了一部分 -> 剩下的在 CPU 上跑，会明显变慢。
        pct = round(vram / total * 100) if total else 0
        return {
            "reachable": True,
            "modelLoaded": mine is not None,
            "processor": (mine or {}).get("processor", "") or (
                f"{pct}% GPU" if pct else ""),
            "vramPercent": pct,
            "sizeVramMb": round(vram / 2**20),
            "sizeTotalMb": round(total / 2**20),
        }

    # ---------- keep-alive：别让模型从显存里掉出去 ----------

    def start_keepalive(self, interval_s: float = 180.0) -> None:
        """定时发一个 1 token 的请求，把模型钉在显存里。

        Ollama 空闲到 keep_alive 时限就把模型卸载，下一条翻译要重新载入 6.8 GB；
        游戏占着 GPU 时这一下就可能超过客户端超时 —— 玩家体感就是"时好时坏"。
        """
        if getattr(self, "_keepalive_thread", None):
            return

        def loop() -> None:
            while not self._keepalive_stop.wait(interval_s):
                try:
                    # 只有本地 Ollama 需要保活；云端（DeepSeek 等）没有"显存里的模型"
                    # 这回事，发过去纯属白烧 token。按 provider 判断，比按 URL 猜可靠。
                    if self.settings.provider != "local":
                        continue
                    base = self.settings.base_url or ""
                    if "11434" not in base and "localhost" not in base:
                        continue
                    if time.time() - self._last_activity < interval_s * 0.8:
                        continue                      # 刚翻译过，不用管
                    root = base.rstrip("/")
                    root = root[:-3] if root.endswith("/v1") else root
                    body = json.dumps({
                        "model": self.settings.model, "prompt": "ok",
                        "stream": False, "keep_alive": self.settings.keep_alive,
                        "options": {"num_predict": 1},
                    }).encode("utf-8")
                    req = urllib.request.Request(
                        root + "/api/generate", data=body,
                        headers={"Content-Type": "application/json"})
                    _no_proxy_opener().open(req, timeout=30).read()
                    logger.info("keep-alive：模型仍钉在显存里")
                except Exception as e:  # noqa: BLE001
                    logger.debug("keep-alive 失败（不影响翻译）: %s", e)

        self._keepalive_thread = threading.Thread(
            target=loop, daemon=True, name="bridge-keepalive")
        self._keepalive_thread.start()

    def close_keepalive(self) -> None:
        self._keepalive_stop.set()

    def test(self) -> dict[str, Any]:
        """mod 设置面板里的「测试」按钮。"""
        r = self.translate("hello", "en", "zh-Hans")
        if not r.get("ok"):
            return {"ok": False, "error": r.get("error", "unknown")}
        return {"ok": True, "translation": r["translation"],
                "message": "连接成功（本地模型）"}

    # ---------- 游戏侧日志 ----------

    def record_game_log(self, payload: dict[str, Any]) -> dict[str, Any]:
        """收下 Panorama JS 发来的诊断行（同时落盘，方便事后翻）。"""
        entry = {"t": time.time(), **payload}
        with self._lock:
            self.game_log.append(entry)
            if len(self.game_log) > 500:
                del self.game_log[:-500]
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            with self._log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True}

    def read_game_log(self, since: float = 0.0, limit: int = 200) -> dict[str, Any]:
        with self._lock:
            rows = [e for e in self.game_log if e.get("t", 0) > since]
        return {"ok": True, "count": len(rows), "entries": rows[-limit:]}

    def clear_game_log(self) -> dict[str, Any]:
        with self._lock:
            self.game_log.clear()
        return {"ok": True}

    # ---------- 元信息 ----------

    def diagnostics_view(self, backend: dict[str, Any] | None = None) -> dict[str, Any]:
        """面向设置页与一键复制诊断的安全汇总（明确展示 API Key 配置状态与异常汇总，绝不包含明文密钥）。"""
        now = time.time()
        seen_ago = round(now - self._mod_last_seen, 1) if self._mod_last_seen else None
        mod_connected = bool(seen_ago is not None and seen_ago <= 110.0)
        mod_ver = self._mod_version
        version_match = (not mod_ver) or (mod_ver == self.app_version)
        key_ok = is_key_set(self.settings)
        key_status = key_status_label(self.settings, self.cfg)
        is_local = self.settings.provider == "local"
        be = backend if backend is not None else (self.backend_status() if is_local else {})
        if is_local:
            if be.get("reachable") is False:
                backend_text = "Ollama 未启动或无法连接"
            elif be.get("modelLoaded"):
                backend_text = str(be.get("processor") or f"{be.get('vramPercent', 0)}% GPU")
            else:
                backend_text = "尚未载入显存"
        else:
            backend_text = "云端（不占本机显存）"

        issues: list[str] = []
        if not key_ok:
            issues.append("API Key 未配置")
        if not (self.settings.model or "").strip():
            issues.append("未选择翻译模型")
        if is_local:
            if be.get("reachable") is False:
                issues.append("本地 Ollama 未启动或无法连接")
            elif be.get("modelLoaded") is False:
                issues.append("本地模型尚未载入显存（首次翻译可能较慢）")
        if not self.settings.receive_enabled and not self.settings.send_enabled:
            issues.append("接收与发送翻译开关均已关闭")
        elif not self.settings.receive_enabled:
            issues.append("接收翻译开关已关闭")
        elif not self.settings.send_enabled:
            issues.append("发送翻译开关已关闭")
        if mod_ver and not version_match:
            issues.append(f"版本不一致（桥 v{self.app_version} ≠ 游戏端 Mod v{mod_ver}）")
        if not mod_connected:
            issues.append("游戏端 Mod 尚未连接（请确认在 DMM 启用 VPK 并通过 Launch Modded 启动游戏）")
        if self.last_error:
            issues.append(f"最近报错：{self.last_error}")

        lat = effective_view(self.settings, dict(self.stats), self._latencies)["resource"]["latencyMs"]
        return {
            "issues": issues,
            "bridgeVersion": self.app_version,
            "modVersion": mod_ver,
            "modConnected": mod_connected,
            "modLastSeenAgo": seen_ago,
            "versionMatch": version_match,
            "port": self.port,
            "configuredPort": self.configured_port,
            "portAutoSwitched": self.port_auto_switched,
            "provider": self.settings.provider,
            "providerLabel": provider_label(self.settings.provider),
            "model": self.settings.model,
            "baseUrl": self.settings.base_url,
            "keySet": key_ok,
            "keyStatus": key_status,
            "backendStatus": backend_text,
            "directDeepseek": bool(self.settings.direct_deepseek),
            "systemProxy": _detect_system_proxy(),
            "lastError": self.last_error or "",
            "stats": dict(self.stats),
            "latencyMs": lat,
            "settingsFile": str(settings_path()),
            "configFile": str(paths.default_config_path()),
            "logFile": str(paths.log_dir() / "launcher.log"),
        }

    def health(self, compact: bool = False, mod_version: str = "",
               client_rev: int = 0) -> dict[str, Any]:
        if mod_version:
            self.record_mod_heartbeat(mod_version)
        # compact=True 专供游戏内图片通道周期心跳：
        #   · 当游戏端上报的 client_rev 与当前 _settings_rev 一致时，只回 ~42B 极简 ping，
        #     把空闲期每轮心跳的 PNG 数量从 ~250 张砍到 ~54 张（降幅 80%），减少主线程纹理上传；
        #   · 首次心跳（rev=0）或网页改过配置（rev 递增）时回完整 compact 渲染提示完成热同步。
        if compact:
            if client_rev > 0 and client_rev == self._settings_rev:
                return {
                    "ok": True,
                    "r": self._settings_rev,
                    "keySet": is_key_set(self.settings),
                    "bv": self.app_version,
                }
            return {
                "ok": True,
                "r": self._settings_rev,
                "bv": self.app_version,
                "provider": self.settings.provider,
                "keySet": is_key_set(self.settings),
                "displayMode": self.settings.display_mode,
                "showOriginal": self.settings.show_original_on_hover,
                "outgoingMode": self.settings.outgoing_mode,
                "rtl": self.settings.receive_target_lang,
                "stl": self.settings.send_target_lang,
                "receiveEnabled": self.settings.receive_enabled,
                "sendEnabled": self.settings.send_enabled,
                "trigger": self.settings.trigger,
                "separator": separator_text(self.settings.separator),
                "bt": encode_bubble_style(self.settings.bubble_theme,
                                          self.settings.bubble_font_size),
            }
        # provider 必须报**当前生效的**来源：以前写死 local:<config 里的模型>，
        # 切到云端后这一行就是假的，排查时会把人带偏。
        active = f"{self.settings.provider}:{self.settings.model}"
        return {
            "ok": True,
            "name": "deadlock-tongyi bridge",
            "version": BRIDGE_VERSION,
            "provider": active,
            "providers": [active, "openai-compatible"],
            "chatLog": {"enabled": False, "dir": "logs/chat"},
            "stats": dict(self.stats),
            "model": self.settings.model,
            "providerLabel": provider_label(self.settings.provider),
            "keySet": is_key_set(self.settings),
            # 附带轻量渲染提示：浏览器工作台保存后，游戏内每 15s 心跳自动热同步
            # （气泡主题/字号、分隔符、触发键、收发开关与目标语言无需重启游戏或重打 VPK）。
            "displayMode": self.settings.display_mode,
            "showOriginal": self.settings.show_original_on_hover,
            "outgoingMode": self.settings.outgoing_mode,
            "rtl": self.settings.receive_target_lang,
            "stl": self.settings.send_target_lang,
            "receiveEnabled": self.settings.receive_enabled,
            "sendEnabled": self.settings.send_enabled,
            "trigger": self.settings.trigger,
            "separator": separator_text(self.settings.separator),
            "bt": encode_bubble_style(self.settings.bubble_theme,
                                      self.settings.bubble_font_size),
            # 健康检查必须立即返回；显存信息在读取设置时单独探测。
            "backend": {},
            "glossary": {"terms": len(self.glossary.terms),
                         "phrases": len(self.glossary.phrases),
                         "slang": len(self.glossary.slang)},
        }

    def game_names(self) -> dict[str, Any]:
        """英雄/物品名表，供 mod 做"名称保护"（名字不翻译）。"""
        data = _load_game_names()
        if not data:
            data = {en: item["zh"] for en, item in self.glossary.terms.items()
                    if item.get("cat") in ("hero", "item")}
        return {"ok": True, "count": len(data), "names": data}

    def glossary_view(self, category: str = "all", query: str = "",
                      page: int = 1, page_size: int = 50) -> dict[str, Any]:
        """术语词库浏览视图：按分类筛选、关键词搜索（英/中/别名）与分页返回。"""
        cat_order = {"hero": 0, "item": 1, "slang": 2, "phrase": 3,
                     "ability": 4, "status": 5, "keep": 6, "ui": 7}
        rows: list[dict[str, Any]] = []
        for en, item in self.glossary.terms.items():
            cat = item.get("cat") or "ui"
            rows.append({
                "en": en,
                "zh": item.get("zh") or "",
                "cat": cat,
                "aliases": list(item.get("aliases") or []),
            })
        seen_slang: set[str] = set()
        for en, zh in self.glossary.slang.items():
            seen_slang.add(f"{en.lower()}|{zh}")
            rows.append({"en": en, "zh": zh, "cat": "slang", "aliases": []})
        for zh, en in self.glossary.zh_terms.items():
            sig = f"{en.lower()}|{zh}"
            if sig not in seen_slang:
                rows.append({"en": en, "zh": zh, "cat": "slang", "aliases": ["中→外常用"]})
        for en, zh in self.glossary.phrases.items():
            rows.append({"en": en, "zh": zh, "cat": "phrase", "aliases": []})
        for zh, en in self.glossary.phrases_zh.items():
            rows.append({"en": en, "zh": zh, "cat": "phrase", "aliases": ["中文直译"]})
        for w in self.glossary.keep:
            rows.append({"en": w, "zh": "保留英文原样", "cat": "keep", "aliases": []})

        counts: dict[str, int] = {"all": len(rows)}
        for r in rows:
            counts[r["cat"]] = counts.get(r["cat"], 0) + 1

        want_cat = (category or "all").strip().lower()
        q = (query or "").strip().lower()
        filtered: list[dict[str, Any]] = []
        for r in rows:
            if want_cat != "all" and r["cat"] != want_cat:
                continue
            if q:
                hay = (r["en"] + " " + r["zh"] + " " + " ".join(r["aliases"])).lower()
                if q not in hay:
                    continue
            filtered.append(r)

        filtered.sort(key=lambda r: (cat_order.get(r["cat"], 99), r["en"].lower()))
        size = max(10, min(int(page_size or 50), 100))
        total = len(filtered)
        pages = max(1, (total + size - 1) // size)
        cur = max(1, min(int(page or 1), pages))
        start = (cur - 1) * size
        return {
            "ok": True,
            "meta": dict(self.glossary.meta or {}),
            "counts": counts,
            "category": want_cat,
            "query": query,
            "total": total,
            "page": cur,
            "pageSize": size,
            "pages": pages,
            "items": filtered[start:start + size],
        }

    def config_view(self) -> dict[str, Any]:
        """给 mod 设置面板看的配置（只读展示；不含任何密钥）。"""
        return {
            "ok": True,
            "config": {
                "provider": self.settings.provider,
                "providerLabel": provider_label(self.settings.provider),
                "defaults": {"targetLanguage": "zh-Hans", "displayMode": "bilingual"},
                "sourceLanguage": "auto",          # 桥按文本自动判断（游戏侧也会传）
                "localModel": self.cfg.translate.model,
                "model": self.settings.model,
                "baseUrl": self.settings.base_url,
                "dictionary": {"enabled": True,
                               "phraseCount": len(self.glossary.phrases)},
                "bridge": {"engine": "python", "version": BRIDGE_VERSION},
            },
        }

    # ---------- 内部 ----------

    def _run_async(self, coro):
        if self._loop is None:
            self.start_loop()
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(120)

    @staticmethod
    def _detected(direction: str, src_lang: str = "") -> str:
        """回包里的 detectedLanguage。

        以前这里是"按方向猜"（en->zh 一律报 en），俄语/日语/韩语消息会被报成英文 ——
        面板上的"检测语言"是假的，排查时会把人带偏。现在优先用真检测结果。
        """
        if src_lang in ("zh", "en", *_FOREIGN_LANGS):
            return src_lang
        return "en" if direction == "en->zh" else "zh"

    @staticmethod
    def _detect_language(text: str) -> str:
        """按字面判断源语言，给提示词和方向用。

        返回 "ja" / "ko" / "zh" / "ru" / "el" / "th" / "ar" / "latin" / "en"。
        判断顺序很重要：
          1. 假名（日文）与谚文（韩文）必须在纯汉字之前 —— 含汉字的日文（如「中路助けて」）
             若先查汉字会被误判成中文从而静默跳过；
          2. 纯汉字（含中英混排「上 mid」）判成中文；
          3. 其次是西里尔 / 希腊 / 泰文 / 阿拉伯 / 带重音拉丁语系，剩下纯 ASCII 当英文。
        """
        if KANA_RE.search(text):
            return "ja"
        if HANGUL_RE.search(text):
            return "ko"
        if CJK_RE.search(text):
            return "zh"
        if CYRILLIC_RE.search(text):
            return "ru"
        if GREEK_RE.search(text):
            return "el"
        if THAI_RE.search(text):
            return "th"
        if ARABIC_RE.search(text):
            return "ar"
        if ACCENTED_LATIN_RE.search(text):
            return "latin"
        return "en"

    @staticmethod
    def _direction(text: str, source: str, target: str,
                   channel: str = "") -> str | None:
        """(文本, 源语言, 目标语言, 通道) -> 内部方向；None 表示明确已是目标语言无需翻译。

        方向命名约定：
          · 接收（channel="in"）：目标为 zh 时保持 "en->zh"（复用历史/缓存/词典），其他目标为 "in->{tgt}"
          · 发送（channel="out"）：中文源且目标非 zh 时为 "zh->{tgt}"，其余为 "out->{tgt}"
          · 兼容直接调用（channel=""）：目标为 zh 返回 "en->zh"，中文源返回 "zh->{tgt}"，其余跨语种返回 "out->{tgt}"
        """
        tgt = normalize_target(target or "zh-Hans")
        src_raw = (source or "auto").strip().lower()
        explicit_src = "" if src_raw in ("", "auto") else normalize_target(src_raw) if src_raw in (
            "zh-tw", "zh-hant", "tw", "hant", "zh-hk"
        ) else src_raw[:2]
        detected = explicit_src or BridgeApp._detect_language(text)

        # 1. 明确已是目标语种时直接跳过（注意：zh-TW 允许从简体中文 zh 转换，不跳过）
        if tgt == "zh" and detected == "zh":
            return None
        if tgt == "zh-TW" and explicit_src == "zh-TW":
            return None
        if tgt in ("ja", "ko", "ru", "th") and detected == tgt:
            return None
        if tgt == "en":
            if explicit_src == "en":
                return None
            # 纯 ASCII 在无显式通道（离线单测/直调）下按英文直通；
            # 游戏内接收/发送/沙盒走模型 + _same_text 去重，从而兼容法/德/西/拼音等纯 ASCII 非英语输入。
            if not channel and detected == "en":
                return None

        # 2. 按通道构造方向键
        if channel == "in":
            return "en->zh" if tgt == "zh" else f"in->{tgt}"
        if channel == "out":
            if detected == "zh" and tgt != "zh":
                return f"zh->{tgt}"
            return f"out->{tgt}"
        # 兼容未传 channel 的直接调用
        if tgt == "zh":
            return "en->zh"
        if detected == "zh":
            return f"zh->{tgt}"
        return f"out->{tgt}"


def _load_game_names() -> dict[str, str]:
    path = paths.data_dir() / "gamenames.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


# ---------------------------------------------------------------------------
# 隐藏 HTML 面板页面：同源 fetch 本桥 API，结果写进 document.title
# （Panorama 侧轮询 panel.title，按 "LCT<id>" 前缀匹配响应）
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 极简探针页：只有一个标题，不做任何 fetch
# 用途：游戏里的隐藏 HTML 面板先加载这个页面。
#   · 能读回标题  -> 面板导航 + panel.title 读回都是通的，问题在 /bridge 页面的 fetch
#   · 读不回标题  -> 面板导航本身就不工作（URL 被拦 / 面板不是真的 HTML 面板）
# ---------------------------------------------------------------------------

def ping_page(params: dict[str, list[str]]) -> str:
    raw = (params.get("m") or ["DLPING"])[0]
    marker = re.sub(r"[^A-Za-z0-9_\-]", "", raw)[:32] or "DLPING"
    return ("<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
            f"<title>{marker}</title></head><body>{marker}"
            f"<script>document.title='{marker}';</script></body></html>")


ALLOWED_OPS = {"translate", "translate_batch", "test", "health", "config", "gamenames",
               "log", "settings", "settings/test", "models", "diagnostics"}


def bridge_page(params: dict[str, list[str]]) -> str:
    def one(key: str, default: str = "") -> str:
        values = params.get(key) or []
        return values[0] if values else default

    req_id = json.dumps(one("id", "x"))
    # 注意：op 里可能有斜杠（settings/test），白名单要跟着放行，
    # 否则会被降级成 translate —— 表现就是设置页"读取失败：bad_json"。
    raw_op = re.sub(r"[^a-z/]", "", one("op", "translate")).strip("/")
    op = raw_op if raw_op in ALLOWED_OPS else "translate"   # 白名单，别把参数直接拼进 JS
    script = f"""
(function () {{
  var id = {req_id};
  var q = new URLSearchParams(location.search);
  var op = '{op}';
  var done = false;
  // 标题通道必须**纯 ASCII**：Panorama 的 panel.title 对非 ASCII 的处理没有保证，
  // 中文一旦在路上被转成 '?'，游戏里就会看到一堆问号。JSON.stringify 不会转义非 ASCII，
  // 所以这里自己把所有 >0x7f 的字符转成 \\uXXXX（JSON.parse 会还原）。
  function asciiJson(value) {{
    return JSON.stringify(value).replace(/[\\u007f-\\uffff]/g, function (c) {{
      return '\\\\u' + ('000' + c.charCodeAt(0).toString(16)).slice(-4);
    }});
  }}
  function out(payload) {{
    var s = 'LCT' + id + asciiJson(payload);
    // 长度硬门禁：标题太长会被引擎截断，前端只能解析出半截 JSON，
    // 表现成"面板上莫名其妙一片 undefined"。宁可明确报错，也不要静默残包。
    if (s.length > 900) {{
      s = 'LCT' + id + asciiJson({{ok: false, error: 'payload_too_long',
                                   len: s.length}});
    }}
    try {{ document.title = s; }} catch (e) {{}}
  }}
  try {{ document.title = 'lct-alive'; }} catch (e) {{}}
  var timeoutMs = Math.max(Number(q.get('timeoutMs')) || 8000, 8000);
  setTimeout(function () {{ if (!done) {{ done = true; out({{ok:false, error:'bridge_timeout'}}); }} }}, timeoutMs);
  var req = {{
    operation: op,
    text: q.get('text') || '',
    sourceLanguage: q.get('source') || 'auto',
    targetLanguage: q.get('target') || 'zh-Hans',
    timeoutMs: Number(q.get('timeoutMs')) || undefined
  }};
  var d = q.get('d');
  if (d) {{ try {{ req = JSON.parse(d); }} catch (e) {{}} }}
  var opts = {{ method: 'POST', headers: {{ 'Content-Type': 'application/json' }},
               body: JSON.stringify(req) }};
  if (op === 'health' || op === 'gamenames') {{ opts = {{ method: 'GET' }}; }}
  fetch('/api/v1/' + op, opts)
    .then(function (r) {{ return r.json(); }})
    .then(function (j) {{ if (done) return; done = true; out(j); }})
    .catch(function (e) {{ if (done) return; done = true; out({{ok:false, error:String(e)}}); }});
}})();
"""
    return ("<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
            "<title>lct-bridge</title></head><body>"
            f"<script>{script}</script></body></html>")


# ---------------------------------------------------------------------------
# HTTP 层
# ---------------------------------------------------------------------------

class _Handler(BaseHTTPRequestHandler):
    app: BridgeApp                      # 由 BridgeServer 注入
    image_ipc: ImageIPC
    server_version = "dlchat-bridge/" + BRIDGE_VERSION

    # 访问日志：游戏里的隐藏 HTML 面板到底有没有来访问过桥？
    # 这个问题靠游戏内 UI 看不出来（面板加载失败时游戏侧一无所知），
    # 但桥这边只要收到过请求就有铁证。UA 还能告诉我们用的是哪个 webview。
    def _access_log(self, note: str = "") -> None:
        try:
            path = self.path[:220]
            ua = (self.headers.get("User-Agent") or "")[:80]
            host = (self.headers.get("Host") or "")[:40]
            line = (f"{time.strftime('%H:%M:%S')} {self.command} {path} "
                    f"host={host} ua={ua} {note}\n")
            log_path = self.app.access_log_path
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except Exception:  # noqa: BLE001
            pass

    # 静音默认的 stderr 访问日志
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        # parse_request may reject an HTTP version before assigning self.path.
        # Its default error logger still includes the original query string.
        words = getattr(self, "requestline", "").split()
        target = getattr(self, "path", "") or (words[1] if len(words) > 1 else "")
        if "/ipc/" in target.split("?", 1)[0]:
            return
        logger.debug("bridge: " + fmt, *args)

    # ---- 工具 ----

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:  # noqa: BLE001
            pass

    def _json(self, obj: Any, status: int = 200) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return None
        if length > MAX_BODY:
            return None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _body_from_query(query: dict[str, list[str]], body: Any, path: str) -> Any:
        """GET 兼容：游戏侧 $.AsyncWebRequest 只能发 GET，请求体走 ?d=<JSON>。"""
        if body:
            return body
        if query.get("d"):
            try:
                return json.loads(query["d"][0])
            except Exception:  # noqa: BLE001
                return None
        if path.endswith("/translate"):
            return {
                "text": (query.get("text") or [""])[0],
                "sourceLanguage": (query.get("source") or ["auto"])[0],
                "targetLanguage": (query.get("target") or ["zh-Hans"])[0],
            }
        if "/settings" in path:
            # 设置页/面板靠 ?d= 传参；没有 d 就当"读取"
            return None
        return None

    # ---- 路由 ----

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path.startswith("/ipc/"):
            self._image_request(parsed.path, parsed.query)
            return
        query = parse_qs(parsed.query)
        self._access_log()
        if parsed.path == "/bridge":
            html = bridge_page(query).encode("utf-8")
            self._send(200, html, "text/html; charset=utf-8")
            return
        if parsed.path == "/ping":
            self._send(200, ping_page(query).encode("utf-8"),
                       "text/html; charset=utf-8")
            return
        if parsed.path in ("/settings", "/settings/"):
            self._send(200, SETTINGS_PAGE.encode("utf-8"),
                       "text/html; charset=utf-8")
            return
        self._dispatch(parsed.path, query, None)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path.startswith("/ipc/"):
            self._json({"ok": False, "error": "ipc_get_required"}, 405)
            return
        query = parse_qs(parsed.query)
        self._access_log()
        self._dispatch(parsed.path, query, self._read_body())

    def _image_request(self, path: str, raw_query: str) -> None:
        # These URLs may contain chat text or settings. Do not send them through
        # either access logger, including on malformed requests.
        try:
            if len(raw_query) > MAX_BODY - 1024:
                raise IPCError(400, "ipc_query_too_large")
            query = parse_qs(raw_query, keep_blank_values=True, max_num_fields=8,
                             errors="strict")

            def one(key: str) -> str:
                values = query.get(key) or []
                if len(values) != 1 or not values[0]:
                    raise IPCError(400, "ipc_bad_query")
                return values[0]

            fmt = one("fmt") if "fmt" in query else ""
            if fmt not in ("", "q16"):
                raise IPCError(400, "ipc_bad_query")

            if path == "/ipc/probe.png":
                if fmt == "q16":
                    self._send(
                        200,
                        png_bytes(Q16_PROBE_UNITS[0] * Q16_STEP, Q16_PROBE_UNITS[1] * Q16_STEP),
                        "image/png",
                    )
                else:
                    self._send(200, png_bytes(17, 29), "image/png")
                return
            if path not in ("/ipc/start.png", "/ipc/read.png"):
                raise IPCError(404, "ipc_not_found")
            request_id = one("id")
            validate_id(request_id)
            if path == "/ipc/start.png":
                op = one("op")
                if op not in ALLOWED_OPS:
                    raise IPCError(400, "ipc_bad_op")

                def reject_constant(value: str) -> None:
                    raise ValueError("Non-finite JSON number")

                try:
                    payload = json.loads(one("d"), parse_constant=reject_constant)
                except (ValueError, RecursionError):
                    raise IPCError(400, "ipc_bad_json") from None
                if not isinstance(payload, dict):
                    raise IPCError(400, "ipc_bad_json")
                self.image_ipc.start(request_id, op, payload)
                if fmt == "q16":
                    self._send(
                        200,
                        png_bytes(Q16_START_UNITS[0] * Q16_STEP, Q16_START_UNITS[1] * Q16_STEP),
                        "image/png",
                    )
                else:
                    self._send(200, png_bytes(1, 1), "image/png")
                return
            part_text = one("part")
            if not part_text.isascii() or not part_text.isdecimal() or len(part_text) > 5:
                raise IPCError(400, "ipc_bad_part")
            part = int(part_text)
            max_index = MAX_FRAME if fmt == "q16" else MAX_PARTS
            if part >= max_index:
                raise IPCError(400, "ipc_bad_part")
            # The cache-busting nonce does not select or execute a job.
            if "nonce" in query:
                validate_id(one("nonce"))
            if fmt == "q16":
                byte_val = self.image_ipc.read_byte(request_id, part)
                w, h = q16_png_dims(byte_val)
                self._send(200, png_bytes(w, h), "image/png")
            else:
                first, second = self.image_ipc.read_pair(request_id, part)
                self._send(200, png_bytes(first + 1, second + 1), "image/png")
        except IPCError as error:
            self._json({"ok": False, "error": error.error}, error.status)
        except (ValueError, UnicodeError):
            self._json({"ok": False, "error": "ipc_bad_query"}, 400)

    def _dispatch(self, path: str, query: dict[str, list[str]], body: Any) -> None:
        result, status = _api_result(self.app, path, query, body)
        self._json(result, status)


def _compact_translate_result(result: dict[str, Any]) -> dict[str, Any]:
    """图片通道专用的极简翻译回包：剥离周期心跳已同步的 12 个 _ui_hints 字段。

    一条 6 字中文译文带 _ui_hints 要 314 字节（q16 下需 10 轮图片），剥离后降到 ~84 字节
    （1~2 轮），直接把图片通道搬运耗时砍掉 70%+。常规 HTTP /api/v1/translate 仍走全字段。
    """
    if not result.get("ok"):
        out: dict[str, Any] = {"ok": False, "error": result.get("error", "translate_failed")}
        if result.get("keySet") is False:
            out["keySet"] = False
        return out
    out = {"ok": True, "translation": result.get("translation", "")}
    if result.get("skipped"):
        out["skipped"] = result["skipped"]
    if result.get("truncated"):
        out["truncated"] = True
    return out


def _api_result(app: BridgeApp, path: str, query: dict[str, list[str]], body: Any) -> tuple[Any, int]:
    """Execute the same API operation for JSON HTTP and asynchronous image jobs."""
    try:
        if path == "/api/v1/health":
            payload = _Handler._body_from_query(query, body, path) or {}
            want_compact = (
                (isinstance(payload, dict) and payload.get("view") == "compact")
                or (query.get("view") or [""])[0] == "compact"
            )
            mod_ver = ""
            if isinstance(payload, dict):
                mod_ver = str(payload.get("mod") or payload.get("modVersion") or "")
            if not mod_ver:
                mod_ver = (query.get("mod") or [""])[0]
            if mod_ver and hasattr(app, "record_mod_heartbeat"):
                app.record_mod_heartbeat(mod_ver)
            client_rev = 0
            if isinstance(payload, dict) and payload.get("rev"):
                try:
                    client_rev = int(payload.get("rev") or 0)
                except (TypeError, ValueError):
                    client_rev = 0
            if want_compact:
                if client_rev > 0 and isinstance(app, BridgeApp):
                    return app.health(compact=True, client_rev=client_rev), 200
                return app.health(compact=True), 200
            return app.health(), 200
        if path == "/api/v1/diagnostics":
            return {"ok": True, **app.diagnostics_view()}, 200
        if path == "/api/v1/gamenames":
            return app.game_names(), 200
        if path == "/api/v1/glossary":
            cat = (query.get("cat") or ["all"])[0]
            q_str = (query.get("q") or [""])[0]
            try:
                page = int((query.get("page") or ["1"])[0])
            except ValueError:
                page = 1
            try:
                page_size = int((query.get("page_size") or ["50"])[0])
            except ValueError:
                page_size = 50
            return app.glossary_view(category=cat, query=q_str,
                                     page=page, page_size=page_size), 200
        if path == "/api/v1/config":
            return app.config_view(), 200
        if path in ("/api/v1/translate", "/api/v1/test"):
            payload = _Handler._body_from_query(query, body, path)
            if path.endswith("/test"):
                return app.test(), 200
            if not payload or not str(payload.get("text", "")).strip():
                return {"ok": False, "error": "bad_json"}, 400
            want_compact = bool(payload.get("compact"))
            if want_compact and isinstance(app, BridgeApp):
                result = app.translate(
                    str(payload.get("text", "")),
                    str(payload.get("sourceLanguage") or "auto"),
                    str(payload.get("targetLanguage") or "zh-Hans"),
                    relaxed_budget=True,
                )
            else:
                result = app.translate(
                    str(payload.get("text", "")),
                    str(payload.get("sourceLanguage") or "auto"),
                    str(payload.get("targetLanguage") or "zh-Hans"),
                )
            if want_compact:
                result = _compact_translate_result(result)
            return result, 200 if result.get("ok") else 502
        if path == "/api/v1/translate_batch":
            payload = _Handler._body_from_query(query, body, path)
            if not isinstance(payload, dict):
                return {"ok": False, "error": "bad_json"}, 400
            raw_items = payload.get("items")
            if isinstance(raw_items, list):
                batch_items = raw_items
            elif isinstance(payload.get("texts"), list):
                shared_src = str(payload.get("sourceLanguage") or "auto")
                shared_tgt = str(payload.get("targetLanguage") or "incoming")
                batch_items = [
                    {"text": str(t), "sourceLanguage": shared_src, "targetLanguage": shared_tgt}
                    for t in payload["texts"]
                ]
            else:
                return {"ok": False, "error": "bad_json"}, 400
            if not batch_items:
                return {"ok": False, "error": "empty_batch"}, 400
            res_batch = app.translate_batch(batch_items, compact=bool(payload.get("compact")))
            return res_batch, 200 if res_batch.get("ok") else 502
        if path == "/api/v1/settings":
            payload = _Handler._body_from_query(query, body, path) or {}
            if not payload or payload.get("view"):
                return app.settings_view(compact=payload.get("view") == "compact"), 200
            return app.update_settings(payload), 200
        if path == "/api/v1/settings/test":
            payload = _Handler._body_from_query(query, body, path) or {}
            text = str(payload.get("text") or "he is low, dive him")
            if "source" in payload or "target" in payload:
                return app.settings_test(
                    text,
                    source=str(payload.get("source") or "auto"),
                    target=str(payload.get("target") or ""),
                ), 200
            return app.settings_test(text), 200
        if path == "/api/v1/models":
            payload = _Handler._body_from_query(query, body, path) or {}
            raw = payload.get("provider") or payload.get("prv") or payload.get("pv")
            return app.list_models(decode_provider(raw)), 200
        if path == "/api/v1/log":
            payload = _Handler._body_from_query(query, body, path)
            if payload and (payload.get("msg") or payload.get("op")):
                if payload.get("op") == "read":
                    return app.read_game_log(float(payload.get("since") or 0),
                                             int(payload.get("limit") or 200)), 200
                if payload.get("op") == "clear":
                    return app.clear_game_log(), 200
                return app.record_game_log(payload), 200
            return app.read_game_log(
                float((query.get("since") or [0])[0] or 0),
                int((query.get("limit") or [200])[0] or 200)), 200
        return {"ok": False, "error": "not_found"}, 404
    except Exception as error:  # Exception messages can contain request secrets.
        logger.error("桥内部错误（%s）", type(error).__name__)
        return {"ok": False, "error": "internal_error"}, 500


class _V4Server(ThreadingHTTPServer):
    """放大 TCP 监听队列，防止 v0.4.1 三布局并发图片请求撞上默认 listen(5) 触发重传/断连。

    Windows 上必须关闭 SO_REUSEADDR（allow_reuse_address=False），否则端口已被其他进程占用时
    仍可能静默绑定成功或报权限异常，导致端口冲突自动顺延逻辑无法触发。
    """

    request_queue_size = 128
    daemon_threads = True
    allow_reuse_address = os.name != "nt"


class _V6Server(_V4Server):
    address_family = socket.AF_INET6

    def server_bind(self) -> None:
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        except OSError:
            pass
        super().server_bind()


def _is_addr_in_use(err: OSError) -> bool:
    winerr = getattr(err, "winerror", None)
    if winerr in (10048, 10013):
        return True
    return err.errno in (98, 48, 10048)


class BridgeServer:
    """同时绑 127.0.0.1 和 ::1 的本地桥（游戏用 localhost，可能解析到 IPv6）。"""

    def __init__(self, app: BridgeApp, port: int = DEFAULT_PORT):
        self.app = app
        self.port = port
        self.image_ipc = ImageIPC(lambda op, payload: _api_result(
            self.app, "/api/v1/" + op, {}, payload)[0])
        self._servers: list[ThreadingHTTPServer] = []
        self._threads: list[threading.Thread] = []

    def start(self) -> int:
        handler = type("_BoundHandler", (_Handler,), {"app": self.app,
                                                    "image_ipc": self.image_ipc})
        # IPv4 127.0.0.1 必须绑定成功：若端口已被其他程序占用，立刻抛错以便自动切到备选端口。
        try:
            v4_srv = _V4Server(("127.0.0.1", self.port), handler)
        except OSError as e:
            raise RuntimeError(f"端口 {self.port} 无法绑定（可能被其他程序占用）: {e}") from e
        if self.port == 0:
            self.port = int(v4_srv.server_address[1])

        bound: list[tuple[str, ThreadingHTTPServer]] = [("127.0.0.1", v4_srv)]
        try:
            v6_srv = _V6Server(("::1", self.port), handler)
            bound.append(("::1", v6_srv))
        except OSError as e:
            if _is_addr_in_use(e):
                v4_srv.server_close()
                raise RuntimeError(f"IPv6 端口 {self.port} 已被占用: {e}") from e
            logger.warning("绑定 ::1:%d 失败（忽略，仅启用 IPv4）: %s", self.port, e)

        for host, srv in bound:
            t = threading.Thread(target=srv.serve_forever, daemon=True,
                                 name=f"bridge-{host}")
            t.start()
            self._servers.append(srv)
            self._threads.append(t)
            logger.info("翻译桥监听 http://%s:%d", host, self.port)
        self.app.port = self.port
        return self.port

    @property
    def running(self) -> bool:
        return bool(self._servers)

    def stop(self) -> None:
        for srv in self._servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:  # noqa: BLE001
                pass
        self._servers.clear()
        self._threads.clear()
