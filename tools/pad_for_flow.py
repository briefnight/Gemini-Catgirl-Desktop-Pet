"""将 assets/raw/ 中的 1:1 绿幕关键帧左右无缝补齐同色绿幕，输出为标准 16:9 (1280x720) 宽图供 Google Flow 使用。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "assets" / "raw"
OUT_DIR = ROOT / "assets" / "flow_16x9"


def sample_corner_color(img: Image.Image) -> tuple[int, int, int]:
    arr = np.asarray(img.convert("RGB"))
    h, w, _ = arr.shape
    p = max(4, min(h, w) // 40)
    corners = np.concatenate(
        [
            arr[:p, :p].reshape(-1, 3),
            arr[:p, -p:].reshape(-1, 3),
            arr[-p:, :p].reshape(-1, 3),
            arr[-p:, -p:].reshape(-1, 3),
        ],
        axis=0,
    )
    med = np.median(corners, axis=0)
    return int(round(med[0])), int(round(med[1])), int(round(med[2]))


def pad_to_16x9(src: Path, dst: Path, align_right: bool = False) -> None:
    img = Image.open(src).convert("RGB")
    bg = sample_corner_color(img)
    target_w, target_h = 1280, 720
    # 居中图自动额外预留 8% 上下安全留白，防止呆毛/跳起/钟摆晃动时顶到画布边缘
    usable_ratio = 1.0 if align_right else 0.90
    scale = min((target_w * usable_ratio) / max(1, img.width), (target_h * usable_ratio) / max(1, img.height))
    nw, nh = max(1, round(img.width * scale)), max(1, round(img.height * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)

    canvas = Image.new("RGB", (target_w, target_h), bg)
    x = (target_w - nw) if align_right else (target_w - nw) // 2
    y = (target_h - nh) // 2
    canvas.paste(resized, (x, y))
    dst.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(dst, format="PNG")


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    exts = (".png", ".jpg", ".jpeg", ".webp")
    targets = [
        p
        for p in sorted(RAW_DIR.iterdir())
        if p.is_file()
        and p.suffix.lower() in exts
        and p.stem.lower() not in ("app_icon", "chat_avatar")
    ]
    if not targets:
        print(f"[INFO] 请先把 ChatGPT 生成的绿幕图片（如 base_idle.png）放入: {RAW_DIR}")
        return 0

    for src in targets:
        align_right = "edge_peek" in src.stem.lower()
        dst = OUT_DIR / f"{src.stem}_16x9.png"
        pad_to_16x9(src, dst, align_right=align_right)
        print(f"[OK] 已生成 16:9 Flow 专用图: {dst.name} ({'贴右对齐' if align_right else '居中零裁切'})")

    print(f"\n[DONE] 全部处理完成！请打开目录上传到 Google Flow：{OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
