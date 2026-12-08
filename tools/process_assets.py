"""基米奈桌宠离线素材处理工具（高帧率 + 全程连贯衔接版）。

核心能力：
1. 将 assets/raw/ 下用 Gemini 生成的纯绿幕(#00FF00)或纯白底图片/视频自动抠像、去溢色；
2. 基于基准立绘 (base_idle.png) 自动统一角色身高比例与脚底地面线，杜绝切动作时忽大忽小；
3. 自动生成首尾回正枢纽衔接帧与循环无缝接缝，支持三段式持续循环元数据 (enter -> loop -> exit)；
4. 支持 --fps 48 / --fps 60 平滑插帧（可选 ffmpeg 运动补偿光流补帧 --motion-interp）；
5. 导出 720x720 (hd) 与 512x512 (light) 透明动态 WebP 与 assets/pet/manifest.json。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Iterable

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "assets" / "raw"
PET_DIR = ROOT / "assets" / "pet"
BRANDING_DIR = ROOT / "assets" / "branding"
REF_THREE_VIEW = ROOT / "assets" / "reference" / "three_view.jpg"

# 全套 29 个标准动作规格注册表
# hub_return=True 表示动作应从 base_idle 起手并平滑回到 base_idle
# sustained_ratios=(enter_end, loop_end) 表示三段式持续循环比例（进入段/中段循环/自然收尾）
ACTION_SPECS: dict[str, dict] = {
    # 第 1 批：核心运转
    "idle_01": {"group": "idle", "label": "主待机", "loop": True, "align": "bottom", "hub_return": True},
    "drag_scruff": {"group": "drag", "label": "拎后脖颈拖拽", "loop": True, "align": "center", "hub_return": False},
    "landing": {"group": "landing", "label": "松手落地", "loop": False, "align": "bottom", "hub_return": True, "hub_enter": False},
    "click_meow": {"group": "click", "label": "点击喵喵叫", "loop": False, "align": "bottom", "hub_return": True},
    "work_pc": {
        "group": "work",
        "label": "用电脑工作",
        "loop": True,
        "sustained": True,
        "sustained_ratios": (0.19, 0.53),
        "align": "bottom",
        "hub_return": True,
    },
    "secret_hiss": {"group": "secret", "label": "小猫哈气（隐藏）", "loop": False, "align": "bottom", "hub_return": False},
    # 第 2 批：猫咪习性闲置行为池
    "idle_sleep_enter": {"group": "sleep", "label": "趴下入睡", "loop": False, "align": "bottom", "hub_return": False},
    "idle_sleep_loop": {"group": "sleep", "label": "趴地上睡觉", "loop": True, "align": "bottom", "hub_return": False},
    "idle_sleep_wake": {"group": "sleep", "label": "揉眼醒来", "loop": False, "align": "bottom", "hub_return": True, "hub_enter": False},
    "idle_scratch": {"group": "idle_habit", "label": "像猫一样搔痒", "loop": False, "align": "bottom", "hub_return": True},
    "idle_lick_paw": {"group": "idle_habit", "label": "像猫一样舔爪子", "loop": False, "align": "bottom", "hub_return": True},
    "chase_left": {"group": "chase", "label": "向左追光标", "loop": True, "direction": "left", "align": "bottom", "hub_return": False},
    "chase_right": {"group": "chase", "label": "向右追光标", "loop": True, "direction": "right", "align": "bottom", "hub_return": False},
    "chase_pounce": {"group": "chase", "label": "扑抓光标", "loop": False, "align": "bottom", "hub_return": True},
    # 第 3 批：桌面移动与贴边
    "move_walk_left": {"group": "move", "label": "向左散步", "loop": True, "direction": "left", "speed": "walk", "align": "bottom", "hub_return": False},
    "move_walk_right": {"group": "move", "label": "向右散步", "loop": True, "direction": "right", "speed": "walk", "align": "bottom", "hub_return": False},
    "move_run_left": {"group": "move", "label": "向左小跑", "loop": True, "direction": "left", "speed": "run", "align": "bottom", "hub_return": False},
    "move_run_right": {"group": "move", "label": "向右小跑", "loop": True, "direction": "right", "speed": "run", "align": "bottom", "hub_return": False},
    "edge_peek": {"group": "edge", "label": "贴边探头", "loop": True, "align": "right", "hub_return": False},
    # 第 4 批：细分工作态与情绪互动
    "work_receive": {"group": "work", "label": "竖耳接单", "loop": False, "align": "bottom", "hub_return": True},
    "work_think": {"group": "work", "label": "深度思考", "loop": True, "sustained": True, "sustained_ratios": (0.16, 0.82), "align": "bottom", "hub_return": True},
    "work_read": {"group": "work", "label": "查阅光屏", "loop": True, "sustained": True, "sustained_ratios": (0.16, 0.82), "align": "bottom", "hub_return": True},
    "work_debug": {"group": "work", "label": "认真排查", "loop": True, "sustained": True, "sustained_ratios": (0.16, 0.82), "align": "bottom", "hub_return": True},
    "work_reply": {"group": "work", "label": "开心讲解", "loop": True, "sustained": True, "sustained_ratios": (0.16, 0.82), "align": "bottom", "hub_return": True},
    "click_pet": {"group": "click", "label": "摸头贴贴", "loop": False, "align": "bottom", "hub_return": True},
    "mood_proud": {"group": "mood", "label": "得意叉腰", "loop": False, "align": "bottom", "hub_return": True},
    "mood_tsundere": {"group": "mood", "label": "鼓脸傲娇", "loop": False, "align": "bottom", "hub_return": True},
    "mood_angry": {"group": "mood", "label": "小生气炸毛", "loop": False, "align": "bottom", "hub_return": True},
    "mood_idea": {"group": "mood", "label": "灵光一闪", "loop": False, "align": "bottom", "hub_return": True},
    # 第 5 批：萌宠日常与投喂互动扩展包
    "idle_nod_off": {"group": "idle_habit", "label": "打瞌睡小鸡啄米", "loop": False, "align": "bottom", "hub_return": True},
    "idle_eat_fish_enter": {"group": "idle_habit", "label": "拿出小鱼干", "loop": False, "align": "bottom", "hub_return": False},
    "idle_eat_fish": {"group": "idle_habit", "label": "吃小鱼干", "loop": True, "align": "bottom", "hub_return": False},
    "idle_eat_fish_exit": {"group": "idle_habit", "label": "吃完小鱼干", "loop": False, "align": "bottom", "hub_return": True, "hub_enter": False},
    "idle_yarn_ball": {"group": "idle_habit", "label": "玩毛线球", "loop": True, "align": "bottom", "hub_return": False},
    "idle_belly_up": {"group": "idle_habit", "label": "翻肚皮求摸摸", "loop": True, "align": "bottom", "hub_return": False},
    "idle_cardboard_box": {"group": "idle_habit", "label": "钻纸箱发呆", "loop": True, "align": "bottom", "hub_return": False},
    "music_speaker": {
        "group": "music",
        "label": "听歌小音箱摇头",
        "loop": True,
        "sustained": True,
        "sustained_ratios": (0.18, 0.80),
        "align": "bottom",
        "hub_return": True,
    },
}


def detect_bg_mode(arr_rgb: np.ndarray) -> str:
    h, w, _ = arr_rgb.shape
    patch = max(4, min(h, w) // 40)
    corners = np.concatenate(
        [
            arr_rgb[:patch, :patch].reshape(-1, 3),
            arr_rgb[:patch, -patch:].reshape(-1, 3),
            arr_rgb[-patch:, :patch].reshape(-1, 3),
            arr_rgb[-patch:, -patch:].reshape(-1, 3),
        ],
        axis=0,
    )
    med = np.median(corners, axis=0)
    r, g, b = float(med[0]), float(med[1]), float(med[2])
    if g > 130 and g - max(r, b) > 45:
        return "green"
    if r > 230 and g > 230 and b > 230:
        return "white"
    return "green"


def chroma_key_green(img: Image.Image, tolerance: float = 0.32, spill: float = 0.85) -> Image.Image:
    """高质量绿幕抠像 + 边缘绿色溢色抑制（Despill），输出预乘友好干净 RGBA。"""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.float32)
    r, g, b, a = arr[..., 0], arr[..., 1], arr[..., 2], arr[..., 3]

    max_rb = np.maximum(r, b)
    green_excess = (g - max_rb) / 255.0
    green_strength = g / 255.0

    low = max(0.06, 0.24 - tolerance * 0.35)
    high = max(low + 0.08, 0.42 - tolerance * 0.35)
    bg_mask = np.clip((green_excess - low) / (high - low), 0.0, 1.0)
    bg_mask *= np.clip((green_strength - 0.20) / 0.25, 0.0, 1.0)

    new_alpha = a * (1.0 - bg_mask)
    despill_g = np.minimum(g, max_rb + (1.0 - spill) * np.maximum(0.0, g - max_rb))
    edge_weight = np.clip((green_excess - low * 0.4) / (high - low * 0.4 + 1e-5), 0.0, 1.0)
    new_g = g * (1.0 - edge_weight) + despill_g * edge_weight

    zero = new_alpha < 3.0
    new_alpha[zero] = 0.0
    out = np.stack([r, new_g, b, new_alpha], axis=-1)
    out[zero, :3] = 0.0
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGBA")


def key_white_flood(img: Image.Image, threshold: int = 238) -> Image.Image:
    """从画布边缘泛洪抠除纯白背景，保护角色内部的白色袖套、裙边与白袜。"""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8).copy()
    h, w, _ = arr.shape
    rgb = arr[..., :3].astype(np.int16)
    is_white = (rgb[..., 0] >= threshold) & (rgb[..., 1] >= threshold) & (rgb[..., 2] >= threshold)

    visited = np.zeros((h, w), dtype=bool)
    queue: list[tuple[int, int]] = []
    for x in range(w):
        if is_white[0, x]:
            visited[0, x] = True
            queue.append((0, x))
        if is_white[h - 1, x]:
            visited[h - 1, x] = True
            queue.append((h - 1, x))
    for y in range(h):
        if is_white[y, 0] and not visited[y, 0]:
            visited[y, 0] = True
            queue.append((y, 0))
        if is_white[y, w - 1] and not visited[y, w - 1]:
            visited[y, w - 1] = True
            queue.append((y, w - 1))

    head = 0
    while head < len(queue):
        cy, cx = queue[head]
        head += 1
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and is_white[ny, nx]:
                visited[ny, nx] = True
                queue.append((ny, nx))

    arr[visited, 3] = 0
    arr[visited, :3] = 0

    alpha = arr[..., 3].astype(np.float32)
    bright = np.min(arr[..., :3], axis=-1)
    neighbor_bg = np.zeros_like(visited)
    neighbor_bg[1:, :] |= visited[:-1, :]
    neighbor_bg[:-1, :] |= visited[1:, :]
    neighbor_bg[:, 1:] |= visited[:, :-1]
    neighbor_bg[:, :-1] |= visited[:, 1:]
    fringe = (~visited) & neighbor_bg & (bright >= threshold - 28)
    alpha[fringe] *= np.clip((255.0 - bright[fringe]) / 45.0, 0.0, 1.0)
    arr[..., 3] = np.clip(alpha, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def remove_background(img: Image.Image, bg: str = "auto", tolerance: float = 0.32, spill: float = 0.85) -> Image.Image:
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba)
    if np.mean(arr[..., 3] < 16) > 0.15:
        return rgba
    mode = detect_bg_mode(arr[..., :3]) if bg == "auto" else bg
    if mode == "white":
        return key_white_flood(rgba)
    return chroma_key_green(rgba, tolerance=tolerance, spill=spill)


def premul_blend(img_a: Image.Image, img_b: Image.Image, t: float) -> Image.Image:
    """在预乘 Alpha 空间内进行平滑过渡，避免透明边发黑或闪白。"""
    t = float(max(0.0, min(1.0, t)))
    # Smoothstep 缓动曲线让过渡更自然
    w = t * t * (3.0 - 2.0 * t)
    a = np.asarray(img_a.convert("RGBA"), dtype=np.float32) / 255.0
    b = np.asarray(img_b.convert("RGBA"), dtype=np.float32) / 255.0

    pa = np.empty_like(a)
    pb = np.empty_like(b)
    pa[..., :3] = a[..., :3] * a[..., 3:4]
    pa[..., 3] = a[..., 3]
    pb[..., :3] = b[..., :3] * b[..., 3:4]
    pb[..., 3] = b[..., 3]

    pm = pa * (1.0 - w) + pb * w
    out = np.zeros_like(pm)
    alpha = pm[..., 3:4]
    valid = alpha > 1e-4
    out[..., :3] = np.where(valid, pm[..., :3] / np.maximum(alpha, 1e-4), 0.0)
    out[..., 3:4] = np.where(valid, alpha, 0.0)
    return Image.fromarray(np.clip(out * 255.0, 0, 255).astype(np.uint8), mode="RGBA")


def fit_canvas(
    img: Image.Image,
    size: int,
    align: str = "bottom",
    margin: float = 0.06,
    target_height_ratio: float | None = None,
) -> Image.Image:
    """放入 size x size 透明画布；若提供 target_height_ratio 则按基准角色高度严格锁定比例。"""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    usable = int(size * (1.0 - margin * 2))
    if target_height_ratio is not None and align == "bottom":
        desired_h = int(size * target_height_ratio)
        scale = min(usable / max(1, img.width), desired_h / max(1, img.height))
    else:
        scale = min(usable / max(1, img.width), usable / max(1, img.height))
    nw, nh = max(1, round(img.width * scale)), max(1, round(img.height * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)

    if align == "right":
        x = size - nw
        y = (size - nh) // 2
    elif align == "center":
        x = (size - nw) // 2
        y = (size - nh) // 2
    else:
        x = (size - nw) // 2
        y = size - nh - int(size * margin)
    canvas.alpha_composite(resized, (x, y))
    return canvas


def load_hub_reference(size: int) -> tuple[Image.Image | None, float, int]:
    """加载基准待机立绘，返回 (基准图, 基准角色身高像素, 基准脚底Y坐标)。"""
    hub_path = BRANDING_DIR / "base_idle.png"
    margin_px = int(size * 0.06)
    default_bottom = size - margin_px
    default_h = size * 0.88
    if not hub_path.is_file():
        return None, default_h, default_bottom
    hub = Image.open(hub_path).convert("RGBA")
    if hub.size != (size, size):
        hub = hub.resize((size, size), Image.Resampling.LANCZOS)
    bbox = hub.getbbox()
    if not bbox:
        return hub, default_h, default_bottom
    return hub, float(bbox[3] - bbox[1]), int(bbox[3])


def transform_frames_with_fixed_camera(
    keyed_frames: list[Image.Image],
    size: int,
    spec: dict,
    ref_char_h: float,
    ref_bottom_y: int,
) -> list[Image.Image]:
    """以“固定相机 + 单帧真实角色身高”做统一尺度校准，绝不因下落/跳跃轨迹把角色压矮。"""
    align = spec.get("align", "bottom")
    group = spec.get("group", "")
    bboxes = [f.getbbox() for f in keyed_frames]
    valid = [(i, b) for i, b in enumerate(bboxes) if b is not None]
    if not valid:
        return [Image.new("RGBA", (size, size), (0, 0, 0, 0)) for _ in keyed_frames]

    # 选择代表“标准角色真实身高”的参考帧：
    # - landing 用最后几帧（已稳稳站直在地面上），避免悬空/屈膝影响身高测量
    # - 其他带 hub_return 的动作取首/尾或全部帧的中位身高，消除跳跃/下蹲干扰
    if group == "landing":
        tail_boxes = [b for _, b in valid[-max(1, len(valid) // 6) :]]
        src_char_h = float(np.median([b[3] - b[1] for b in tail_boxes]))
        src_ground_y = float(np.median([b[3] for b in tail_boxes]))
        src_cx = float(np.median([(b[0] + b[2]) * 0.5 for b in tail_boxes]))
    elif spec.get("hub_return") and spec.get("hub_enter", True) and len(valid) >= 8:
        # 首尾均为标准待机姿势的互动/工作动作：优先用首尾几帧测真实角色身高，避免头顶手掌/灯泡/跳跃特效压矮角色
        anchor_boxes = [b for _, b in (valid[:3] + valid[-3:])]
        src_char_h = float(np.median([b[3] - b[1] for b in anchor_boxes]))
        src_ground_y = float(np.median([b[3] for b in anchor_boxes]))
        src_cx = float(np.median([(b[0] + b[2]) * 0.5 for b in anchor_boxes]))
    elif group in ("sleep", "secret"):
        # 趴睡/哈气等压低姿态按宽度比例或合理安全框对齐地面，不硬拉成站立身高
        widths = [b[2] - b[0] for _, b in valid]
        heights = [b[3] - b[1] for _, b in valid]
        max_dim = max(float(np.percentile(widths, 95)), float(np.percentile(heights, 95)), 1.0)
        scale = (size * 0.86) / max_dim
        src_ground_y = float(np.percentile([b[3] for _, b in valid], 95))
        src_cx = float(np.median([(b[0] + b[2]) * 0.5 for _, b in valid]))
        src_char_h = ref_char_h / max(scale, 1e-4)
    else:
        heights = [b[3] - b[1] for _, b in valid]
        src_char_h = float(np.median(heights))
        src_ground_y = float(np.percentile([b[3] for _, b in valid], 95))
        src_cx = float(np.median([(b[0] + b[2]) * 0.5 for _, b in valid]))

    # 统一相机缩放：所有帧共用同一个 scale，让角色自身身高严格等于基准立绘身高
    scale = ref_char_h / max(1.0, src_char_h)

    # 防越界保护：仅当极端姿态真的会裁出画布时才极轻度兜底微调，绝不轻易缩小角色
    ux0 = min(b[0] for _, b in valid)
    uy0 = min(b[1] for _, b in valid)
    ux1 = max(b[2] for _, b in valid)
    uy1 = max(b[3] for _, b in valid)
    uw, uh = max(1, ux1 - ux0), max(1, uy1 - uy0)
    max_safe_scale = min((size * 0.98) / uw, (size * 0.98) / uh)
    if scale > max_safe_scale:
        scale = max_safe_scale

    out_frames: list[Image.Image] = []
    for frame, bbox in zip(keyed_frames, bboxes):
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        if bbox is None:
            out_frames.append(canvas)
            continue
        crop = frame.crop(bbox)
        nw = max(1, round(crop.width * scale))
        nh = max(1, round(crop.height * scale))
        resized = crop.resize((nw, nh), Image.Resampling.LANCZOS)

        if align == "right":
            dx = size - round((ux1 - bbox[0]) * scale)
            dy = round(size * 0.5 - ((uy0 + uy1) * 0.5 - bbox[1]) * scale)
        elif align == "center":
            # 悬空拖拽类：保持与基准立绘完全相同的居中与顶部/底部留白感
            src_cy = (uy0 + uy1) * 0.5
            dx = round(size * 0.5 + (bbox[0] - src_cx) * scale)
            dy = round(size * 0.5 + (bbox[1] - src_cy) * scale)
        else:
            # 地面站立/落地/工作/互动：以源视频的真实地面线 src_ground_y 精准对齐到 ref_bottom_y
            dx = round(size * 0.5 + (bbox[0] - src_cx) * scale)
            dy = round(ref_bottom_y + (bbox[1] - src_ground_y) * scale)

        # 安全钳制防止极个别帧飞出像素边界
        dx = max(-nw + 1, min(size - 1, dx))
        dy = max(-nh + 1, min(size - 1, dy))
        canvas.alpha_composite(resized, (dx, dy))
        out_frames.append(canvas)
    return out_frames


def _find_best_loop_window(
    frames: list[Image.Image],
    min_start: int,
    max_end: int,
    min_span: int,
) -> tuple[int, int]:
    """在 [min_start, max_end] 内自动搜索姿态与运动方向最重合的黄金循环帧对 (loop_start, loop_end)。"""
    n = len(frames)
    lo = max(4, min_start)
    hi = min(n - 4, max_end)
    if hi - lo <= min_span + 4:
        return lo, hi

    # 降采样到 96x96 加速全局搜索
    small = np.stack(
        [np.asarray(frames[i].resize((96, 96), Image.Resampling.BILINEAR), dtype=np.float32) for i in range(lo - 2, hi + 2)]
    )
    best_diff = 1e18
    best_pair = (lo, hi)
    total = hi - lo
    # 步长 2 提速，兼顾精度与速度
    for a in range(2, total - min_span, 2):
        win_a = small[a - 1 : a + 2]
        for b in range(a + min_span, total, 2):
            diff = float(np.mean(np.abs(win_a - small[b - 1 : b + 2])))
            if diff < best_diff:
                best_diff = diff
                best_pair = (lo + a - 2, lo + b - 2)
    return best_pair


def add_hub_and_loop_blends(
    frames: list[Image.Image],
    spec: dict,
    hub_img: Image.Image | None,
    blend_frames: int,
) -> tuple[list[Image.Image], dict | None]:
    """为动画添加正向相位对齐的循环接缝与首尾回正枢纽衔接帧，返回三段式持续循环元数据。"""
    if not frames or blend_frames <= 0:
        return frames, None

    out = list(frames)
    n = len(out)
    sustained_meta: dict | None = None

    # 1) 三段式持续动作（如 work_pc 用电脑工作）：
    #    先自动寻找原生姿态最重合的黄金循环窗口，再使用「正向相位对齐融接」：
    #    让 out[loop_end - seam + i] 融合 out[loop_start - seam + i]，确保 loop_end-1 逼近 loop_start-1，
    #    下一帧跳回 loop_start 时时间轴 100% 向前连续，彻底杜绝倒退抽搐！
    if spec.get("sustained") and n >= 24:
        r_enter, r_exit = spec.get("sustained_ratios", (0.19, 0.53))
        min_start = max(blend_frames + 2, int(n * r_enter))
        max_end = min(n - 4, int(n * r_exit))
        min_span = max(12, int((max_end - min_start) * 0.55))
        loop_start, loop_end = _find_best_loop_window(out, min_start, max_end, min_span)
        if loop_end - loop_start >= 12:
            seam_len = min(max(blend_frames, 12), (loop_end - loop_start) // 3, loop_start)
            # 基于原始未修改帧采样，防止覆盖互相污染
            orig_pre = [out[loop_start - seam_len + i] for i in range(seam_len)]
            for i in range(seam_len):
                t = (i + 1) / (seam_len + 1)
                idx = loop_end - seam_len + i
                out[idx] = premul_blend(out[idx], orig_pre[i], t)
            # 同时让完工出口前 4 帧平滑从融接末帧过渡回真正的后半段，保证退出也无跳动
            exit_bridge = min(6, n - loop_end)
            if exit_bridge >= 2:
                seam_tail = out[loop_end - 1]
                for i in range(exit_bridge):
                    t = (i + 1) / (exit_bridge + 1)
                    out[loop_end + i] = premul_blend(seam_tail, out[loop_end + i], t)
            sustained_meta = {
                "loopStart": loop_start,
                "loopEnd": loop_end,
                "totalFrames": len(out),
            }

    # 2) 普通循环动作（非三段式）：
    #    把末尾 seam_len 帧平滑收拢到 out[0]（而非 out[i]），彻底避免末尾回绕倒退抽搐！
    elif spec.get("loop") and n >= 12:
        seam_len = min(blend_frames, n // 4)
        anchor0 = out[0]
        for i in range(seam_len):
            t = (i + 1) / (seam_len + 1)
            idx = n - seam_len + i
            out[idx] = premul_blend(out[idx], anchor0, t)

    # 3) 需要与主待机枢纽平滑衔接的动作：开头与结尾补预乘 Alpha 回正过渡帧
    if hub_img is not None and spec.get("hub_return"):
        enter_len = min(max(2, blend_frames // 2), 6) if spec.get("hub_enter", True) else 0
        exit_len = min(blend_frames, 10)
        prefix = [premul_blend(hub_img, out[0], (i + 1) / (enter_len + 1)) for i in range(enter_len)]
        suffix = [premul_blend(out[-1], hub_img, (i + 1) / (exit_len + 1)) for i in range(exit_len)]
        out = prefix + out + suffix
        if sustained_meta is not None:
            sustained_meta["loopStart"] += enter_len
            sustained_meta["loopEnd"] += enter_len
            sustained_meta["totalFrames"] = len(out)

    return out, sustained_meta


def extract_video_frames(video_path: Path, fps: int = 48, motion_interp: bool = False) -> list[Image.Image]:
    """使用 imageio-ffmpeg 解码视频帧；开启 motion_interp 时使用光流运动补偿补帧至目标高帧率。"""
    import imageio_ffmpeg

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    probe = subprocess.run([ffmpeg_exe, "-i", str(video_path)], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    width, height = 720, 720
    for token in probe.stderr.replace(",", " ").split():
        if "x" in token:
            parts = token.split("x")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                w, h = int(parts[0]), int(parts[1])
                if 64 <= w <= 8192 and 64 <= h <= 8192:
                    width, height = w, h
                    break

    if motion_interp and fps > 24:
        vf = f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
    else:
        vf = f"fps={fps}"

    cmd = [
        ffmpeg_exe,
        "-i",
        str(video_path),
        "-vf",
        vf,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=True)
    raw = proc.stdout
    frame_bytes = width * height * 3
    count = len(raw) // frame_bytes
    frames: list[Image.Image] = []
    for idx in range(count):
        chunk = raw[idx * frame_bytes : (idx + 1) * frame_bytes]
        frames.append(Image.frombytes("RGB", (width, height), chunk))
    return frames


def save_animated_webp(frames: list[Image.Image], output: Path, fps: int = 48, quality: int = 86) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    # Pillow WebP 帧间隔按毫秒整数存储；48fps ≈ 21ms，60fps ≈ 17ms
    duration_ms = max(10, round(1000 / max(1, fps)))
    frames[0].save(
        output,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        loop=0,
        lossless=False,
        quality=quality,
        method=4,
    )


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def bootstrap_from_three_view(force: bool = False) -> None:
    BRANDING_DIR.mkdir(parents=True, exist_ok=True)
    idle_out = BRANDING_DIR / "base_idle.png"
    icon_png = BRANDING_DIR / "app_icon.png"
    icon_ico = BRANDING_DIR / "app_icon.ico"
    avatar_png = BRANDING_DIR / "chat_avatar.png"

    if not REF_THREE_VIEW.is_file():
        return
    if idle_out.is_file() and icon_ico.is_file() and avatar_png.is_file() and not force:
        return

    sheet = Image.open(REF_THREE_VIEW).convert("RGBA")
    w, h = sheet.size
    front_crop = sheet.crop((int(w * 0.01), int(h * 0.04), int(w * 0.35), int(h * 0.89)))
    keyed = key_white_flood(front_crop, threshold=236)
    bbox = keyed.getbbox()
    if bbox:
        keyed = keyed.crop(bbox)

    if force or not idle_out.is_file():
        fit_canvas(keyed, 720, align="bottom", margin=0.06).save(idle_out)

    kw, kh = keyed.size
    head_size = min(kw, int(kh * 0.62))
    cx = kw // 2
    head = keyed.crop((max(0, cx - head_size // 2), 0, min(kw, cx + head_size // 2), min(kh, head_size)))

    if force or not avatar_png.is_file():
        avatar_bg = Image.new("RGBA", (256, 256), (36, 34, 66, 255))
        avatar_bg.alpha_composite(fit_canvas(head, 256, align="center", margin=0.04))
        avatar_bg.save(avatar_png)

    if force or not icon_png.is_file() or not icon_ico.is_file():
        icon_canvas = fit_canvas(head, 256, align="center", margin=0.02)
        icon_canvas.save(icon_png)
        icon_canvas.save(
            icon_ico,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )


def process_branding(bg: str, tolerance: float, spill: float) -> None:
    BRANDING_DIR.mkdir(parents=True, exist_ok=True)
    raw_idle = RAW_DIR / "base_idle.png"
    if raw_idle.is_file():
        img = remove_background(Image.open(raw_idle), bg=bg, tolerance=tolerance, spill=spill)
        bbox = img.getbbox()
        if bbox:
            img = img.crop(bbox)
        fit_canvas(img, 720, align="bottom", margin=0.06).save(BRANDING_DIR / "base_idle.png")
        print("[OK] 已更新透明基准立绘: assets/branding/base_idle.png")

    raw_icon = RAW_DIR / "app_icon.png"
    if raw_icon.is_file():
        img = Image.open(raw_icon).convert("RGBA")
        img.resize((256, 256), Image.Resampling.LANCZOS).save(BRANDING_DIR / "app_icon.png")
        img.save(
            BRANDING_DIR / "app_icon.ico",
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
        print("[OK] 已更新应用与托盘图标: assets/branding/app_icon.ico")

    raw_avatar = RAW_DIR / "chat_avatar.png"
    if raw_avatar.is_file():
        img = Image.open(raw_avatar).convert("RGBA")
        img.resize((256, 256), Image.Resampling.LANCZOS).save(BRANDING_DIR / "chat_avatar.png")
        print("[OK] 已更新聊天头像: assets/branding/chat_avatar.png")


def iter_raw_actions() -> Iterable[tuple[str, Path]]:
    video_exts = (".mp4", ".mov", ".webm", ".webp", ".gif")
    by_stem: dict[str, Path] = {}
    if RAW_DIR.is_dir():
        for p in sorted(RAW_DIR.iterdir()):
            if p.is_file() and p.suffix.lower() in video_exts:
                clean = p.stem.strip().lower()
                by_stem.setdefault(clean, p)
    for action_id in ACTION_SPECS:
        found = by_stem.get(action_id.lower())
        if found is not None:
            yield action_id, found


def process_actions(
    bg: str,
    tolerance: float,
    spill: float,
    fps: int,
    blend_frames: int,
    motion_interp: bool,
    force: bool,
) -> dict:
    manifest_path = PET_DIR / "manifest.json"
    existing: dict = {}
    if manifest_path.is_file():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    actions_map: dict[str, dict] = dict(existing.get("actions", {}))
    hub_hd, ref_h_hd, ref_bottom_hd = load_hub_reference(720)
    hub_light, ref_h_light, ref_bottom_light = load_hub_reference(512)

    for action_id, raw_path in iter_raw_actions():
        spec = ACTION_SPECS[action_id]
        src_hash = file_sha256(raw_path)
        old = actions_map.get(action_id)
        hd_path = PET_DIR / "hd" / f"{action_id}.webp"
        light_path = PET_DIR / "light" / f"{action_id}.webp"

        if (
            not force
            and old
            and old.get("sourceSha256") == src_hash
            and old.get("fps") == fps
            and hd_path.is_file()
            and light_path.is_file()
        ):
            print(f"[SKIP] {action_id} 源文件与帧率未变更，跳过")
            continue

        print(f"[PROC] 正在处理 {action_id} ({spec['label']}) @ {fps}fps <- {raw_path.name} ...")
        if raw_path.suffix.lower() in (".webp", ".gif"):
            pil = Image.open(raw_path)
            raw_frames: list[Image.Image] = []
            try:
                idx = 0
                while True:
                    pil.seek(idx)
                    raw_frames.append(pil.convert("RGBA"))
                    idx += 1
            except EOFError:
                pass
        else:
            raw_frames = extract_video_frames(raw_path, fps=fps, motion_interp=motion_interp)

        if not raw_frames:
            print(f"[WARN] {raw_path.name} 未读取到有效帧，已跳过")
            continue

        keyed_frames = [remove_background(f, bg=bg, tolerance=tolerance, spill=spill) for f in raw_frames]

        # 使用固定相机 + 单帧基准身高与脚底地面线校准，彻底杜绝下落/跳跃轨迹把角色压矮的问题
        hd_frames = transform_frames_with_fixed_camera(keyed_frames, 720, spec, ref_h_hd, ref_bottom_hd)
        light_frames = transform_frames_with_fixed_camera(keyed_frames, 512, spec, ref_h_light, ref_bottom_light)

        # 添加首尾枢纽回正与循环无缝衔接帧
        hd_frames, sustained_meta = add_hub_and_loop_blends(hd_frames, spec, hub_hd, blend_frames=blend_frames)
        light_frames, _ = add_hub_and_loop_blends(light_frames, spec, hub_light, blend_frames=blend_frames)

        save_animated_webp(hd_frames, hd_path, fps=fps, quality=88)
        save_animated_webp(light_frames, light_path, fps=fps, quality=82)

        entry = {k: v for k, v in spec.items() if k not in ("sustained_ratios", "hub_return", "hub_enter")}
        entry.update(
            {
                "id": action_id,
                "fps": fps,
                "frames": len(hd_frames),
                "durationMs": round(len(hd_frames) * 1000 / fps),
                "hd": f"hd/{action_id}.webp",
                "light": f"light/{action_id}.webp",
                "hdSha256": file_sha256(hd_path),
                "lightSha256": file_sha256(light_path),
                "sourceSha256": src_hash,
            }
        )
        if sustained_meta:
            entry["sustainedProfile"] = sustained_meta
        actions_map[action_id] = entry
        print(f"[OK] 完成 {action_id}: {len(hd_frames)} 帧 @ {fps}fps ({entry['durationMs']}ms)")

    manifest = {
        "schema": 2,
        "character": "基米奈",
        "defaultTier": "light",
        "actions": actions_map,
    }
    PET_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="基米奈桌宠高帧率连贯素材编译工具")
    parser.add_argument("--bg", choices=("auto", "green", "white"), default="auto", help="背景抠像模式")
    parser.add_argument("--tolerance", type=float, default=0.32, help="绿幕抠像容差 (0.1~0.6)")
    parser.add_argument("--spill", type=float, default=0.85, help="去绿边溢色强度 (0.0~1.0)")
    parser.add_argument("--fps", type=int, default=48, help="目标动画帧率（推荐 48 或 60，默认 48）")
    parser.add_argument("--blend-frames", type=int, default=8, help="首尾回正与循环无缝衔接帧数（默认 8）")
    parser.add_argument(
        "--motion-interp",
        action="store_true",
        help="开启 ffmpeg 光流运动补偿补帧（将 24fps 视频平滑插帧至目标高帧率，处理耗时较长但更丝滑）",
    )
    parser.add_argument("--force", action="store_true", help="强制重新处理全部素材")
    parser.add_argument("--bootstrap-three-view", action="store_true", help="强制从三视图重新生成临时占位立绘与图标")
    args = parser.parse_args()

    bootstrap_from_three_view(force=args.bootstrap_three_view)
    process_branding(bg=args.bg, tolerance=args.tolerance, spill=args.spill)
    manifest = process_actions(
        bg=args.bg,
        tolerance=args.tolerance,
        spill=args.spill,
        fps=args.fps,
        blend_frames=args.blend_frames,
        motion_interp=args.motion_interp,
        force=args.force,
    )
    print(f"\n[DONE] 清单已更新 assets/pet/manifest.json，已就绪动作数: {len(manifest['actions'])} / {len(ACTION_SPECS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
