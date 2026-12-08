"""应用路径与资源定位，兼容源码运行与 PyInstaller 打包运行。"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def project_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


def assets_dir() -> Path:
    return project_root() / "assets"


def data_dir() -> Path:
    override = os.environ.get("JIMINAI_DATA_DIR")
    if override:
        path = Path(override)
    else:
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            path = Path(local_app) / "JiminaiPet"
        else:
            path = Path.home() / ".jiminai_pet"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_antigravity_brain_dir() -> Path:
    return Path.home() / ".gemini" / "antigravity" / "brain"


def default_codex_sessions_dir() -> Path:
    codex_home = os.environ.get("CODEX_HOME")
    if codex_home:
        return Path(codex_home) / "sessions"
    return Path.home() / ".codex" / "sessions"
