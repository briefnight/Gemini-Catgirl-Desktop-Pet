"""透明动态 WebP 高帧率播放器（60fps 时钟 + 三段式持续循环 + 动作切换平滑交接 + 占位微动效）。"""
from __future__ import annotations

from collections import OrderedDict
import json
import math
import threading
import time
from dataclasses import dataclass

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap

from .paths import assets_dir


def pil_to_qimage(img: Image.Image) -> QImage:
    rgba = img.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    return QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()


def pil_to_qpixmap(img: Image.Image) -> QPixmap:
    return QPixmap.fromImage(pil_to_qimage(img))


@dataclass
class ActionClip:
    action_id: str
    label: str
    loop: bool
    fps: int
    frames: list[QPixmap]
    group: str = "idle"
    sustained_profile: dict | None = None

    @property
    def frame_duration(self) -> float:
        return 1.0 / max(1, self.fps)


class AnimationLibrary:
    """加载 assets/pet/manifest.json 中的透明 WebP 动作包，支持后台线程预解码与 LRU 帧预算缓存。"""

    PRELOAD_PRIORITY = (
        "idle_01",
        "drag_scruff",
        "landing",
        "click_meow",
        "work_pc",
        "secret_hiss",
        "idle_eat_fish",
        "idle_cardboard_box",
        "idle_nod_off",
        "music_speaker",
        "idle_sleep_loop",
        "idle_sleep_enter",
        "idle_sleep_wake",
        "idle_lick_paw",
        "chase_left",
        "chase_right",
        "move_run_left",
        "move_run_right",
        "move_walk_left",
        "move_walk_right",
        "edge_peek",
    )

    def __init__(self, quality_tier: str = "light", max_cached_frames: int = 4200) -> None:
        self.quality_tier = quality_tier
        self.max_cached_frames = max(360, int(max_cached_frames))
        self.manifest: dict = {}
        self._cache: OrderedDict[str, ActionClip] = OrderedDict()
        self._predecoded: dict[str, tuple[dict, list[QImage]]] = {}
        self._predecode_lock = threading.Lock()
        self._preload_gen: int = 0
        self._cached_frame_total: int = 0
        self.base_pixmap: QPixmap = self._load_base_pixmap()
        self.reload(quality_tier)

    def _load_base_pixmap(self) -> QPixmap:
        candidates = [
            assets_dir() / "branding" / "base_idle.png",
            assets_dir() / "branding" / "chat_avatar.png",
        ]
        for cand in candidates:
            if cand.is_file():
                pm = QPixmap(str(cand))
                if not pm.isNull():
                    return pm
        pm = QPixmap(512, 512)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#7C73F0"))
        p.setPen(QPen(QColor("#F0B94E"), 8))
        p.drawEllipse(96, 96, 320, 320)
        p.end()
        return pm

    def reload(self, quality_tier: str | None = None) -> int:
        if quality_tier:
            self.quality_tier = quality_tier
        self._cache.clear()
        with self._predecode_lock:
            self._predecoded.clear()
            self._preload_gen += 1
            gen = self._preload_gen
        self._cached_frame_total = 0
        self.base_pixmap = self._load_base_pixmap()
        manifest_path = assets_dir() / "pet" / "manifest.json"
        if manifest_path.is_file():
            try:
                self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                self.manifest = {}
        else:
            self.manifest = {}
        actions = self.manifest.get("actions", {})
        if actions:
            self._start_background_preload(gen, dict(actions), self.quality_tier)
        return len(actions)

    def _start_background_preload(self, gen: int, actions: dict, tier: str) -> None:
        targets = [aid for aid in self.PRELOAD_PRIORITY if aid in actions]
        if not targets:
            return

        def _worker() -> None:
            tier_key = "hd" if tier == "hd" else "light"
            for aid in targets:
                with self._predecode_lock:
                    if gen != self._preload_gen:
                        return
                meta = actions.get(aid) or {}
                rel = meta.get(tier_key) or meta.get("light") or meta.get("hd")
                if not rel:
                    continue
                path = assets_dir() / "pet" / rel
                if not path.is_file():
                    continue
                imgs: list[QImage] = []
                try:
                    pil = Image.open(path)
                    idx = 0
                    while True:
                        pil.seek(idx)
                        imgs.append(pil_to_qimage(pil))
                        idx += 1
                except EOFError:
                    pass
                except Exception:
                    continue
                if not imgs:
                    continue
                with self._predecode_lock:
                    if gen != self._preload_gen:
                        return
                    self._predecoded[aid] = (meta, imgs)

        threading.Thread(target=_worker, daemon=True).start()

    def available_action_ids(self) -> list[str]:
        return sorted(self.manifest.get("actions", {}).keys())

    def has_clip(self, action_id: str) -> bool:
        return action_id in self.manifest.get("actions", {})

    def _evict_if_needed(self, incoming_frames: int) -> None:
        while self._cache and self._cached_frame_total + incoming_frames > self.max_cached_frames:
            _, evicted = self._cache.popitem(last=False)
            self._cached_frame_total -= len(evicted.frames)

    def get_clip(self, action_id: str) -> ActionClip | None:
        if action_id in self._cache:
            self._cache.move_to_end(action_id)
            return self._cache[action_id]

        # 优先消费后台线程已预解码完成的 QImage，主线程切换几乎 0ms 零卡顿
        pre = None
        with self._predecode_lock:
            pre = self._predecoded.pop(action_id, None)

        if pre is not None:
            meta, qimgs = pre
            frames = [QPixmap.fromImage(qi) for qi in qimgs]
        else:
            meta = self.manifest.get("actions", {}).get(action_id)
            if not meta:
                return None
            tier_key = "hd" if self.quality_tier == "hd" else "light"
            rel = meta.get(tier_key) or meta.get("light") or meta.get("hd")
            if not rel:
                return None
            path = assets_dir() / "pet" / rel
            if not path.is_file():
                return None

            frames = []
            try:
                pil = Image.open(path)
                idx = 0
                while True:
                    pil.seek(idx)
                    frames.append(pil_to_qpixmap(pil))
                    idx += 1
            except EOFError:
                pass
            except Exception:
                return None

        if not frames:
            return None

        clip = ActionClip(
            action_id=action_id,
            label=str(meta.get("label", action_id)),
            loop=bool(meta.get("loop", True)),
            fps=int(meta.get("fps", 48)),
            frames=frames,
            group=str(meta.get("group", "idle")),
            sustained_profile=meta.get("sustainedProfile") if isinstance(meta.get("sustainedProfile"), dict) else None,
        )
        self._evict_if_needed(len(frames))
        self._cache[action_id] = clip
        self._cached_frame_total += len(frames)
        return clip


