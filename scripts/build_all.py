"""一键完整打包：测试门禁 -> 编译 mod VPK -> PyInstaller 打桥 -> 生成玩家 ZIP。

用法：
    python scripts/build_all.py                 # 完整打包（含测试门禁）
    python scripts/build_all.py --skip-tests    # 跳过单测，快速重打全部产物
    python scripts/build_all.py --mod-only      # 只重新编译 mod VPK
    python scripts/build_all.py --no-mod        # 复用已有 VPK，只重打桥与玩家 ZIP

最终产物（全部落在 build/ 顶层）：
    build/tongyi-pak01_dir.vpk          游戏内 mod（给 DMM 导入）
    build/tongyi-launch/                本机 Steam 启动选项指向的启动器目录
    build/tongyi-players.zip            发给玩家的完整安装包
    build/tongyi-players.zip.sha256     安装包校验值
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build"
WORK_DIR = BUILD_DIR / ".work"
BRIDGE_OUT = WORK_DIR / "bridge"
STAGE_DIR = WORK_DIR / "stage"
LAUNCH_DIR = BUILD_DIR / "tongyi-launch"
PLAYER_DIR = ROOT / "packaging" / "player"
MOD_VPK = BUILD_DIR / "tongyi-pak01_dir.vpk"
ZIP_OUT = BUILD_DIR / "tongyi-players.zip"
SHA_OUT = BUILD_DIR / "tongyi-players.zip.sha256"


def _run(cmd: list[str], title: str) -> None:
    print(f"\n==> {title}")
    print("    " + " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        raise SystemExit(f"[失败] {title} 退出码 {res.returncode}")


def _kill_running_launchers() -> None:
    for exe in ("tongyi-launch.exe", "tongyi-launch-cli.exe"):
        subprocess.run(
            ["taskkill", "/IM", exe, "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _ensure_pyinstaller(py: str) -> None:
    res = subprocess.run(
        [py, "-m", "PyInstaller", "--version"],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise SystemExit(
            "[失败] 当前 Python 未安装 PyInstaller，请先运行：\n"
            f"    {py} -m pip install pyinstaller"
        )
    print(f"[env] Python: {py} | PyInstaller: {res.stdout.strip()}")


def _copy_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )


def _stage_and_zip() -> None:
    if not (BRIDGE_OUT / "tongyi-launch.exe").exists():
        raise SystemExit(f"[失败] 找不到 {BRIDGE_OUT / 'tongyi-launch.exe'}")
    if not MOD_VPK.exists():
        raise SystemExit(f"[失败] 找不到 {MOD_VPK}，请先编译 mod VPK")

    print("\n==> 打包玩家安装包 build/tongyi-players.zip")
    _kill_running_launchers()
    if STAGE_DIR.exists():
        shutil.rmtree(STAGE_DIR)

    launch_stage = STAGE_DIR / "tongyi_launch"
    mod_stage = STAGE_DIR / "mod"
    mod_stage.mkdir(parents=True, exist_ok=True)

    _copy_tree(BRIDGE_OUT, launch_stage)

    # 玩家说明放在根目录和 tongyi_launch/ 各一份，与 package_player_zip.bat 对齐
    shutil.copy2(PLAYER_DIR / "README-zh.txt", STAGE_DIR / "README-zh.txt")
    shutil.copy2(PLAYER_DIR / "START_HERE.bat", launch_stage / "START_HERE.bat")
    shutil.copy2(PLAYER_DIR / "README-zh.txt", launch_stage / "README-zh.txt")

    # 把 config.yaml 提到 exe 同级，方便玩家直观看到与编辑
    internal_cfg = launch_stage / "_internal" / "config.yaml"
    if internal_cfg.exists():
        shutil.copy2(internal_cfg, launch_stage / "config.yaml")

    shutil.copy2(MOD_VPK, mod_stage / "tongyi-pak01_dir.vpk")
    shutil.copy2(PLAYER_DIR / "MOD-README-zh.txt", mod_stage / "README-zh.txt")

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    if ZIP_OUT.exists():
        ZIP_OUT.unlink()

    with zipfile.ZipFile(ZIP_OUT, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(STAGE_DIR.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(STAGE_DIR).as_posix())

    digest = hashlib.sha256(ZIP_OUT.read_bytes()).hexdigest()
    SHA_OUT.write_text(f"{digest}  {ZIP_OUT.name}\n", encoding="utf-8")

    shutil.rmtree(STAGE_DIR, ignore_errors=True)

    # 同步最新启动器到 build/tongyi-launch/（供本机 Steam 启动选项直接使用）
    if LAUNCH_DIR.exists():
        shutil.rmtree(LAUNCH_DIR)
    shutil.move(str(BRIDGE_OUT), str(LAUNCH_DIR))


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="通译一键打包脚本（mod + 桥 + 玩家 ZIP）")
    ap.add_argument("--skip-tests", action="store_true", help="跳过 Python 单测（仍会跑 mod 编译门禁）")
    ap.add_argument("--mod-only", action="store_true", help="只编译打包游戏内 mod VPK")
    ap.add_argument("--no-mod", action="store_true", help="跳过 mod 编译，复用已有 build/tongyi-pak01_dir.vpk")
    args = ap.parse_args(argv)

    if args.mod_only and args.no_mod:
        raise SystemExit("--mod-only 与 --no-mod 不能同时使用")

    started = time.perf_counter()
    py = sys.executable

    if not args.skip_tests:
        _run([py, "-m", "unittest", "discover", "-s", "tests", "-t", "."], "运行 Python 单测")

    if not args.no_mod:
        _run([py, str(ROOT / "scripts" / "stage_compile.py"), "--pack"], "编译并打包游戏内 mod (VPK)")

    if args.mod_only:
        elapsed = time.perf_counter() - started
        print(f"\n[完成] 仅 mod 打包完成，耗时 {elapsed:.1f}s -> {MOD_VPK}")
        return 0

    _ensure_pyinstaller(py)
    _kill_running_launchers()
    _run(
        [
            py, "-m", "PyInstaller",
            "--clean", "--noconfirm",
            "--distpath", str(WORK_DIR),
            "--workpath", str(WORK_DIR / "pyinstaller"),
            str(ROOT / "packaging" / "bridge.spec"),
        ],
        "PyInstaller 打包翻译桥启动器 (exe)",
    )

    _stage_and_zip()

    size_mb = ZIP_OUT.stat().st_size / (1024 * 1024)
    elapsed = time.perf_counter() - started
    print("\n" + "=" * 60)
    print(f"[完成] 一键打包成功（耗时 {elapsed:.1f}s）")
    print(f"  玩家压缩包 : {ZIP_OUT} ({size_mb:.1f} MB)")
    print(f"  SHA-256    : {SHA_OUT}")
    print(f"  本机启动器 : {LAUNCH_DIR / 'tongyi-launch.exe'}")
    print(f"  游戏 Mod   : {MOD_VPK}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
