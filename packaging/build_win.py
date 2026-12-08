"""Windows 一键打包脚本：使用 PyInstaller 生成免安装目录，如本机装有 Inno Setup 则自动编译图形化 Setup.exe。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = ROOT / "dist" / "JiminaiPet"
ICON_PATH = ROOT / "assets" / "branding" / "app_icon.ico"
ISS_SCRIPT = ROOT / "packaging" / "installer.iss"


def verify_assets() -> None:
    """只读校验 manifest 与所有动作/图标文件齐全（不覆盖精调后的动态 WebP 素材）。"""
    manifest_path = ROOT / "assets" / "pet" / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"缺少动作清单: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    actions = manifest.get("actions") or {}
    if not actions:
        raise RuntimeError("manifest.json 中没有任何已编译动作")
    for aid, meta in actions.items():
        for tier in ("hd", "light"):
            rel = meta.get(tier)
            if rel:
                p = ROOT / "assets" / "pet" / rel
                if not p.is_file():
                    raise FileNotFoundError(f"动作 {aid} 缺少 {tier} 文件: {p}")
    if not ICON_PATH.is_file():
        raise FileNotFoundError(f"缺少应用图标: {ICON_PATH}")
    print(f"[CHECK] 素材校验通过：共 {len(actions)} 个动作（HD + Light 全部齐全），图标就绪。")


def find_iscc() -> str | None:
    found = shutil.which("iscc") or shutil.which("ISCC")
    if found:
        return found
    candidates = (
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
        r"C:\Program Files (x86)\Inno Setup 5\ISCC.exe",
    )
    for cand in candidates:
        if os.path.isfile(cand):
            return cand
    return None


def main() -> int:
    verify_assets()

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "JiminaiPet",
        "--paths",
        str(ROOT / "src"),
        "--add-data",
        f"{ROOT / 'assets' / 'branding'};assets/branding",
        "--add-data",
        f"{ROOT / 'assets' / 'pet'};assets/pet",
        "--add-data",
        f"{ROOT / 'assets' / 'audio'};assets/audio",
        "--hidden-import",
        "pyaudiowpatch",
        "--hidden-import",
        "_portaudiowpatch",
        "--collect-binaries",
        "pyaudiowpatch",
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.QtPdf",
        "--exclude-module",
        "PySide6.Qt3DCore",
        "--exclude-module",
        "PySide6.Qt3DRender",
        "--exclude-module",
        "PySide6.QtQml",
        "--exclude-module",
        "PySide6.QtQuick",
        "--exclude-module",
        "PySide6.QtDesigner",
        "--exclude-module",
        "PySide6.QtCharts",
        "--exclude-module",
        "PySide6.QtSql",
        "--exclude-module",
        "PySide6.QtTest",
        str(ROOT / "run_pet.py"),
    ]
    if ICON_PATH.is_file():
        cmd.extend(["--icon", str(ICON_PATH)])

    print("[BUILD] 开始执行 PyInstaller 打包...")
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    print(f"[OK] 绿色版可执行目录已生成: {DIST_DIR}")

    iscc = find_iscc()
    if iscc and ISS_SCRIPT.is_file():
        print(f"[BUILD] 检测到 Inno Setup ({iscc})，正在编译 Windows 图形化安装包...")
        subprocess.run([iscc, str(ISS_SCRIPT)], cwd=str(ROOT), check=True)
        print(f"[OK] 图形化安装包已生成在: {ROOT / 'dist'}")
    else:
        print(
            "[INFO] 未检测到 Inno Setup (ISCC.exe)。安装 Inno Setup 6 后再次运行本脚本，"
            "或直接用 Inno Setup 打开 packaging/installer.iss 即可生成图形化 Setup.exe。"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
