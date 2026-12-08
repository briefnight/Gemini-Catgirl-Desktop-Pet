"""客户端控制台内置对话模型请求封装（原生 Gemini REST + OpenAI 兼容双模式、多模态识图与轻量化记忆提取）。"""
from __future__ import annotations

import base64
import io
import re
from typing import Sequence

import httpx
from PIL import Image

from .config import AppConfig, LLM_PROVIDER_PRESETS


def resolve_vision_credentials(cfg: AppConfig) -> tuple[str, str, str, str]:
    """解析截图识图实际使用的 (provider, base_url, api_key, model)。"""
    if getattr(cfg, "vision_separate_enabled", False):
        provider = (getattr(cfg, "vision_provider", "gemini") or "gemini").strip()
        default_base = (
            "https://generativelanguage.googleapis.com/v1beta"
            if provider == "gemini"
            else "https://api.openai.com/v1"
        )
        base = (getattr(cfg, "vision_base_url", "") or default_base).strip().rstrip("/")
        api_key = (getattr(cfg, "vision_api_key", "") or "").strip()
        model = (getattr(cfg, "vision_model", "") or ("gemini-2.5-flash" if provider == "gemini" else "gpt-4o-mini")).strip()
        return provider, base, api_key, model

    provider = (cfg.llm_provider or "gemini").strip()
    preset = LLM_PROVIDER_PRESETS.get(provider, LLM_PROVIDER_PRESETS["gemini"])
    base = (cfg.llm_base_url or preset["base_url"]).strip().rstrip("/")
    api_key = (cfg.llm_api_key or "").strip()
    model = (cfg.llm_model or preset["default_model"]).strip()
    return provider, base, api_key, model


def fetch_available_models(
    provider: str,
    base_url: str,
    api_key: str,
    timeout: float = 12.0,
) -> tuple[bool, list[str], str]:
    """在线拉取当前接口可用的模型列表，便于下拉框直接点选。"""
    key = (api_key or "").strip()
    if not key:
        return False, [], "请先填写 API Key 再拉取可用模型列表。"
    preset = LLM_PROVIDER_PRESETS.get(provider, LLM_PROVIDER_PRESETS["openai_compat"])
    base = (base_url or preset["base_url"]).strip().rstrip("/")
    try:
        with httpx.Client(timeout=timeout) as client:
            if provider == "gemini":
                url = f"{base}/models"
                resp = client.get(url, params={"key": key, "pageSize": 100})
                resp.raise_for_status()
                data = resp.json()
                raw_models = data.get("models") or []
                names: list[str] = []
                for item in raw_models:
                    if not isinstance(item, dict):
                        continue
                    methods = item.get("supportedGenerationMethods") or []
                    if methods and "generateContent" not in methods:
                        continue
                    name = str(item.get("name", "")).removeprefix("models/").strip()
                    if name and name not in names:
                        names.append(name)
                return True, names, f"已拉取 {len(names)} 个 Gemini 可用模型"

            url = base
            if url.endswith("/chat/completions"):
                url = url[: -len("/chat/completions")]
            url = f"{url}/models"
            resp = client.get(url, headers={"Authorization": f"Bearer {key}"})
            resp.raise_for_status()
            data = resp.json()
            raw_models = data.get("data") or []
            names = []
            for item in raw_models:
                if isinstance(item, dict):
                    mid = str(item.get("id", "")).strip()
                    if mid and mid not in names:
                        names.append(mid)
            return True, names, f"已拉取 {len(names)} 个可用模型"
    except httpx.HTTPStatusError as exc:
        return False, [], f"拉取失败（HTTP {exc.response.status_code}），请检查 API Key 与 Base URL。"
    except Exception as exc:
        return False, [], f"拉取模型列表失败：{exc}"


def build_system_instruction(cfg: AppConfig, memories: Sequence[dict]) -> str:
    parts = [cfg.personality_prompt.strip()]
    parts.append(f"你的名字是「{cfg.pet_name}」，称呼用户为「{cfg.user_title}」。")
    if memories:
        mem_lines = [f"- [{m.get('category', '通用')}] {m.get('content', '')}" for m in memories[:25]]
        parts.append("以下是你记住的关于用户的长期记忆，请在合适时自然运用：\n" + "\n".join(mem_lines))
    return "\n\n".join(parts)


