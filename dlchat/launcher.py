"""通译（Tongyi）启动器：给 Steam 启动选项用的"包装器"。

它解决的是"打了 mod 还得手动开桥"这件事，做法是把游戏本身的启动命令包一层：

    Steam → Deadlock → 属性 → 启动选项：
        "C:\\...\\tongyi-launch.exe" %command%

于是点"开始游戏"时：

    1. 先把翻译桥**在本进程内**起起来（不是另开一个进程，所以只有一个进程、
       没有窗口，`tongyi-launch.exe` 一退桥就跟着没了，不会留孤儿）
    2. 再原样启动游戏本体（Steam 给的 %command% 参数直接透传）
    3. 等游戏退出后，把桥关掉、自己退出

为什么是"内嵌"而不是"拉一个桥的子进程"：
  · 少一个进程、少一份 Python 运行时（打包体积和内存都省）
  · 生命周期天然绑定：游戏退了 = 启动器退了 = 桥没了，不存在"桥还在但你没在玩"
  · `%command%` 里的路径带空格也不会出岔子（我们不做字符串拼接，直接透传参数列表）

不用管理员权限、不写注册表、不常驻 —— 只在游戏运行期间存在。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Callable

from . import paths, single_instance
from .bridge.server import FALLBACK_PORTS

logger = logging.getLogger("dlchat.launcher")

LAUNCHER_MUTEX = "Global\\deadlock-tongyi-launcher"
GAME_EXE = "deadlock.exe"
# 桥被别人（手动 run_bridge 或前一次启动器）占着时要等多久
BRIDGE_WAIT_S = 25.0
FIRST_SETUP_MARKER = ".first_setup_opened"


def setup_logging(level: int = logging.INFO) -> Path:
    """把日志写到文件。

    ⚠ 打包成**无窗口** exe 之后没有 stdout，日志是唯一的排查手段 ——
    `run_bridge.py` 里的 `basicConfig` 那种"打到控制台"的做法在这里等于没日志。
    """
    log_file = paths.log_dir() / "launcher.log"
    root = logging.getLogger()
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        handler = RotatingFileHandler(log_file, maxBytes=512_000,
                                      backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%m-%d %H:%M:%S"))
        root.addHandler(handler)
    root.setLevel(level)
    # 这些太吵，只在排查时开
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    return log_file


def bridge_port(cfg: Any) -> int:
    try:
        return int(cfg.bridge.port)
    except Exception:  # noqa: BLE001
        return 8791


def _no_proxy_opener() -> urllib.request.OpenerDirector:
    """探测本机回环端口时显式绕过系统代理，防止 Clash/v2rayN 误劫持 127.0.0.1。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def is_tongyi_bridge(port: int, timeout: float = 1.5) -> bool:
    """判断端口上是不是一个活着的**通译**翻译桥（避免把占用同端口的无关服务当成通译）。"""
    url = f"http://127.0.0.1:{port}/api/v1/health"
    try:
        with _no_proxy_opener().open(url, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if not isinstance(data, dict) or data.get("ok") is not True:
                return False
            name = str(data.get("name") or "").lower()
            return ("tongyi" in name) or ("bridgeVersion" in data) or ("provider" in data)
    except (urllib.error.URLError, OSError, ValueError):
        return False


def health_ok(port: int, timeout: float = 1.5) -> bool:
    """端口上有没有一个活着的桥（用它的 /api/v1/health）。"""
    url = f"http://127.0.0.1:{port}/api/v1/health"
    try:
        with _no_proxy_opener().open(url, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def candidate_ports(
    preferred: int,
    allow_fallback: bool = True,
    fallback_ports: tuple[int, ...] | None = None,
) -> list[int]:
    """生成尝试绑定的端口列表：默认 8791 -> 8792 -> 8793；非默认自定义端口保持原值。"""
    pool = tuple(fallback_ports) if fallback_ports is not None else FALLBACK_PORTS
    if not allow_fallback or preferred not in pool:
        return [preferred]
    return [preferred, *(p for p in pool if p != preferred)]


def show_error_dialog(title: str, message: str) -> None:
    """无窗口打包版遇到致命启动异常时弹系统提示框（测试/命令行模式下跳过，绝不阻塞）。"""
    if os.name != "nt" or not paths.is_frozen() or os.environ.get("DLCHAT_NO_DIALOG"):
        return
    try:
        ctypes.windll.user32.MessageBoxW(0, str(message), str(title), 0x10)
    except Exception:  # noqa: BLE001
        pass


def maybe_open_first_setup(
    app: Any,
    port: int,
    marker_dir: Path | None = None,
    opener: Callable[[str], Any] | None = None,
) -> bool:
    """首次启动且云端尚未配置 API Key 时，自动帮玩家打开一次浏览器设置页（只弹一次）。"""
    if app is None or os.environ.get("DLCHAT_NO_BROWSER"):
        return False
    from .settings import is_key_set

    if is_key_set(app.settings):
        return False
    base = marker_dir if marker_dir is not None else paths.user_dir()
    marker = base / FIRST_SETUP_MARKER
    if marker.exists():
        return False
    try:
        base.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"opened_at={time.strftime('%Y-%m-%d %H:%M:%S')} port={port}\n",
                          encoding="utf-8")
    except OSError as e:
        logger.debug("写入首次配置标记失败（忽略）: %s", e)
    url = f"http://localhost:{port}/settings"
    logger.info("首次运行且尚未配置 API Key，自动打开浏览器设置页: %s", url)
    open_fn = opener or webbrowser.open
    if opener is not None:
        try:
            open_fn(url)
        except Exception as e:  # noqa: BLE001
            logger.debug("自动打开设置页失败: %s", e)
    else:
        threading.Thread(
            target=lambda: _safe_open_url(open_fn, url),
            daemon=True,
            name="launcher-open-settings",
        ).start()
    return True


def _safe_open_url(open_fn: Callable[[str], Any], url: str) -> None:
    try:
        open_fn(url)
    except Exception as e:  # noqa: BLE001
        logger.debug("自动打开设置页失败: %s", e)


def wait_for_bridge(port: int, timeout: float) -> bool:
    """等桥开始监听。游戏已经在启动流程里了，别让玩家等太久 —— 超时就照常开游戏。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if health_ok(port):
            return True
        time.sleep(0.25)
    return False


def game_running() -> list[int]:
    """已经在跑的 deadlock.exe 进程号（防止重复启动 + 判断游戏有没有退）。

    用 tasklist 而不是 psutil：桥这条链路刻意只依赖核心几个包
    （openai/pydantic/yaml），装包越小、发给别人时越不容易出错。
    """
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {GAME_EXE}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, errors="replace", timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:  # noqa: BLE001
        logger.warning("查询游戏进程失败: %s", e)
        return []
    pids: list[int] = []
    for line in out.splitlines():
        parts = [p.strip().strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == GAME_EXE:
            try:
                pids.append(int(parts[1]))
            except ValueError:
                continue
    return pids


def start_bridge_with_fallback(
    cfg: Any,
    preferred_port: int,
    allow_fallback: bool = True,
    fallback_ports: tuple[int, ...] | None = None,
) -> tuple[bool, int, Any | None]:
    """在本进程内启动翻译桥，若默认端口被无关程序占用则自动顺延至备选端口。

    返回 (是否由本进程新启动, 实际生效端口, BridgeApp 或 None)。
    """
    from .bridge import BridgeApp, BridgeServer

    ports = candidate_ports(preferred_port, allow_fallback=allow_fallback,
                            fallback_ports=fallback_ports)
    for p in ports:
        if is_tongyi_bridge(p, timeout=0.6):
            logger.info("端口 %d 上已经有一个通译桥在跑，直接复用", p)
            return False, p, None

    app = BridgeApp(cfg)
    app.configured_port = preferred_port
    app.start_loop()

    last_err: Exception | None = None
    for p in ports:
        try:
            server = BridgeServer(app, p)
            server.start()               # 内部起线程，不会阻塞这里
            app.port = p
            app.port_auto_switched = (p != preferred_port)
            if app.port_auto_switched:
                logger.warning("端口 %d 被其他程序占用，已自动切换至 http://127.0.0.1:%d",
                               preferred_port, p)
            else:
                logger.info("桥已在本进程内启动: http://127.0.0.1:%d", p)

            # 预热放到后台：本地 Ollama 首次载模型要 30~40 秒，不能挡着游戏启动。
            def _warm() -> None:
                try:
                    t0 = time.perf_counter()
                    ok = app.warmup()
                    logger.info("预热%s，耗时 %.1fs", "完成" if ok else "跳过/失败",
                                time.perf_counter() - t0)
                except Exception as e:  # noqa: BLE001
                    logger.warning("预热异常: %s", e)

            threading.Thread(target=_warm, daemon=True, name="launcher-warmup").start()
            return True, p, app
        except Exception as e:  # noqa: BLE001
            last_err = e
            logger.warning("端口 %d 不可用（%s）%s",
                           p, e, "，尝试下一个备选端口" if p != ports[-1] else "")

    app.close()
    port_list = "/".join(str(x) for x in ports)
    raise RuntimeError(f"端口 {port_list} 均被占用或无法监听：{last_err}")


def start_bridge_embedded(cfg: Any, port: int) -> bool:
    """兼容旧入口：在指定端口内嵌启动桥；返回 False 表示该端口已有通译桥在运行。"""
    started, _, _ = start_bridge_with_fallback(cfg, port, allow_fallback=False)
    return started


def spawn_game(command: list[str]) -> subprocess.Popen | None:
    """原样透传 Steam 给的 %command%。"""
    if not command:
        return None
    try:
        # 不捕获输出：让游戏自己开窗口；cwd 用可执行文件所在目录，和 Steam 直接启动时一致
        return subprocess.Popen(command, cwd=str(Path(command[0]).parent))
    except (OSError, ValueError) as e:  # noqa: BLE001
        logger.error("启动游戏失败: %s（命令: %s）", e, command)
        return None


def wait_for_game(proc: subprocess.Popen, port: int = 0) -> int:
    """等游戏退出；顺便每 15 秒确认一次桥还活着。返回游戏的退出码。

    为什么要顺手看桥：启动器是无窗口的，万一桥中途挂了（端口被占、依赖缺失），
    玩家只会看到"游戏里一直未连接"，没有任何提示。日志里留下时间点，排查时能对上。
    """
    last_state: bool | None = None
    ticks = 0
    while True:
        try:
            proc.wait(timeout=1.0)
            logger.info("游戏已退出（退出码 %s）", proc.returncode)
            return int(proc.returncode or 0)
        except subprocess.TimeoutExpired:
            pass
        except KeyboardInterrupt:
            logger.info("收到中断，准备退出")
            return 0
        ticks += 1
        if port and ticks % 15 == 0:
            alive = health_ok(port, timeout=1.0)
            if alive != last_state:
                logger.info("桥%s", "正常" if alive else "无响应（游戏内会显示未连接）")
                last_state = alive


def split_command(parsed: argparse.Namespace, extra: list[str]) -> list[str]:
    """把"位置参数 + 未知参数"合并成要启动的命令（保持顺序）。

    保留旧函数签名兼容离线单测；现役入口使用 parse_launcher_args() 按前缀剥离自有参数，
    彻底避免游戏参数（如 -high、-h 1080、--config）被 argparse 误拦截。
    """
    return list(parsed.command or []) + list(extra or [])


def _looks_like_executable(token: str) -> bool:
    """判断一个命令行词是否像 Windows 可执行文件路径（如 deadlock.exe）。"""
    cleaned = (token or "").strip().strip('"').lower()
    if not cleaned or cleaned.startswith(("-", "+")):
        return False
    return cleaned.endswith((".exe", ".bat", ".cmd", ".com"))


def normalize_game_command(command: list[str]) -> list[str]:
    """容错纠偏：玩家若误把旧参数插在 tongyi-launch.exe 与 %command% 中间，自动把 exe 挪到首位。

    正常写法（推荐）是：
        "D:\\...\\tongyi-launch.exe" %command% -novid -high
    此时 command[0] 就是 deadlock.exe，直接原样返回。
    若玩家误写成：
        "D:\\...\\tongyi-launch.exe" -w 1920 +fps_max 0 %command%
    Steam 传入的是 ["-w", "1920", "+fps_max", "0", "C:\\...\\deadlock.exe"]。
    这里定位其中的游戏可执行文件并提到 command[0]，避免 Popen 报 WinError 2 导致游戏启动不了。
    """
    if len(command) <= 1 or _looks_like_executable(command[0]):
        return list(command)
    # 先优先匹配 deadlock.exe，其次匹配真实存在的 .exe，再退回任意 .exe 形态
    idx: int | None = None
    for i in range(1, len(command)):
        if Path(command[i]).name.lower() == GAME_EXE:
            idx = i
            break
    if idx is None:
        for i in range(1, len(command)):
            if _looks_like_executable(command[i]) and Path(command[i]).exists():
                idx = i
                break
    if idx is None:
        for i in range(1, len(command)):
            if _looks_like_executable(command[i]):
                idx = i
                break
    if idx is None:
        return list(command)
    reordered = [command[idx], *command[:idx], *command[idx + 1:]]
    logger.warning(
        "检测到游戏启动参数写在 %%command%% 之前，已自动把可执行文件调整到首位: %s",
        reordered[0],
    )
    return reordered


def parse_launcher_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    """只解析排在游戏命令**前面**的启动器自有选项，其余参数原封不动透传给游戏。

    为什么不能对整条 argv 调 argparse.parse_known_args：
      1) argparse 默认 add_help=True，会把 Deadlock 玩家极常用的 `-high`、`-h 1080`、
         `-height 1080`、`-heapsize`、`-hdr` 全按 `-h` 帮助参数拦截并 SystemExit(0)，
         在无窗口 exe 下表现为"不弹窗报错但游戏完全启动不了"；
      2) argparse 默认 allow_abbrev=True，会把 `--c...` / `--p...` 误判成 `--config` /
         `--port` 缩写直接报错退出；
      3) 任何写在 `%command%` 后面的参数都属于游戏本体，启动器绝不该动它们。
    """
    tokens = list(sys.argv[1:] if argv is None else argv)
    ns = argparse.Namespace(
        config=None,
        port=0,
        no_bridge=False,
        stay=False,
        help=False,
        command=[],
    )
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            i += 1
            break
        if tok == "--no-bridge":
            ns.no_bridge = True
            i += 1
            continue
        if tok == "--stay":
            ns.stay = True
            i += 1
            continue
        if tok == "--config":
            if i + 1 < len(tokens):
                ns.config = tokens[i + 1]
                i += 2
                continue
            logger.warning("忽略缺少参数值的 --config")
            i += 1
            continue
        if tok.startswith("--config="):
            ns.config = tok.split("=", 1)[1] or None
            i += 1
            continue
        if tok == "--port":
            if i + 1 < len(tokens):
                try:
                    ns.port = int(tokens[i + 1])
                except ValueError:
                    logger.warning("忽略非法 --port 值: %r", tokens[i + 1])
                i += 2
                continue
            logger.warning("忽略缺少参数值的 --port")
            i += 1
            continue
        if tok.startswith("--port="):
            raw_port = tok.split("=", 1)[1]
            try:
                ns.port = int(raw_port)
            except ValueError:
                logger.warning("忽略非法 --port 值: %r", raw_port)
            i += 1
            continue
        # 仅当用户显式单独运行 `tongyi-launch-cli.exe -h` / `--help` 时才视为帮助，
        # 只要后面跟着其他参数（如 `-h 1080 %command%`）就按游戏参数透传，绝不静默退出。
        if tok in ("-h", "--help") and i == 0 and len(tokens) == 1:
            ns.help = True
            i += 1
            continue
        # 遇到第一个非启动器自有选项（通常是 Steam 展开的 deadlock.exe 或误置在前的游戏开关），
        # 立刻停止解析，剩余参数按原顺序全部交给游戏。
        break

    command = normalize_game_command(tokens[i:])
    ns.command = command
    return ns, command


def _print_help() -> None:
    text = (
        "usage: tongyi-launch [--config PATH] [--port PORT] [--no-bridge] [--stay] "
        "[--] [command ...]\n\n"
        "通译启动器：先起翻译桥，再原样启动游戏（供 Steam 启动选项使用）。\n"
        "Steam 启动选项写法（原有选项放在 %command% 后面）：\n"
        '  "D:\\...\\tongyi-launch.exe" %command% -novid -high\n'
    )
    if sys.stdout is not None:
        try:
            sys.stdout.write(text)
        except OSError:
            pass


def use_bundled_ca() -> str:
    """让 HTTPS 用打包进来的 CA 证书。

    为什么需要：PyInstaller 打包后 `ssl.create_default_context()` 拿不到系统证书库，
    表现是 httpx 建客户端时直接抛 `FileNotFoundError: [Errno 2]`（栈顶在 ssl.py），
    于是**云端翻译一条都发不出去** —— 而源码运行完全正常，只有在打包版里才复现。
    把 SSL_CERT_FILE 指到 certifi 自带的 cacert.pem（spec 里已经收集进来了）即可。
    开发环境不动它：那里系统证书库是好的，改了指错路反而更糟。
    """
    if not getattr(sys, "frozen", False):
        return ""
    try:
        import certifi
        cafile = certifi.where()
    except Exception as e:  # noqa: BLE001
        logger.warning("拿不到 certifi 证书路径: %s", e)
        return ""
    if cafile and os.path.exists(cafile):
        os.environ.setdefault("SSL_CERT_FILE", cafile)
        os.environ.setdefault("REQUESTS_CA_BUNDLE", cafile)
        logger.info("HTTPS 证书: %s", cafile)
        return cafile
    logger.warning("证书文件不存在: %s", cafile)
    return ""


def main(argv: list[str] | None = None) -> int:
    # 必须先建日志：无窗口 exe 没有 stdout，如果参数解析阶段出错，日志是唯一排查线索。
    log_file = setup_logging()
    args, command = parse_launcher_args(argv)
    if args.help:
        _print_help()
        return 0

    logger.info("=" * 60)
    logger.info("dlchat 启动器启动。command=%s", command or "(空)")
    # 必须在任何 httpx 客户端建立之前设置（桥和预热都会建）
    use_bundled_ca()

    from .config import load_config

    cfg = load_config(args.config)
    port = args.port or bridge_port(cfg)

    # 已经有启动器在跑（例如玩家点了两次"开始游戏"）：这次只透传游戏，不碰桥。
    if not single_instance.acquire(LAUNCHER_MUTEX):
        logger.warning("已有启动器在运行，本次只启动游戏（桥交给前一个实例）")
        proc = spawn_game(command)
        if proc is not None:
            return wait_for_game(proc, port)
        return 1

    started_by_us = False
    bridge_app = None
    if not args.no_bridge:
        allow_fallback = not bool(args.port)
        try:
            started_by_us, port, bridge_app = start_bridge_with_fallback(
                cfg, port, allow_fallback=allow_fallback
            )
        except Exception as e:  # noqa: BLE001
            # 桥起不来也要让游戏能开：玩家至少还能正常玩，弹窗告知原因和日志路径
            logger.exception("桥启动失败，继续启动游戏: %s", e)
            show_error_dialog(
                "通译翻译桥未能启动",
                f"翻译桥未能启动，本次游戏仍会照常打开（但游戏内会显示红灯未连通）。\n\n"
                f"原因：{e}\n\n"
                f"建议：关闭占用 8791~8793 端口的程序后重试。\n"
                f"日志位置：{log_file}",
            )

        if started_by_us:
            if wait_for_bridge(port, BRIDGE_WAIT_S):
                logger.info("桥已就绪（http://localhost:%d），开始启动游戏", port)
                maybe_open_first_setup(bridge_app, port)
            else:
                logger.error("等了 %.0fs 桥还没就绪，照常启动游戏（游戏内会显示未连接）",
                             BRIDGE_WAIT_S)
    else:
        logger.info("--no-bridge：只启动游戏")

    if not command:
        if not args.stay:
            logger.info("没有给游戏命令，退出（只想开桥请加 --stay）")
            logger.info("日志: %s", log_file)
            return 0
        logger.info("只起桥模式（Ctrl+C 退出）。日志: %s", log_file)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        return 0

    proc = spawn_game(command)
    if proc is None:
        return 1
    code = wait_for_game(proc, port)
    logger.info("退出（桥随本进程一起结束）")
    # 把游戏的退出码原样传回去：Steam 会把它记进游戏时长/崩溃统计，
    # 排查"游戏莫名退出"时也用得上。
    return code


if __name__ == "__main__":
    raise SystemExit(main())
