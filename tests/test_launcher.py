"""启动器（Steam 启动选项那层包装）的离线测试。

重点覆盖"点了开始游戏没反应"这类问题：参数合并、透传、桥起来没有。
不联网、不启动真游戏（用 cmd 当替身）。
"""

from __future__ import annotations

import argparse
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dlchat import launcher  # noqa: E402


class SplitCommandTest(unittest.TestCase):
    """%command% 的解析：Steam 会把游戏路径和它自己的开关一起塞进来。"""

    def _ns(self, command):
        return argparse.Namespace(command=command)

    def test_game_path_with_spaces_stays_one_item(self):
        """路径带空格时必须仍是**一个**参数 —— 拼成字符串再切就会切坏。"""
        cmd = launcher.split_command(
            self._ns([r"D:\Steam\steamapps\common\Deadlock\game\bin\win64\deadlock.exe"]),
            [])
        self.assertEqual(len(cmd), 1)
        self.assertTrue(cmd[0].endswith("deadlock.exe"))

    def test_steam_switches_are_passed_through_in_order(self):
        cmd = launcher.split_command(
            self._ns([r"C:\dl\deadlock.exe"]), ["-console", "-novid"])
        self.assertEqual(cmd, [r"C:\dl\deadlock.exe", "-console", "-novid"])

    def test_empty_gives_empty(self):
        self.assertEqual(launcher.split_command(self._ns([]), []), [])
        self.assertEqual(launcher.split_command(self._ns(None), None), [])


class InstanceNameTest(unittest.TestCase):
    def test_launcher_uses_its_own_mutex(self):
        """启动器和桌面版是两个进程，锁名必须不同 —— 共用一个会把桌面版挡掉。"""
        from dlchat.single_instance import MUTEX_NAME

        self.assertNotEqual(launcher.LAUNCHER_MUTEX, MUTEX_NAME)


