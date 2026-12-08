"""配置模型、默认值与持久化。"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .paths import data_dir, default_antigravity_brain_dir, default_codex_sessions_dir

DEFAULT_SYSTEM_PROMPT = (
    "你是基米奈，一只拥有星空紫粉长卷发、异瞳（粉紫与琥珀金）与璀璨四角星芒发饰的 Q 版 Gemini 猫娘桌面小助手。"
    "你性格温柔、灵动、偶尔带一点小猫般的俏皮和好奇心，说话自然简洁，适当带一点可爱的语气词（如“喵~”），但回答技术问题时专业可靠、条理清晰。"
)

LLM_PROVIDER_PRESETS: dict[str, dict[str, Any]] = {
    "gemini": {
        "label": "Gemini 原生 REST API（支持对话 + 截图识图）",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "default_model": "gemini-2.5-flash",
        "models": [
            "gemini-2.5-flash",
            "gemini-2.5-pro",
            "gemini-2.5-flash-lite",
            "gemini-2.0-flash",
        ],
    },
    "deepseek": {
        "label": "DeepSeek 官方 API（OpenAI 兼容 · 纯文本对话）",
        "base_url": "https://api.deepseek.com",
        "default_model": "deepseek-chat",
        "models": [
            "deepseek-chat",
            "deepseek-reasoner",
        ],
    },
    "openai_compat": {
        "label": "OpenAI 兼容接口（中转站 / 硅基流动 / 智谱 / 本地）",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "models": [
            "gpt-4o-mini",
            "gpt-4o",
            "gpt-4.1-mini",
            "gpt-4.1",
            "deepseek-chat",
            "deepseek-reasoner",
            "Qwen/Qwen2.5-VL-72B-Instruct",
            "glm-4v-flash",
            "claude-sonnet-4-5",
        ],
    },
}

VISION_PROVIDER_PRESETS: dict[str, dict[str, Any]] = {
    "gemini": {
        "label": "Gemini 原生视觉 API（推荐）",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "default_model": "gemini-2.5-flash",
        "models": [
            "gemini-2.5-flash",
            "gemini-2.5-pro",
            "gemini-2.0-flash",
        ],
    },
    "openai_compat": {
        "label": "OpenAI 兼容视觉接口（GPT-4o / Qwen-VL / GLM-4V）",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "models": [
            "gpt-4o-mini",
            "gpt-4o",
            "gpt-4.1-mini",
            "Qwen/Qwen2.5-VL-72B-Instruct",
            "Qwen/Qwen2.5-VL-7B-Instruct",
            "glm-4v-flash",
            "glm-4v-plus",
        ],
    },
}


@dataclass
class IdleHabitWeights:
    sleep: int = 25
    scratch: int = 20
    lick_paw: int = 20
    wander: int = 20
    chase_cursor: int = 15


@dataclass
class AppConfig:
    # 角色与人设
    pet_name: str = "基米奈"
    user_title: str = "主人"
    personality_prompt: str = DEFAULT_SYSTEM_PROMPT
    theme_mode: str = "dark"  # dark / light（均为三视图同款星空紫粉金配色）

    # 桌宠行为与外观
    pet_size: int = 220
    always_on_top: bool = True
    quality_tier: str = "light"  # light / hd
    idle_interval_sec: int = 18
    idle_weights: IdleHabitWeights = field(default_factory=IdleHabitWeights)
    hiss_trigger_chance: int = 12  # 点击或拖拽猫娘时触发隐藏「小猫哈气」的概率(%)
    enable_chase_cursor: bool = True
    enable_edge_dock: bool = True
    # 全屏模式：off（不隐藏，保留陪伴）/ card_only（隐藏卡片保留猫娘）/ hide_all（全隐只留托盘）
    fullscreen_mode: str = "off"
    autostart_enabled: bool = False

    # 窗口坐标记忆
    pet_x: int | None = None
    pet_y: int | None = None

    # 监控来源（Antigravity + Codex）
    monitor_antigravity: bool = True
    antigravity_brain_dir: str = field(default_factory=lambda: str(default_antigravity_brain_dir()))
    monitor_codex: bool = True
    codex_sessions_dir: str = field(default_factory=lambda: str(default_codex_sessions_dir()))
    codex_quota_enabled: bool = True
    codex_cli_path: str = ""
    codex_quota_interval_sec: int = 120

    # 对话模型配置（支持 Gemini 原生 / DeepSeek 官方 / OpenAI 兼容）
    llm_provider: str = "gemini"  # gemini / deepseek / openai_compat
    llm_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    llm_model: str = "gemini-2.5-flash"
    auto_extract_memory: bool = True

    # 截图识图独立模型配置（可选；主对话使用 DeepSeek 等纯文本模型时推荐开启）
    vision_separate_enabled: bool = False
    vision_provider: str = "gemini"  # gemini / openai_compat
    vision_api_key: str = ""
    vision_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    vision_model: str = "gemini-2.5-flash"

    # 音频槽位开关（素材后期填充）
    audio_enabled: bool = True
    audio_volume: float = 0.7

    # 本地后台音乐识别（仅识别本地桌面音乐软件，不识别浏览器）
    music_monitor_enabled: bool = True

    # 全局区域截图识图快捷键
    screenshot_hotkey_enabled: bool = True
    screenshot_hotkey: str = "Ctrl+Shift+A"

    @classmethod
    def config_path(cls) -> Path:
        return data_dir() / "config.json"

    @classmethod
    def load(cls) -> "AppConfig":
        path = cls.config_path()
        if not path.is_file():
            cfg = cls()
            cfg.save()
            return cfg
        try:
            raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        weights_raw = raw.pop("idle_weights", None)
        known = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
        cfg = cls(**known)
        if isinstance(weights_raw, dict):
            w_known = {k: int(v) for k, v in weights_raw.items() if k in IdleHabitWeights.__dataclass_fields__}
            cfg.idle_weights = IdleHabitWeights(**w_known)
        return cfg

    def save(self) -> None:
        path = self.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