def extract_candidate_memories(user_text: str) -> list[tuple[str, str]]:
    """从用户输入中低侵入地识别显式记忆线索，避免误存无关闲聊。"""
    text = user_text.strip()
    if not text or len(text) > 220:
        return []
    found: list[tuple[str, str]] = []
    patterns = [
        (r"(?:记住|请记住|帮我记住)[：:，,\s]*(.+)", "约定"),
        (r"(?:我叫|我的名字是|你可以叫我)[：:\s]*([^\s，,。.!！]{1,16})", "称呼"),
        (r"(?:我喜欢|我最喜欢|我偏爱)[：:\s]*([^。.!！\n]{2,40})", "偏好"),
        (r"(?:我平时用|我主要写|我的技术栈是)[：:\s]*([^。.!！\n]{2,50})", "开发习惯"),
    ]
    for pat, cat in patterns:
        m = re.search(pat, text)
        if m:
            val = m.group(1).strip(" 。.!！，,")
            if len(val) >= 2:
                found.append((f"{cat}：{val}" if cat != "约定" else val, cat))
    return found


def encode_image_for_vision(image_bytes: bytes, max_side: int = 1600, jpeg_quality: int = 88) -> tuple[str, str]:
    """将截图压缩为适合多模态视觉模型的 Base64 字符串，返回 (mime_type, b64_str)。"""
    im = Image.open(io.BytesIO(image_bytes))
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGB")
    w, h = im.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        im = im.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.Resampling.LANCZOS)

    out = io.BytesIO()
    if im.mode == "RGBA":
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[3])
        im = bg
    im.save(out, format="JPEG", quality=jpeg_quality, optimize=True)
    return "image/jpeg", base64.b64encode(out.getvalue()).decode("ascii")


def build_vision_payload(
    cfg: AppConfig,
    image_b64: str,
    mime_type: str,
    turns: Sequence[dict],
    memories: Sequence[dict],
) -> tuple[str, dict, dict, dict]:
    """构建 Gemini 原生或 OpenAI 兼容多模态请求，返回 (url, headers, params, json_payload)。"""
    system_text = (
        build_system_instruction(cfg, memories)
        + "\n\n当前用户上传了一张屏幕截图，请结合图片内容精准、清晰、有条理地回答用户的问题；"
        "若是代码/报错请给出直接可执行的排查建议，若是文字识别请尽量完整准确提取。"
    )
    provider, base, api_key, model = resolve_vision_credentials(cfg)

    if provider == "gemini":
        url = f"{base}/models/{model}:generateContent"
        contents = []
        image_attached = False
        for msg in turns[-16:]:
            role = "user" if msg.get("role") == "user" else "model"
            text = str(msg.get("content", ""))
            parts: list[dict] = []
            if role == "user" and not image_attached:
                parts.append({"inline_data": {"mime_type": mime_type, "data": image_b64}})
                image_attached = True
            parts.append({"text": text})
            contents.append({"role": role, "parts": parts})
        payload = {
            "system_instruction": {"parts": [{"text": system_text}]},
            "contents": contents,
        }
        return url, {}, {"key": api_key}, payload

    url = f"{base}/chat/completions" if not base.endswith("/chat/completions") else base
    messages: list[dict] = [{"role": "system", "content": system_text}]
    image_attached = False
    data_uri = f"data:{mime_type};base64,{image_b64}"
    for msg in turns[-16:]:
        role = "user" if msg.get("role") == "user" else "assistant"
        text = str(msg.get("content", ""))
        if role == "user" and not image_attached:
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": text},
                        {"type": "image_url", "image_url": {"url": data_uri}},
                    ],
                }
            )
            image_attached = True
        else:
            messages.append({"role": role, "content": text})
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages}
    return url, headers, {}, payload