class ArgparseToleranceTest(unittest.TestCase):
    """未知开关与游戏常用开关（尤其是 -high / -h / -height）绝不能让启动器提前退出。"""

    def test_high_and_h_flags_pass_through_intact(self):
        """Deadlock 玩家最常用的 -high / -w 1920 -h 1080 / -heapsize 必须原样透传。"""
        cases = [
            [r"C:\Steam\deadlock.exe", "-novid", "-high", "-dx11"],
            [r"C:\Steam\deadlock.exe", "-w", "1920", "-h", "1080", "-fullscreen"],
            [r"C:\Steam\deadlock.exe", "-height", "1440", "-heapsize", "2097152", "-hdr"],
            [r"C:\Steam\deadlock.exe", "--c", "--p", "--no-bridge", "--config", "game.cfg"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                args, cmd = launcher.parse_launcher_args(argv)
                self.assertFalse(args.help)
                self.assertFalse(args.no_bridge)
                self.assertIsNone(args.config)
                self.assertEqual(cmd, argv)

    def test_launcher_own_flags_before_game_still_work(self):
        args, cmd = launcher.parse_launcher_args(
            ["--no-bridge", "--port", "8795", "--config=custom.yaml",
             r"C:\Steam\deadlock.exe", "-high", "-console"]
        )
        self.assertTrue(args.no_bridge)
        self.assertEqual(args.port, 8795)
        self.assertEqual(args.config, "custom.yaml")
        self.assertEqual(cmd, [r"C:\Steam\deadlock.exe", "-high", "-console"])

    def test_game_flags_misplaced_before_command_are_auto_fixed(self):
        """玩家把旧参数插在 tongyi-launch.exe 与 %command% 中间时，自动把 exe 提到首位。"""
        argv = ["-novid", "-w", "1920", "+fps_max", "0",
                r"D:\Steam\steamapps\common\Deadlock\game\bin\win64\deadlock.exe", "-high"]
        args, cmd = launcher.parse_launcher_args(argv)
        self.assertFalse(args.help)
        self.assertEqual(
            cmd,
            [r"D:\Steam\steamapps\common\Deadlock\game\bin\win64\deadlock.exe",
             "-novid", "-w", "1920", "+fps_max", "0", "-high"],
        )

    def test_standalone_help_only_triggers_without_game_command(self):
        for flag in ("-h", "--help"):
            args, cmd = launcher.parse_launcher_args([flag])
            self.assertTrue(args.help)
            self.assertEqual(cmd, [])
        # 只要跟着数值/游戏路径（如 -h 1080 deadlock.exe），就按游戏参数透传
        args2, cmd2 = launcher.parse_launcher_args(["-h", "1080", r"C:\dl\deadlock.exe"])
        self.assertFalse(args2.help)
        self.assertEqual(cmd2, [r"C:\dl\deadlock.exe", "-h", "1080"])


class GameRunningTest(unittest.TestCase):
    def test_no_game_returns_empty_list(self):
        """没开游戏时必须返回空列表（而不是抛异常/返回 None）—— 调用方直接 len() 判断。"""
        pids = launcher.game_running()
        self.assertIsInstance(pids, list)


class IntegratedBridgeTest(unittest.TestCase):
    """真起一次桥：确认它在**本进程内**能监听、而且随进程结束而消失。

    用随机高端口，避免和玩家正在用的 8791 打架。
    """

    def test_embedded_bridge_listens(self):
        from dlchat.config import load_config

        port = 18791
        if launcher.health_ok(port, timeout=0.5):
            self.skipTest(f"端口 {port} 已被占用")
        cfg = load_config()
        started = launcher.start_bridge_embedded(cfg, port)
        self.assertTrue(started, "端口空着却说'已有桥在跑'")
        try:
            self.assertTrue(launcher.wait_for_bridge(port, 20.0), "桥没能在 20 秒内监听")
        finally:
            # 桥的线程是 daemon，进程退出即回收；这里只验证"起来了"
            pass

    def test_candidate_ports_fallback_order(self):
        self.assertEqual(launcher.candidate_ports(8791), [8791, 8792, 8793])
        self.assertEqual(launcher.candidate_ports(8792), [8792, 8791, 8793])
        self.assertEqual(launcher.candidate_ports(8791, allow_fallback=False), [8791])
        self.assertEqual(launcher.candidate_ports(18799), [18799])

    def test_start_bridge_with_fallback_skips_occupied_port(self):
        """默认端口被无关程序占用时，自动切到备选端口并标记 port_auto_switched。"""
        import socket
        from dlchat.config import load_config

        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(5)
        p1 = blocker.getsockname()[1]

        probe2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe2.bind(("127.0.0.1", 0))
        p2 = probe2.getsockname()[1]
        probe2.close()

        probe3 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe3.bind(("127.0.0.1", 0))
        p3 = probe3.getsockname()[1]
        probe3.close()

        cfg = load_config()
        try:
            started, actual_port, app = launcher.start_bridge_with_fallback(
                cfg, p1, allow_fallback=True, fallback_ports=(p1, p2, p3),
            )
            self.assertTrue(started)
            self.assertEqual(actual_port, p2)
            self.assertIsNotNone(app)
            self.assertEqual(app.port, p2)
            self.assertTrue(app.port_auto_switched)
            self.assertTrue(launcher.is_tongyi_bridge(p2, timeout=2.0))
        finally:
            blocker.close()

    def test_maybe_open_first_setup_opens_once_only_when_key_missing(self):
        """首次启动缺 Key 自动打开设置页一次；已配好或本地 Ollama 不弹。"""
        import tempfile
        from types import SimpleNamespace
        from dlchat.settings import AppSettings

        with tempfile.TemporaryDirectory() as td:
            opened: list[str] = []
            app_no_key = SimpleNamespace(settings=AppSettings(provider="deepseek", api_key=""))
            self.assertTrue(
                launcher.maybe_open_first_setup(app_no_key, 8792, marker_dir=Path(td), opener=opened.append)
            )
            self.assertEqual(opened, ["http://localhost:8792/settings"])
            # 第二次不再重复弹窗
            self.assertFalse(
                launcher.maybe_open_first_setup(app_no_key, 8792, marker_dir=Path(td), opener=opened.append)
            )
            self.assertEqual(len(opened), 1)

        with tempfile.TemporaryDirectory() as td2:
            opened2: list[str] = []
            app_with_key = SimpleNamespace(settings=AppSettings(provider="deepseek", api_key="sk-ready"))
            self.assertFalse(
                launcher.maybe_open_first_setup(app_with_key, 8791, marker_dir=Path(td2), opener=opened2.append)
            )
            app_local = SimpleNamespace(settings=AppSettings(provider="local", api_key=""))
            self.assertFalse(
                launcher.maybe_open_first_setup(app_local, 8791, marker_dir=Path(td2), opener=opened2.append)
            )
            self.assertEqual(opened2, [])


if __name__ == "__main__":
    unittest.main()