class PetAnimator:
    """高精度 60fps 帧时钟 + 三段式持续循环 (enter -> loop -> exit) + 动作切换平滑交接。"""

    def __init__(self, library: AnimationLibrary, transition_sec: float = 0.16) -> None:
        self.library = library
        self.transition_sec = max(0.0, float(transition_sec))

        self.action_id: str = "idle_01"
        self.started_at: float = time.perf_counter()
        self.loop: bool = True
        self.duration_sec: float = 4.0
        self.finished: bool = False
        self.edge_side: str = "right"
        self.chase_tilt_deg: float = 0.0

        # 三段式持续循环状态
        self.sustained_phase: str | None = None  # None | "enter" | "loop" | "exit"
        self._exit_requested: bool = False
        self._exit_target_raw: int | None = None
        self._exit_start_ts: float = 0.0
        self._exit_start_frame: int = 0
        self._pending_next: tuple[str, bool | None, float] | None = None

        # 动作切换平滑交接快照与智能过渡参数
        self._prev_snapshot: QImage | None = None
        self._transition_start: float = 0.0
        self._active_transition_sec: float = self.transition_sec
        self._transition_style: str = "plain"
        self._last_render_size: int = 220
        self._last_dpr: float = 1.0
        self._blend_buf_a: QImage | None = None
        self._blend_buf_b: QImage | None = None

    @staticmethod
    def _transition_profile(prev_act: str, next_act: str, base_sec: float) -> tuple[float, str]:
        """根据起止动作类型智能选择衔接时长与物理动效（杜绝千篇一律虚影感）。"""
        if base_sec <= 0.0:
            return 0.0, "plain"

        # 1) 像素级 0px 锚点闭环（极短 40~65ms 微衔接，消除多余重影滞留）
        ultra_tight = {
            ("idle_sleep_enter", "idle_sleep_loop"),
            ("idle_sleep_loop", "idle_sleep_wake"),
        }
        if (prev_act, next_act) in ultra_tight:
            return min(base_sec, 0.045), "plain"

        hub_locked = {
            ("idle_01", "click_meow"),
            ("click_meow", "idle_01"),
            ("idle_01", "work_pc"),
            ("work_pc", "idle_01"),
            ("idle_01", "idle_lick_paw"),
            ("idle_lick_paw", "idle_01"),
            ("idle_01", "idle_nod_off"),
            ("idle_nod_off", "idle_01"),
            ("idle_01", "idle_eat_fish"),
            ("idle_eat_fish", "idle_01"),
            ("idle_01", "music_speaker"),
            ("music_speaker", "idle_01"),
            ("idle_01", "idle_sleep_enter"),
            ("idle_sleep_wake", "idle_01"),
            ("landing", "idle_01"),
        }
        if (prev_act, next_act) in hub_locked:
            return min(base_sec, 0.065), "plain"

        # 2) 左右同态瞬间折返（加轻微横向转身挤压，像 2D 二次元利落回头）
        turn_pairs = {
            ("chase_left", "chase_right"),
            ("chase_right", "chase_left"),
            ("move_walk_left", "move_walk_right"),
            ("move_walk_right", "move_walk_left"),
            ("move_run_left", "move_run_right"),
            ("move_run_right", "move_run_left"),
        }
        if (prev_act, next_act) in turn_pairs:
            return 0.14, "turn"

        # 3) 拎起 / 松手落地（顺应拎起与下落物理动量）
        if next_act == "drag_scruff":
            return 0.11, "lift"
        if prev_act == "drag_scruff" and next_act == "landing":
            return 0.09, "drop"

        # 4) 隐藏炸毛哈气（瞬间俯身扑压进入 + 弹性起立恢复）
        if next_act == "secret_hiss":
            return 0.10, "crouch"
        if prev_act == "secret_hiss":
            return 0.20, "stand"

        # 5) 贴边探头收纳 / 钻出（配合窗口顺滑滑入滑出）
        if prev_act == "edge_peek" or next_act == "edge_peek":
            return 0.15, "plain"

        # 6) 正面待机 <-> 侧面移动/追逐
        side_acts = {
            "move_walk_left",
            "move_walk_right",
            "move_run_left",
            "move_run_right",
            "chase_left",
            "chase_right",
        }
        if prev_act in side_acts or next_act in side_acts:
            return 0.16, "lean"

        return base_sec, "plain"

    def _capture_snapshot(self) -> QImage | None:
        size = max(64, self._last_render_size)
        dpr = max(1.0, min(3.0, self._last_dpr))
        px = max(64, int(round(size * dpr)))
        img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._render_current_layer(p, size, self.elapsed())
        p.end()
        return img

    def play(
        self,
        action_id: str,
        loop: bool | None = None,
        duration_sec: float = 3.2,
        smooth: bool = True,
    ) -> None:
        prev_action = self.action_id
        if smooth and prev_action != action_id and self.transition_sec > 0.0:
            dur, style = self._transition_profile(prev_action, action_id, self.transition_sec)
            if dur > 0.0:
                self._prev_snapshot = self._capture_snapshot()
                self._transition_start = time.perf_counter()
                self._active_transition_sec = dur
                self._transition_style = style
            else:
                self._prev_snapshot = None
        else:
            self._prev_snapshot = None

        clip = self.library.get_clip(action_id)
        self.action_id = action_id
        if action_id not in ("chase_left", "chase_right"):
            self.chase_tilt_deg = 0.0
        self.started_at = time.perf_counter()
        self.finished = False
        self._exit_requested = False
        self._exit_target_raw = None
        self._pending_next = None

        if clip is not None:
            self.loop = clip.loop if loop is None else loop
            self.duration_sec = len(clip.frames) * clip.frame_duration
            if clip.sustained_profile and self.loop:
                self.sustained_phase = "enter"
            else:
                self.sustained_phase = None
        else:
            default_loop = action_id in (
                "idle_01",
                "drag_scruff",
                "work_pc",
                "work_think",
                "work_read",
                "work_debug",
                "work_reply",
                "idle_sleep_loop",
                "move_walk_left",
                "move_walk_right",
                "move_run_left",
                "move_run_right",
                "chase_left",
                "chase_right",
                "edge_peek",
                "music_speaker",
            )
            self.loop = default_loop if loop is None else loop
            self.duration_sec = duration_sec
            self.sustained_phase = None

    def request_exit(
        self,
        next_action: str | None = None,
        next_loop: bool | None = None,
        next_duration: float = 3.2,
    ) -> bool:
        """若当前正在播三段式持续循环动画（如用电脑工作/听歌唱歌），优雅切入自然收尾段，结束后衔接 next_action。"""
        if self.sustained_phase in ("enter", "loop"):
            self._exit_requested = True
            self._exit_target_raw = None
            clip = self.library.get_clip(self.action_id)
            if self.sustained_phase == "loop" and clip is not None and clip.sustained_profile:
                total = len(clip.frames)
                ls = max(0, min(total - 2, int(clip.sustained_profile.get("loopStart", 0))))
                le = max(ls + 1, min(total - 1, int(clip.sustained_profile.get("loopEnd", total - 1))))
                span = le - ls
                loop_speed = max(0.15, min(3.0, float(clip.sustained_profile.get("loopSpeed", 1.0))))
                loop_fd = clip.frame_duration / loop_speed
                cur_raw = max(0, int((time.perf_counter() - self.started_at) / loop_fd))
                self._exit_target_raw = ((cur_raw // span) + 1) * span - 2
            if next_action:
                self._pending_next = (next_action, next_loop, next_duration)
            return True
        if next_action:
            self.play(next_action, loop=next_loop, duration_sec=next_duration, smooth=True)
        return False

    def elapsed(self) -> float:
        return max(0.0, time.perf_counter() - self.started_at)

    def _current_clip_frame_index(self, clip: ActionClip, now: float) -> tuple[int, bool]:
        """基于 perf_counter 精确计算当前帧号（支持普通循环、单次播放及三段式 enter->loop->exit）。"""
        total = len(clip.frames)
        if total <= 1:
            return 0, not self.loop

        sp = clip.sustained_profile
        if sp and self.sustained_phase is not None:
            loop_start = max(0, min(total - 2, int(sp.get("loopStart", 0))))
            loop_end = max(loop_start + 1, min(total - 1, int(sp.get("loopEnd", total - 1))))
            span = loop_end - loop_start
            loop_speed = max(0.15, min(3.0, float(sp.get("loopSpeed", 1.0))))
            loop_fd = clip.frame_duration / loop_speed

            if self.sustained_phase == "enter":
                idx = int((now - self.started_at) / clip.frame_duration)
                if idx >= loop_start:
                    self.sustained_phase = "loop"
                    self.started_at = now - (idx - loop_start) * loop_fd
                    idx = loop_start + ((idx - loop_start) % span)
                return min(total - 1, idx), False

            if self.sustained_phase == "loop":
                raw = int((now - self.started_at) / loop_fd)
                idx = loop_start + (raw % span)
                if self._exit_requested:
                    # 锁定当前这一圈的结束边界，既绝不在循环中段突兀瞬移，又避免偶发掉帧跳过 loop_end
                    if self._exit_target_raw is None:
                        cur_lap = raw // span
                        self._exit_target_raw = (cur_lap + 1) * span - 2
                    if raw >= self._exit_target_raw or idx >= loop_end - 2:
                        self.sustained_phase = "exit"
                        self._exit_target_raw = None
                        self._exit_start_ts = now
                        self._exit_start_frame = loop_end
                        return loop_end, False
                return idx, False

            if self.sustained_phase == "exit":
                step = int((now - self._exit_start_ts) / clip.frame_duration)
                idx = self._exit_start_frame + step
                if idx >= total - 1:
                    return total - 1, True
                return idx, False

        raw_idx = int((now - self.started_at) / clip.frame_duration)
        if self.loop:
            return raw_idx % total, False
        if raw_idx >= total - 1:
            return total - 1, True
        return raw_idx, False

    def tick(self) -> bool:
        """推进时序；返回动作是否刚刚自然播完。"""
        now = time.perf_counter()
        if self._prev_snapshot is not None and (now - self._transition_start) >= self._active_transition_sec:
            self._prev_snapshot = None

        if self.finished:
            return False

        clip = self.library.get_clip(self.action_id)
        if clip is not None:
            _, ended = self._current_clip_frame_index(clip, now)
            if ended:
                if self._pending_next is not None:
                    nxt, nloop, ndur = self._pending_next
                    self._pending_next = None
                    self.play(nxt, loop=nloop, duration_sec=ndur, smooth=True)
                    return False
                self.finished = True
                return True
            return False

        if not self.loop and self.elapsed() >= self.duration_sec:
            self.finished = True
            return True
        return False

    def render(self, painter: QPainter, size: int) -> None:
        self._last_render_size = size
        dev = painter.device()
        dpr = float(dev.devicePixelRatioF()) if dev is not None and hasattr(dev, "devicePixelRatioF") else 1.0
        self._last_dpr = max(1.0, min(3.0, dpr))

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        now = time.perf_counter()
        if self._prev_snapshot is not None and self._active_transition_sec > 0.0:
            p = min(1.0, (now - self._transition_start) / self._active_transition_sec)
            if p < 1.0:
                w = p * p * (3.0 - 2.0 * p)
                # 严格线性预乘插值 (1-w)*A + w*B（DestinationIn 缩放权重 + opacity=1.0 Plus 叠加）：
                # 重叠区保持 100% 实心(alpha=255)，彻底消除中段发虚变透明鬼影！
                px = max(64, int(round(size * self._last_dpr)))
                if self._blend_buf_a is None or self._blend_buf_a.width() != px or self._blend_buf_a.height() != px:
                    self._blend_buf_a = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
                    self._blend_buf_b = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
                assert self._blend_buf_b is not None
                self._blend_buf_a.setDevicePixelRatio(self._last_dpr)
                self._blend_buf_b.setDevicePixelRatio(self._last_dpr)
                self._blend_buf_a.fill(Qt.GlobalColor.transparent)
                self._blend_buf_b.fill(Qt.GlobalColor.transparent)

                alpha_a = max(0, min(255, int(round((1.0 - w) * 255.0))))
                alpha_b = max(0, min(255, int(round(w * 255.0))))

                pa = QPainter(self._blend_buf_a)
                pa.setRenderHint(QPainter.RenderHint.Antialiasing)
                pa.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                pa.drawImage(QRectF(0, 0, size, size), self._prev_snapshot, QRectF(self._prev_snapshot.rect()))
                pa.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
                pa.fillRect(QRectF(0, 0, size, size), QColor(0, 0, 0, alpha_a))
                pa.end()

                pb = QPainter(self._blend_buf_b)
                pb.setRenderHint(QPainter.RenderHint.Antialiasing)
                pb.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                self._render_current_layer(pb, size, max(0.0, now - self.started_at))
                pb.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
                pb.fillRect(QRectF(0, 0, size, size), QColor(0, 0, 0, alpha_b))
                pb.end()

                pm = QPainter(self._blend_buf_a)
                pm.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
                pm.drawImage(QRectF(0, 0, size, size), self._blend_buf_b, QRectF(self._blend_buf_b.rect()))
                pm.end()

                # 叠加克制的物理衔接微动效（转身轻挤 / 拎起轻提 / 哈气俯扑 / 弹性起身）
                sx, sy, dy = 1.0, 1.0, 0.0
                bell = math.sin(p * math.pi)
                style = self._transition_style
                if style == "turn":
                    sx = 1.0 - 0.11 * bell
                    sy = 1.0 + 0.03 * bell
                elif style == "lift":
                    dy = (1.0 - w) * (size * 0.035)
                    sy = 1.0 + 0.03 * bell
                elif style == "crouch":
                    sy = 1.0 - 0.09 * bell
                    sx = 1.0 + 0.05 * bell
                    dy = size * 0.025 * bell
                elif style == "stand":
                    dy = (1.0 - w) * (size * 0.025)
                    sy = 1.0 + 0.03 * bell
                elif style == "lean":
                    sy = 1.0 - 0.025 * bell

                painter.save()
                if sx != 1.0 or sy != 1.0 or dy != 0.0:
                    painter.translate(size * 0.5, size * 0.88 + dy)
                    painter.scale(sx, sy)
                    painter.translate(-size * 0.5, -size * 0.88)
                painter.drawImage(QRectF(0, 0, size, size), self._blend_buf_a, QRectF(self._blend_buf_a.rect()))
                painter.restore()
                return
            self._prev_snapshot = None

        self._render_current_layer(painter, size, max(0.0, now - self.started_at))

    def _render_current_layer(self, painter: QPainter, size: int, t: float) -> None:
        clip = self.library.get_clip(self.action_id)
        if clip is not None:
            idx, _ = self._current_clip_frame_index(clip, time.perf_counter())
            pm = clip.frames[idx]
            if self.action_id in ("chase_left", "chase_right") and abs(self.chase_tilt_deg) > 0.15:
                painter.save()
                cx, cy = size * 0.5, size * 0.56
                painter.translate(cx, cy)
                painter.rotate(self.chase_tilt_deg)
                painter.translate(-cx, -cy)
                painter.drawPixmap(QRectF(0, 0, size, size), pm, QRectF(pm.rect()))
                painter.restore()
            else:
                painter.drawPixmap(QRectF(0, 0, size, size), pm, QRectF(pm.rect()))
            if self.action_id == "secret_hiss":
                self._draw_hiss_comic_fx(painter, size, t)
            elif self.action_id == "music_speaker" and self.sustained_phase in ("loop", None):
                self._draw_music_notes_fx(painter, size, t)
            return
        self._render_procedural(painter, size, t)

    def _render_procedural(self, painter: QPainter, size: int, t: float) -> None:
        pm = self.library.base_pixmap
        if pm.isNull():
            return

        act = self.action_id
        sx, sy = 1.0, 1.0
        dx, dy = 0.0, 0.0
        angle = 0.0

        if act == "idle_01":
            breath = math.sin(t * 2.2)
            sy = 1.0 + 0.016 * breath
            sx = 1.0 - 0.008 * breath
            dy = -1.5 * breath
        elif act == "drag_scruff":
            angle = math.sin(t * 5.2) * 7.5
            sy = 1.04
            sx = 0.94
            dy = -size * 0.03
        elif act == "landing":
            p = min(1.0, t / max(0.2, self.duration_sec))
            squash = math.exp(-p * 5.0) * math.sin(p * math.pi * 3.0)
            sy = 1.0 - 0.12 * squash
            sx = 1.0 + 0.10 * squash
            dy = size * 0.04 * abs(squash)
        elif act == "click_meow":
            hop = abs(math.sin(t * 6.0)) * math.exp(-t * 0.9)
            dy = -size * 0.08 * hop
            angle = math.sin(t * 10.0) * 4.0 * math.exp(-t * 0.7)
        elif act == "secret_hiss":
            # 隐藏小猫哈气：前身压低拱背 + 高频奶凶炸毛轻抖
            sy = 0.80 + 0.025 * math.sin(t * 28.0)
            sx = 1.14 - 0.02 * math.sin(t * 28.0)
            dy = size * 0.11
            dx = math.sin(t * 36.0) * 2.5
            angle = math.sin(t * 24.0) * 3.0
        elif act in ("work_pc", "work_think", "work_read", "work_debug", "work_reply", "work_receive"):
            bob = math.sin(t * 7.5)
            dy = bob * 2.5
            angle = math.sin(t * 3.2) * 2.2
        elif act == "complete":
            hop = abs(math.sin(t * 7.0))
            dy = -size * 0.11 * hop
            sy = 1.0 + 0.04 * hop
        elif act in ("idle_sleep_enter", "idle_sleep_loop", "idle_sleep_wake"):
            breath = math.sin(t * 1.4)
            sy = 0.86 + 0.02 * breath
            sx = 1.08 - 0.015 * breath
            dy = size * 0.10
            angle = -5.0
        elif act == "idle_scratch":
            angle = -8.0 + math.sin(t * 14.0) * 3.5
            dy = 2.0
        elif act == "idle_lick_paw":
            angle = 5.0 + math.sin(t * 6.5) * 4.0
            sy = 0.98 + 0.02 * math.sin(t * 6.5)
        elif act in ("move_walk_left", "move_walk_right", "move_run_left", "move_run_right", "chase_left", "chase_right"):
            freq = 12.0 if ("run" in act or "chase" in act) else 7.5
            step = abs(math.sin(t * freq))
            dy = -size * (0.06 if ("run" in act or "chase" in act) else 0.035) * step
            lean = -7.0 if act.endswith("left") else 7.0
            angle = lean + math.sin(t * freq) * 3.5
        elif act == "chase_pounce":
            p = min(1.0, t / max(0.3, self.duration_sec))
            arc = math.sin(p * math.pi)
            dy = -size * 0.10 * arc
            angle = math.sin(t * 16.0) * 5.0
        elif act == "edge_peek":
            peek = math.sin(t * 2.4) * size * 0.02
            dx = (size * 0.34 + peek) if self.edge_side == "right" else (-size * 0.34 - peek)
            angle = -10.0 if self.edge_side == "right" else 10.0
        elif act == "music_speaker":
            # 听歌模式兜底预览：有节奏地左右摇头 + 节拍 Q 弹轻晃（待 Phase 3 正式音箱动图就位后自动替换）
            beat = abs(math.sin(t * 5.2))
            angle = math.sin(t * 5.2) * 6.8
            sy = 1.0 - 0.032 * (1.0 - beat)
            sx = 1.0 + 0.022 * (1.0 - beat)
            dy = -size * 0.022 * beat
            dx = math.sin(t * 5.2) * (size * 0.014)
        else:
            angle = math.sin(t * 6.0) * 5.0
            dy = -abs(math.sin(t * 5.0)) * 5.0

        painter.save()
        if act == "drag_scruff":
            painter.translate(size * 0.5 + dx, size * 0.16 + dy)
            painter.rotate(angle)
            painter.scale(sx, sy)
            painter.translate(-size * 0.5, -size * 0.16)
        else:
            painter.translate(size * 0.5 + dx, size * 0.86 + dy)
            painter.rotate(angle)
            painter.scale(sx, sy)
            painter.translate(-size * 0.5, -size * 0.86)

        margin = size * 0.06
        draw_rect = QRectF(margin, margin, size - margin * 2, size - margin * 2)
        painter.drawPixmap(draw_rect, pm, QRectF(pm.rect()))
        painter.restore()
        self._draw_overlay_fx(painter, size, act, t)

    def _draw_overlay_fx(self, painter: QPainter, size: int, act: str, t: float) -> None:
        painter.save()
        if act in ("work_pc", "work_think", "work_read", "work_debug", "work_reply"):
            lw, lh = size * 0.34, size * 0.20
            lx = size * 0.33
            ly = size * 0.72 + math.sin(t * 6.0) * 1.5
            painter.setBrush(QColor("#242046"))
            painter.setPen(QPen(QColor("#DD86F7"), 2))
            painter.drawRoundedRect(QRectF(lx, ly, lw, lh), 6, 6)
            glow = 150 + int(70 * abs(math.sin(t * 4.0)))
            painter.setBrush(QColor(124, 115, 240, glow))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(lx + 4, ly + 4, lw - 8, lh - 8), 4, 4)
            self._draw_four_star(painter, lx + lw * 0.5, ly + lh * 0.5, lh * 0.28, QColor("#F0B94E"))
            for i in range(3):
                phase = (t * 1.4 + i * 0.33) % 1.0
                px = lx + lw * (0.2 + 0.3 * i) + math.sin(t * 3 + i) * 5
                py = ly - phase * size * 0.18
                alpha = int(230 * (1.0 - phase))
                c = QColor("#F0B94E") if i == 1 else QColor("#DD86F7")
                c.setAlpha(alpha)
                self._draw_four_star(painter, px, py, 4.5, c)
        elif act == "click_meow":
            font = QFont("Microsoft YaHei UI", max(10, int(size * 0.065)), QFont.Weight.Bold)
            painter.setFont(font)
            y_off = -min(18.0, t * 14.0)
            painter.setPen(QColor("#F0B94E"))
            painter.drawText(QPointF(size * 0.68, size * 0.24 + y_off), "喵~♪")
        elif act == "secret_hiss":
            self._draw_hiss_comic_fx(painter, size, t)
        elif act == "complete":
            for i in range(6):
                ang = i * math.pi / 3.0 + t * 2.5
                r = size * (0.34 + 0.06 * math.sin(t * 6.0 + i))
                px = size * 0.5 + math.cos(ang) * r
                py = size * 0.42 + math.sin(ang) * r * 0.7
                c = QColor("#F0B94E") if i % 2 == 0 else QColor("#DD86F7")
                self._draw_four_star(painter, px, py, 6.5, c)
        elif act in ("idle_sleep_loop", "idle_sleep_enter"):
            font = QFont("Segoe UI", max(9, int(size * 0.06)), QFont.Weight.Bold)
            painter.setFont(font)
            for i in range(2):
                phase = (t * 0.45 + i * 0.5) % 1.0
                c = QColor("#DD86F7")
                c.setAlpha(int(220 * (1.0 - phase)))
                painter.setPen(c)
                painter.drawText(QPointF(size * 0.66 + i * 10, size * 0.36 - phase * 26), "Zzz" if i == 0 else "z")
        elif act == "drag_scruff":
            font = QFont("Microsoft YaHei UI", max(9, int(size * 0.055)), QFont.Weight.Bold)
            painter.setFont(font)
            painter.setPen(QColor("#DD86F7"))
            painter.drawText(QPointF(size * 0.70, size * 0.22), "呜喵?!")
        elif act == "music_speaker":
            # 在猫娘右侧脚边绘制星空迷你猫耳小音箱 + 随节拍跳动的低音圈与飘浮音符
            beat = abs(math.sin(t * 5.2))
            pulse = 1.0 + 0.08 * beat
            sw, sh = size * 0.21, size * 0.23
            sx = size * 0.72
            sy = size * 0.70 - beat * size * 0.015

            painter.save()
            painter.translate(sx + sw * 0.5, sy + sh * 0.5)
            painter.scale(pulse, 1.0 / max(0.92, pulse * 0.96))
            painter.translate(-(sx + sw * 0.5), -(sy + sh * 0.5))

            ear_l = QPainterPath()
            ear_l.moveTo(sx + sw * 0.12, sy + sh * 0.08)
            ear_l.lineTo(sx + sw * 0.22, sy - sh * 0.16)
            ear_l.lineTo(sx + sw * 0.38, sy + sh * 0.04)
            ear_l.closeSubpath()
            ear_r = QPainterPath()
            ear_r.moveTo(sx + sw * 0.88, sy + sh * 0.08)
            ear_r.lineTo(sx + sw * 0.78, sy - sh * 0.16)
            ear_r.lineTo(sx + sw * 0.62, sy + sh * 0.04)
            ear_r.closeSubpath()
            painter.setBrush(QColor("#2A2452"))
            painter.setPen(QPen(QColor("#D29BFF"), max(1.4, size * 0.008)))
            painter.drawPath(ear_l)
            painter.drawPath(ear_r)

            painter.drawRoundedRect(QRectF(sx, sy, sw, sh), size * 0.032, size * 0.032)

            cx, cy = sx + sw * 0.5, sy + sh * 0.54
            r_outer = sw * (0.31 + 0.04 * beat)
            painter.setBrush(QColor("#1A1636"))
            painter.setPen(QPen(QColor("#FFD166"), max(1.4, size * 0.009)))
            painter.drawEllipse(QPointF(cx, cy), r_outer, r_outer)
            painter.setBrush(QColor("#E79BFF"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy), r_outer * 0.38, r_outer * 0.38)
            painter.restore()

            note_font = QFont("Microsoft YaHei UI", max(10, int(size * 0.068)), QFont.Weight.Bold)
            painter.setFont(note_font)
            for i, sym in enumerate(("♪", "♫")):
                phase = (t * 0.85 + i * 0.48) % 1.0
                nx = sx + sw * (0.25 + 0.45 * i) + math.sin(phase * math.pi * 2.0) * size * 0.03
                ny = sy - size * 0.04 - phase * size * 0.22
                col = QColor("#FFD166" if i == 0 else "#E79BFF")
                col.setAlpha(int(240 * math.sin(phase * math.pi)))
                painter.setPen(col)
                painter.drawText(QPointF(nx, ny), sym)
        painter.restore()

    @staticmethod
    def _draw_hiss_comic_fx(painter: QPainter, size: int, t: float) -> None:
        """绘制二次元漫画风厚白描边红字「哈! / 内个内个内个」与旁边动态声音波纹符号，矢量清晰不挡猫脸和尾巴。"""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # Q 弹入场缩放 + 微微奶凶震动 + 末尾 0.35s 柔和淡出
        if t < 0.16:
            p = t / 0.16
            pop = 0.45 + 0.65 * math.sin(p * math.pi * 0.68)
        else:
            pop = 1.0 + 0.025 * math.sin((t - 0.16) * 14.0)

        # 动作总长约 3.8s，末尾自然淡出
        if t > 3.35:
            fade = max(0.0, 1.0 - (t - 3.35) / 0.42)
            painter.setOpacity(painter.opacity() * fade)

        shake_x = math.sin(t * 34.0) * (size * 0.005)
        shake_y = math.cos(t * 29.0) * (size * 0.004)

        red_fill = QColor("#F25368")
        outline_dark = QColor("#5A2236")
        outline_white = QColor("#FFFFFF")

        # 整体放在头顶左上方空旷区域（x: 0.04~0.56, y: 0.03~0.28），避开猫耳、呆毛和翘起的尾巴
        painter.save()
        anchor_x = size * 0.30 + shake_x
        anchor_y = size * 0.155 + shake_y
        painter.translate(anchor_x, anchor_y)
        painter.rotate(-7.5)
        painter.scale(pop, pop)

        # 使用 setPixelSize 避免 Windows 高 DPI 下字号失控
        # 第一行大字「哈!」，第二行紧凑漫画字「内个内个内个」
        px_top = max(16, int(size * 0.105))
        px_sub = max(12, int(size * 0.068))

        font_top = QFont("Microsoft YaHei")
        font_top.setWeight(QFont.Weight.Black)
        font_top.setPixelSize(px_top)

        font_sub = QFont("Microsoft YaHei")
        font_sub.setWeight(QFont.Weight.Black)
        font_sub.setPixelSize(px_sub)

        path_top = QPainterPath()
        path_top.addText(0.0, 0.0, font_top, "哈!")
        br_top = path_top.boundingRect()
        top_dx = -br_top.center().x() - size * 0.035
        top_dy = -br_top.center().y() - size * 0.045
        path_top.translate(top_dx, top_dy)

        path_sub = QPainterPath()
        path_sub.addText(0.0, 0.0, font_sub, "内个内个内个")
        br_sub = path_sub.boundingRect()
        sub_dx = -br_sub.center().x()
        sub_dy = -br_sub.center().y() + size * 0.052
        path_sub.translate(sub_dx, sub_dy)

        # 1) 漫画双行字（极细深色外框 + 厚纯白贴纸描边 + 鲜亮珊瑚红内芯，按行字号等比描边保持清晰）
        for path, px in ((path_sub, px_sub), (path_top, px_top)):
            p_outer = QPen(
                outline_dark,
                max(2.2, px * 0.26),
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.strokePath(path, p_outer)
            p_white = QPen(
                outline_white,
                max(1.6, px * 0.19),
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.strokePath(path, p_white)
            painter.fillPath(path, red_fill)

        # 2) 紧贴第一行「哈!」右侧的 3 道漫画声音波纹符号 )))（带顺序外扩呼吸感）
        wave_origin_x = br_top.width() * 0.5 + top_dx + br_top.center().x() - size * 0.002
        wave_origin_y = -size * 0.048
        radii = (size * 0.032, size * 0.058, size * 0.084)
        span_angles = (52.0, 62.0, 70.0)  # 度，上下对称张开

        for i, (r, span) in enumerate(zip(radii, span_angles)):
            # 声波依次向外轻微扩散脉冲
            wave_phase = (t * 3.8 - i * 0.28) % 1.0
            r_anim = r + size * 0.008 * math.sin(wave_phase * math.pi)
            wave_alpha = 0.72 + 0.28 * math.sin(wave_phase * math.pi)

            arc_path = QPainterPath()
            rect = QRectF(wave_origin_x - r_anim, wave_origin_y - r_anim, r_anim * 2.0, r_anim * 2.0)
            arc_path.arcMoveTo(rect, -span * 0.5)
            arc_path.arcTo(rect, -span * 0.5, span)

            painter.save()
            painter.setOpacity(painter.opacity() * wave_alpha)
            painter.strokePath(
                arc_path,
                QPen(outline_dark, max(2.0, size * 0.024), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap),
            )
            painter.strokePath(
                arc_path,
                QPen(outline_white, max(1.5, size * 0.018), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap),
            )
            painter.strokePath(
                arc_path,
                QPen(red_fill, max(1.1, size * 0.010), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap),
            )
            painter.restore()

        # 3) 「哈!」左下方极简 2 道小发声短线（增强漫画喊叫动感）
        left_x = -br_top.width() * 0.5 + top_dx + br_top.center().x() - size * 0.020
        left_y = -size * 0.034
        burst_pulse = 1.0 + 0.08 * math.sin(t * 16.0)
        for deg in (-168.0, -132.0):
            rad = math.radians(deg)
            seg = QPainterPath()
            seg.moveTo(left_x + math.cos(rad) * size * 0.014 * burst_pulse, left_y + math.sin(rad) * size * 0.014 * burst_pulse)
            seg.lineTo(left_x + math.cos(rad) * size * 0.046 * burst_pulse, left_y + math.sin(rad) * size * 0.046 * burst_pulse)
            painter.strokePath(
                seg,
                QPen(outline_dark, max(1.8, size * 0.022), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap),
            )
            painter.strokePath(
                seg,
                QPen(outline_white, max(1.4, size * 0.017), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap),
            )
            painter.strokePath(
                seg,
                QPen(red_fill, max(1.0, size * 0.009), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap),
            )

        painter.restore()
        painter.restore()

    @staticmethod
    def _build_music_note_path(kind: str, r: float) -> QPainterPath:
        """构建纯几何高清矢量音符路径（single=♪ / beamed=♫ / double=♬），不依赖系统字体字形。"""
        from PySide6.QtGui import QPainterPathStroker, QTransform

        path = QPainterPath()

        def add_head(cx: float, cy: float) -> None:
            head = QPainterPath()
            head.addEllipse(QRectF(-r * 0.34, -r * 0.24, r * 0.68, r * 0.48))
            t = QTransform()
            t.translate(cx, cy)
            t.rotate(-24.0)
            path.addPath(t.map(head))

        stroker = QPainterPathStroker()
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

        if kind == "single":
            # 经典灵动八分音符 ♪
            add_head(-r * 0.16, r * 0.40)
            stem = QPainterPath()
            stem.moveTo(r * 0.12, r * 0.34)
            stem.lineTo(r * 0.12, -r * 0.56)
            stem.cubicTo(r * 0.52, -r * 0.44, r * 0.66, -r * 0.12, r * 0.38, r * 0.08)
            stroker.setWidth(max(1.8, r * 0.17))
            path.addPath(stroker.createStroke(stem))
        else:
            # 双音符连梁 ♫ / 双连梁 ♬
            lx, ly = -r * 0.44, r * 0.44
            rx, ry = r * 0.38, r * 0.28
            add_head(lx, ly)
            add_head(rx, ry)

            stems = QPainterPath()
            stems.moveTo(lx + r * 0.24, ly - r * 0.06)
            stems.lineTo(lx + r * 0.24, -r * 0.44)
            stems.moveTo(rx + r * 0.24, ry - r * 0.06)
            stems.lineTo(rx + r * 0.24, -r * 0.60)
            stroker.setWidth(max(1.6, r * 0.145))
            path.addPath(stroker.createStroke(stems))

            beam = QPainterPath()
            beam.moveTo(lx + r * 0.22, -r * 0.44)
            beam.lineTo(rx + r * 0.26, -r * 0.60)
            stroker.setWidth(max(2.2, r * 0.20))
            path.addPath(stroker.createStroke(beam))

            if kind == "double":
                beam2 = QPainterPath()
                beam2.moveTo(lx + r * 0.22, -r * 0.18)
                beam2.lineTo(rx + r * 0.26, -r * 0.34)
                stroker.setWidth(max(1.8, r * 0.16))
                path.addPath(stroker.createStroke(beam2))

        return path.simplified()

    @staticmethod
    def _draw_music_notes_fx(painter: QPainter, size: int, t: float) -> None:
        """唱歌期间在猫娘左右两侧间歇飘出纯矢量二次元音乐符号（♪ / ♫ / ♬），带白描边与柔和淡入淡出，绝不挡脸。"""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 4 组错开周期的间歇音符槽（左侧音箱上方 & 右侧话筒/耳侧），每次仅 1~2 枚自然飘出，清透不杂乱
        # (kind, anchor_x_ratio, anchor_y_ratio, period_sec, active_sec, phase_offset, drift_dir, color_hex, scale_mul)
        slots = (
            ("single", 0.16, 0.56, 3.10, 1.55, 0.15, -1.0, "#FFD166", 1.00),
            ("beamed", 0.83, 0.38, 3.55, 1.65, 1.25, +1.0, "#F087F5", 1.05),
            ("single", 0.19, 0.34, 4.10, 1.55, 2.35, -0.7, "#A594FF", 0.94),
            ("double", 0.84, 0.58, 3.85, 1.60, 0.55, +0.8, "#FF8FAB", 0.98),
        )

        outline_dark = QColor("#4A255E")
        outline_white = QColor("#FFFFFF")
        base_r = max(8.5, size * 0.048)

        for kind, ax_r, ay_r, period, active_dur, offset, drift_dir, col_hex, smul in slots:
            local = (t + offset) % period
            if local > active_dur:
                continue
            p = local / active_dur  # 0.0 -> 1.0

            # 柔和弹入 + 末尾自然淡出
            if p < 0.18:
                alpha = p / 0.18
                pop = 0.55 + 0.50 * math.sin((p / 0.18) * math.pi * 0.65)
            elif p > 0.72:
                alpha = max(0.0, (1.0 - p) / 0.28)
                pop = 1.0 + 0.04 * (p - 0.72)
            else:
                alpha = 1.0
                pop = 1.0 + 0.05 * math.sin(p * math.pi * 3.0)

            rise_y = -p * (size * 0.19)
            sway_x = math.sin(p * math.pi * 2.2) * (size * 0.020) + drift_dir * p * (size * 0.028)
            tilt = math.sin(p * math.pi * 2.0) * 11.0 * drift_dir

            cx = size * ax_r + sway_x
            cy = size * ay_r + rise_y

            r = base_r * smul
            path = PetAnimator._build_music_note_path(kind, r)

            painter.save()
            painter.setOpacity(painter.opacity() * alpha * 0.96)
            painter.translate(cx, cy)
            painter.rotate(tilt)
            painter.scale(pop, pop)

            painter.strokePath(
                path,
                QPen(outline_dark, max(2.4, r * 0.34), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin),
            )
            painter.strokePath(
                path,
                QPen(outline_white, max(1.6, r * 0.22), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin),
            )
            painter.fillPath(path, QColor(col_hex))

            # 偶发伴随一颗极小的星光闪点
            if 0.18 < p < 0.78:
                star_r = max(2.4, size * 0.015) * math.sin(((p - 0.18) / 0.60) * math.pi)
                PetAnimator._draw_four_star(painter, r * 0.95 * drift_dir, -r * 0.72, star_r, QColor("#FFF3B0"))

            painter.restore()

        painter.restore()

    @staticmethod
    def _draw_four_star(painter: QPainter, cx: float, cy: float, r: float, color: QColor) -> None:
        inner = r * 0.32
        path = QPainterPath()
        pts = [
            (cx, cy - r),
            (cx + inner, cy - inner),
            (cx + r, cy),
            (cx + inner, cy + inner),
            (cx, cy + r),
            (cx - inner, cy + inner),
            (cx - r, cy),
            (cx - inner, cy - inner),
        ]
        path.moveTo(pts[0][0], pts[0][1])
        for x, y in pts[1:]:
            path.lineTo(x, y)
        path.closeSubpath()
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(path)