def send_chat_completion(
    cfg: AppConfig,
    history: Sequence[dict],
    memories: Sequence[dict],
    timeout: float = 45.0,
) -> str:
    api_key = cfg.llm_api_key.strip()
    if not api_key:
        return "还没有填写 API Key 喵~ 请先在「设定中心 → 对话模型」里填入 Gemini 或兼容接口的 API Key 哦！"

    system_text = build_system_instruction(cfg, memories)
    preset = LLM_PROVIDER_PRESETS.get(cfg.llm_provider, LLM_PROVIDER_PRESETS["gemini"])
    base = (cfg.llm_base_url or preset["base_url"]).strip().rstrip("/")
    model = cfg.llm_model.strip() or str(preset["default_model"])
    eff_timeout = max(timeout, 90.0) if "reasoner" in model.lower() else timeout

    try:
        if cfg.llm_provider == "gemini":
            url = f"{base}/models/{model}:generateContent"
            contents = []
            for msg in history[-20:]:
                role = "user" if msg.get("role") == "user" else "model"
                contents.append({"role": role, "parts": [{"text": str(msg.get("content", ""))}]})
            payload = {
                "system_instruction": {"parts": [{"text": system_text}]},
                "contents": contents,
            }
            with httpx.Client(timeout=eff_timeout) as client:
                resp = client.post(url, params={"key": api_key}, json=payload)
                resp.raise_for_status()
                data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                return "呜喵…模型没有返回内容，请稍后再试试。"
            parts = candidates[0].get("content", {}).get("parts", [])
            reply = "".join(str(p.get("text", "")) for p in parts).strip()
            return reply or "呜喵…收到空回复了。"
        else:
            url = f"{base}/chat/completions" if not base.endswith("/chat/completions") else base
            messages = [{"role": "system", "content": system_text}]
            for msg in history[-20:]:
                role = "user" if msg.get("role") == "user" else "assistant"
                messages.append({"role": role, "content": str(msg.get("content", ""))})
            headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
            payload = {"model": model, "messages": messages}
            with httpx.Client(timeout=eff_timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return "呜喵…接口没有返回有效回复。"
            return str(choices[0].get("message", {}).get("content", "")).strip() or "收到空回复了喵。"
    except httpx.HTTPStatusError as exc:
        return f"请求失败（HTTP {exc.response.status_code}）喵~ 请检查 API Key、模型名或接口地址。"
    except Exception as exc:
        return f"连接对话服务失败喵~ 原因：{exc}"


def send_vision_chat_completion(
    cfg: AppConfig,
    image_bytes: bytes,
    turns: Sequence[dict],
    memories: Sequence[dict],
    timeout: float = 60.0,
) -> str:
    """发送带截图的多模态视觉问答请求，支持围绕同一张截图多轮追问。"""
    provider, base, api_key, model = resolve_vision_credentials(cfg)
    if not api_key:
        return "还没有填写识图 API Key 喵~ 请先在「客户端控制台 → 设定中心 → 对话与识图模型」里填入 Gemini 或支持视觉的兼容接口 Key 哦！"
    if provider == "deepseek" or ("api.deepseek.com" in base.lower() and model.lower().startswith("deepseek")):
        return (
            "DeepSeek 官方接口目前是纯文本模型，暂不支持直接识别截图喵~\n"
            "请在「客户端控制台 → 设定中心 → 内置对话与识图模型」中勾选「截图识图使用独立模型配置」，"
            "选择 Gemini 或 Qwen-VL / GLM-4V / GPT-4o 等支持视觉的模型，即可聊天走 DeepSeek、识图走视觉模型！"
        )

    try:
        mime_type, image_b64 = encode_image_for_vision(image_bytes)
        url, headers, params, payload = build_vision_payload(cfg, image_b64, mime_type, turns, memories)
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, headers=headers, params=params, json=payload)
            resp.raise_for_status()
            data = resp.json()

        if provider == "gemini":
            candidates = data.get("candidates") or []
            if not candidates:
                return "呜喵…视觉模型没有返回内容，请稍后再试。"
            parts = candidates[0].get("content", {}).get("parts", [])
            reply = "".join(str(p.get("text", "")) for p in parts).strip()
            return reply or "呜喵…收到空回复了。"

        choices = data.get("choices") or []
        if not choices:
            return "呜喵…接口没有返回有效识别结果。"
        content = choices[0].get("message", {}).get("content", "")
        if isinstance(content, list):
            content = "".join(str(x.get("text", "")) for x in content if isinstance(x, dict))
        return str(content).strip() or "收到空回复了喵。"
    except httpx.HTTPStatusError as exc:
        return (
            f"识图请求失败（HTTP {exc.response.status_code}）喵~\n"
            f"请检查当前识图模型「{model}」是否支持图片输入，以及 API Key / 接口地址是否正确。"
        )
    except Exception as exc:
        return f"连接识图服务失败喵~ 原因：{exc}"
