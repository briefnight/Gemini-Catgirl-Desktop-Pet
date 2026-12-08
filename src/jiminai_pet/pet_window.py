"""基米奈猫娘桌宠本体窗口：透明无边框、拎后脖颈拖拽、喵喵叫、贴边探头、全屏让位与猫咪闲置行为池。"""
from __future__ import annotations

import math
import os
import random
import time

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QFont, QPainter
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from .animation import AnimationLibrary, PetAnimator
from .audio import AudioManager
from .config import AppConfig
from .monitors import MonitorSnapshot
from .music_monitor import MusicSnapshot
from .theme import get_palette
from .win_system import is_foreground_fullscreen


class PetWindow(QWidget):
    openConsoleRequested = Signal(str)
    toggleCardRequested = Signal()
    screenshotRequested = Signal()
    quitRequested = Signal()
    moved = Signal(int, int)
    fullscreenVisibilityChanged = Signal(bool, bool)  # (pet_visible, card_visible)

    def __init__(
        self,
        config: AppConfig,
        library: AnimationLibrary,
        audio: AudioManager,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | (Qt.WindowType.WindowStaysOnTopHint if config.always_on_top else Qt.WindowType.Widget),
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        self.config = config
        self.library = library
        self.audio = audio
        self._size = max(100, min(480, int(config.pet_size)))
        self.setFixedSize(self._size, self._size)
        self.library.set_render_target(self._size, self.devicePixelRatioF())
        self.animator = PetAnimator(library)
        self.animator.play("idle_01", loop=True)

        # 交互状态
        self._press_global: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._dragging = False
        self._docked_side: str | None = None  # None | "left" | "right"
        self._sleeping = False
        self._working = False
        self._music_playing = False
        self._manual_hidden = False
        self._manual_action_active = False  # 用户手动触发的动作优先级高于后台工作态 work_pc 与听歌态

        # 自主移动 / 追光标状态
        self._move_mode: str | None = None  # None | "wander" | "chase"
        self._move_target: QPoint | None = None
        self._move_speed: float = 120.0  # px/s
        self._last_frame_ts: float = time.perf_counter()
        self._last_habit_ts: float = time.monotonic()

        # 头顶短暂气泡文案（例如喵喵叫、完成提示）
        self._speech_text: str = ""
        self._speech_until: float = 0.0

        # 主动画与移动计时器（16ms ≈ 60fps，配合 perf_counter 精准帧时钟）
        self._tick_timer = QTimer(self)
        self._tick_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._tick_timer.setInterval(16)
        self._tick_timer.timeout.connect(self._on_tick)
        self._tick_timer.start()

        # 猫咪闲置行为触发检查计时器
        self._habit_timer = QTimer(self)
        self._habit_timer.setInterval(1500)
        self._habit_timer.timeout.connect(self._maybe_trigger_idle_habit)
        self._habit_timer.start()

        # 全屏游戏/视频让位检测（可选项）
        self._fs_hidden_pet = False
        self._fs_timer = QTimer(self)
        self._fs_timer.setInterval(1500)
        self._fs_timer.timeout.connect(self._check_fullscreen)
        self._fs_timer.start()

        self._restore_initial_position()

    def _screen_avail(self) -> QRect:
        screen = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0, 0, 1920, 1040)

    def _restore_initial_position(self) -> None:
        avail = self._screen_avail()
        if self.config.pet_x is not None and self.config.pet_y is not None:
            x = max(avail.left(), min(avail.right() - self._size, self.config.pet_x))
            y = max(avail.top(), min(avail.bottom() - self._size, self.config.pet_y))
            self.move(x, y)
        else:
            self.move(avail.right() - self._size - 48, avail.bottom() - self._size - 32)

    def set_pet_size(self, new_size: int, persist: bool = True, show_tip: bool = False) -> None:
        clamped = max(100, min(480, int(new_size)))
        if clamped == self._size:
            return
        # 以猫娘底部中心为锚点缩放，避免脚底乱跑
        old_cx = self.x() + self._size // 2
        old_bottom = self.y() + self._size
        self._size = clamped
        self.setFixedSize(self._size, self._size)
        self.library.set_render_target(self._size, self.devicePixelRatioF())
        avail = self._screen_avail()
        nx = max(avail.left(), min(avail.right() - self._size, old_cx - self._size // 2))
        ny = max(avail.top(), min(avail.bottom() - self._size, old_bottom - self._size))
        self.move(nx, ny)
        self.config.pet_size = clamped
        self.config.pet_x = nx
        self.config.pet_y = ny
        if persist:
            self.config.save()
        if show_tip:
            self.say(f"尺寸：{clamped}px", 1.4)
        self.moved.emit(nx, ny)

    def apply_config(self, cfg: AppConfig) -> None:
        self.config = cfg
        self.set_pet_size(cfg.pet_size, persist=False, show_tip=False)

        want_top = bool(cfg.always_on_top)
        has_top = bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        if want_top != has_top:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, want_top)
            if not self._manual_hidden and not self._fs_hidden_pet:
                self.show()

        if not cfg.enable_edge_dock and self._docked_side:
            self._undock_from_edge()
        if not cfg.enable_chase_cursor and self._move_mode == "chase":
            self._stop_movement()

        self._check_fullscreen()

    def say(self, text: str, seconds: float = 2.8) -> None:
        self._speech_text = text
        self._speech_until = time.monotonic() + seconds
        self.update()

    def trigger_meow(self, *, allow_hiss: bool = True) -> None:
        if allow_hiss and self._roll_hidden_hiss():
            self.trigger_hiss(from_drag=False)
            return
        self._manual_action_active = True
        self._wake_if_sleeping()
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        self.animator.play("click_meow", loop=False, duration_sec=2.6)
        self.audio.play("click_meow")
        lines = [
            f"喵~ 呼噜噜…{self.config.user_title}摸头好舒服喵♡",
            "咪呜~♪ 再多摸一会儿嘛~",
            "喵呜♡ 最喜欢被摸头了喵~",
        ]
        self.say(random.choice(lines), 2.8)

    def trigger_pet_head(self, *, allow_hiss: bool = True) -> None:
        if allow_hiss and self._roll_hidden_hiss():
            self.trigger_hiss(from_drag=False)
            return
        self._manual_action_active = True
        self._wake_if_sleeping()
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        self.animator.play("click_pet", loop=False, duration_sec=3.0)
        self.audio.play("click_pet")
        self.say("呼噜噜~ 好舒服喵♡", 2.8)

    def trigger_hiss(self, from_drag: bool = False) -> None:
        """触发隐藏彩蛋动作：小猫奶凶哈气（自带漫画「哈! / 内个内个内个」与发声符号特效，不弹文字框遮挡画面）。"""
        self._manual_action_active = True
        self._wake_if_sleeping()
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        self._speech_text = ""
        self._speech_until = 0.0
        self.animator.play("secret_hiss", loop=False, duration_sec=3.8)
        self.audio.play("secret_hiss")

    def _roll_hidden_hiss(self) -> bool:
        chance = max(0, min(100, int(getattr(self.config, "hiss_trigger_chance", 12))))
        return chance > 0 and random.random() * 100.0 < chance

    def _default_resting_action(self) -> str:
        """按优先级决定当前默认停留态：工作态 > 本地听歌态 > 待机。"""
        if self._working:
            return "work_pc"
        if self._music_playing:
            return "music_speaker"
        return "idle_01"

    def apply_music_snapshot(self, music_snap: MusicSnapshot) -> None:
        """同步本地后台音乐播放状态：工作时保持敲电脑，空闲听歌时拿出小音箱有节奏摇头。"""
        if music_snap.is_playing:
            self._music_playing = True
            if (
                self._manual_action_active
                or self._working
                or self._dragging
                or self._docked_side
                or self._move_mode
                or self._sleeping
            ):
                return
            if self.animator.action_id in ("idle_01", "idle_lick_paw", "idle_nod_off", "idle_cardboard_box"):
                self.animator.play("music_speaker", loop=True)
        else:
            if self._music_playing:
                self._music_playing = False
                if (
                    not self._manual_action_active
                    and not self._working
                    and not self._dragging
                    and not self._docked_side
                    and self.animator.action_id == "music_speaker"
                ):
                    self.animator.request_exit(next_action="idle_01", next_loop=True)

    def apply_monitor_snapshot(self, snapshot: MonitorSnapshot) -> None:
        if snapshot.newly_completed:
            self._working = False
            if not self._manual_action_active and not self._dragging and not self._docked_side:
                self._sleeping = False
                self._stop_movement()
                nxt = self._default_resting_action()
                # 若当前是三段式用电脑工作动画，直接播后半段合电脑并丝滑切到听歌或待机
                if self.animator.sustained_phase in ("enter", "loop"):
                    self.animator.request_exit(next_action=nxt, next_loop=True)
                elif self.animator.action_id != nxt:
                    self.animator.play(nxt, loop=True)
            self.audio.play("task_complete")
            self.say("任务完成了喵", 4.5)
            return

        if snapshot.is_working:
            was_working = self._working
            self._working = True
            if not was_working:
                self.audio.play("task_start")
            # 用户手动触发的动作（右键点播/摸头/拖动/贴边/纸箱等）优先级严格高于后台工作态 work_pc，绝不半路打断
            if self._manual_action_active or self._dragging or self._docked_side:
                return
            waking = self._wake_if_sleeping()
            self._stop_movement()
            interactive_busy = (
                not self.animator.finished
                and self.animator.action_id
                in ("secret_hiss", "click_meow", "click_pet", "landing", "idle_sleep_wake")
            )
            if not waking and not interactive_busy:
                # 优先展示“用电脑工作的动作”，若细分动作素材存在也可精准映射
                target_act = "work_pc"
                act_map = {
                    "thinking": "work_think",
                    "read": "work_read",
                    "debug": "work_debug",
                    "reply": "work_reply",
                    "code": "work_pc",
                }
                preferred = act_map.get(snapshot.primary_activity, "work_pc")
                if self.library.has_clip(preferred):
                    target_act = preferred
                if self.animator.action_id != target_act:
                    self.animator.play(target_act, loop=True)
        else:
            if self._working:
                self._working = False
                if (
                    not self._manual_action_active
                    and not self._dragging
                    and not self._docked_side
                    and self.animator.action_id.startswith("work_")
                ):
                    self.animator.request_exit(next_action=self._default_resting_action(), next_loop=True)

    # ---------- 猫咪闲置行为池（概率触发） ----------
    def _maybe_trigger_idle_habit(self) -> None:
        if (
            self._dragging
            or self._working
            or self._music_playing
            or self._docked_side
            or self._move_mode
            or self._fs_hidden_pet
            or self._manual_hidden
        ):
            return
        if self._sleeping:
            return
        if self.animator.action_id != "idle_01":
            return

        now = time.monotonic()
        interval = max(6, int(self.config.idle_interval_sec))
        if now - self._last_habit_ts < interval:
            return
        self._last_habit_ts = now

        w = self.config.idle_weights
        raw_choices: list[tuple[str, int, bool]] = [
            ("sleep", max(0, int(w.sleep)), self.library.has_clip("idle_sleep_loop")),
            ("scratch", max(0, int(w.scratch)), self.library.has_clip("idle_scratch")),
            ("lick_paw", max(0, int(w.lick_paw)), self.library.has_clip("idle_lick_paw")),
            ("nod_off", max(10, int(w.sleep * 0.7)), self.library.has_clip("idle_nod_off")),
            ("eat_fish", max(12, int(w.lick_paw * 0.9)), self.library.has_clip("idle_eat_fish")),
            ("cardboard_box", max(12, int(w.sleep * 0.8)), self.library.has_clip("idle_cardboard_box")),
            (
                "wander",
                max(0, int(w.wander)),
                any(
                    self.library.has_clip(k)
                    for k in ("move_walk_left", "move_walk_right", "move_run_left", "move_run_right")
                ),
            ),
            (
                "chase_cursor",
                max(0, int(w.chase_cursor)) if self.config.enable_chase_cursor else 0,
                self.library.has_clip("chase_left") or self.library.has_clip("chase_right"),
            ),
        ]
        # 优先仅从已编译真实动作素材的闲置行为里随机，避免跳过未做的动作时误播生硬的程序兜底摇晃
        real_choices = [(name, wt) for name, wt, has_real in raw_choices if wt > 0 and has_real]
        choices = real_choices if real_choices else [(name, wt) for name, wt, _ in raw_choices if wt > 0]
        total_weight = sum(weight for _, weight in choices)
        if total_weight <= 0:
            return

        r = random.uniform(0, total_weight)
        acc = 0.0
        picked = "scratch"
        for name, weight in choices:
            acc += weight
            if r <= acc:
                picked = name
                break

        if picked == "sleep":
            self._enter_sleep()
        elif picked == "scratch":
            self.animator.play("idle_scratch", loop=False, duration_sec=3.6)
        elif picked == "lick_paw":
            self.animator.play("idle_lick_paw", loop=False, duration_sec=3.6)
        elif picked == "nod_off":
            self.trigger_nod_off()
        elif picked == "eat_fish":
            self.trigger_eat_fish(show_tip=False)
        elif picked == "cardboard_box":
            self.trigger_cardboard_box(loop=False, show_tip=False)
        elif picked == "wander":
            self._start_wander()
        elif picked == "chase_cursor":
            self._start_chase_cursor()

    def trigger_nod_off(self, manual: bool = False) -> None:
        if manual:
            self._manual_action_active = True
        self._sleeping = False
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        self.animator.play("idle_nod_off", loop=False, duration_sec=7.25)

    def trigger_lick_paw(self, manual: bool = False) -> None:
        if manual:
            self._manual_action_active = True
        self._sleeping = False
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        self.animator.play("idle_lick_paw", loop=False, duration_sec=6.1)

    def trigger_eat_fish(self, show_tip: bool = True, manual: bool = False) -> None:
        """吃小鱼干：若存在 enter/exit 过渡动作则自动三段无缝衔接（拿出 → 开心吃 → 吃完收手）。"""
        if manual:
            self._manual_action_active = True
        self._sleeping = False
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        if show_tip:
            self.say("啊呜~ 小鱼干酥脆好吃喵🐟", 2.6)
        if self.library.has_clip("idle_eat_fish_enter"):
            self.animator.play("idle_eat_fish_enter", loop=False, duration_sec=4.0)
        else:
            self.animator.play("idle_eat_fish", loop=False, duration_sec=8.0)

    def trigger_cardboard_box(self, loop: bool = True, show_tip: bool = True, manual: bool = False) -> None:
        """钻纸箱发呆：手动点播时持续待在箱子里（点击/拖动/手动切工作才会出来），闲置随机则播完一轮回到站立。"""
        if manual:
            self._manual_action_active = True
        self._sleeping = False
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        if show_tip:
            self.say("纸箱里好暖和喵📦", 2.4)
        self.animator.play("idle_cardboard_box", loop=loop, duration_sec=10.0)

    def trigger_music_speaker(self, manual: bool = True) -> None:
        if manual:
            self._manual_action_active = True
        self._sleeping = False
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        self.animator.play("music_speaker", loop=True)

    def _manual_play_work(self) -> None:
        self._manual_action_active = False
        self._sleeping = False
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        self.animator.play("work_pc", loop=True)

    def _enter_sleep(self, manual: bool = False) -> None:
        if manual:
            self._manual_action_active = True
        self._stop_movement()
        if self._docked_side:
            self._undock_from_edge()
        self._sleeping = True
        if self.library.has_clip("idle_sleep_enter"):
            self.animator.play("idle_sleep_enter", loop=False, duration_sec=3.2)
        else:
            self.animator.play("idle_sleep_loop", loop=True)

    def _wake_if_sleeping(self) -> bool:
        """若正在睡觉则唤醒；返回是否进入了 idle_sleep_wake 过渡动画。"""
        if not self._sleeping:
            return False
        self._sleeping = False
        # 仅在已经趴稳熟睡(idle_sleep_loop)时播伸懒腰醒来；若还在半路趴下则柔和回待机
        if self.animator.action_id == "idle_sleep_loop" and self.library.has_clip("idle_sleep_wake"):
            self.animator.play("idle_sleep_wake", loop=False, duration_sec=4.6)
            return True
        self.animator.play("idle_01", loop=True)
        return False

    def _start_wander(self, force_fast: bool | None = None, manual: bool = False) -> None:
        if manual:
            self._manual_action_active = True
        self._sleeping = False
        self._docked_side = None
        avail = self._screen_avail()
        min_x = avail.left() + 24
        max_x = max(min_x + 10, avail.right() - self._size - 24)
        min_y = avail.top() + 80
        max_y = max(min_y + 10, avail.bottom() - self._size - 24)

        cur_x, cur_y = self.x(), self.y()
        left_room = max(0, cur_x - min_x)
        right_room = max(0, max_x - cur_x)

        # 智能选左右方向：靠边时朝宽敞侧走，中间时随机左右
        if left_room < 140 and right_room >= 140:
            going_left = False
        elif right_room < 140 and left_room >= 140:
            going_left = True
        else:
            going_left = random.random() < 0.5

        max_dx = left_room if going_left else right_room
        # 挂机移动距离真正随机：短则溜达几步（~70px），长则横跨大半屏幕（最多至该方向可用空间的 92%）
        span_lo = min(max_dx, 70)
        span_hi = max(span_lo, int(max_dx * 0.92))
        dx_mag = random.randint(span_lo, span_hi) if span_hi > span_lo else max_dx
        tx = max(min_x, min(max_x, cur_x - dx_mag if going_left else cur_x + dx_mag))

        # 45% 纯水平移动，55% 小幅度斜向移动（左上 / 左下 / 右上 / 右下，倾角约 8°~15°，幅度随距离自然缩放）
        if random.random() < 0.45 or dx_mag < 70:
            dy = 0
        else:
            slope = random.uniform(0.14, 0.28)
            dy_mag = min(180, max(20, int(round(dx_mag * slope))))
            up_room = max(0, cur_y - min_y)
            down_room = max(0, max_y - cur_y)
            if up_room < 35 and down_room >= 35:
                going_up = False
            elif down_room < 35 and up_room >= 35:
                going_up = True
            else:
                going_up = random.random() < 0.5
            dy = -dy_mag if going_up else dy_mag

        ty = max(min_y, min(max_y, cur_y + dy))
        self._move_mode = "wander"
        self._move_target = QPoint(tx, ty)
        self._pos_fx = float(cur_x)
        self._pos_fy = float(cur_y)

        walk_act = "move_walk_left" if going_left else "move_walk_right"
        run_act = "move_run_left" if going_left else "move_run_right"
        has_walk = self.library.has_clip(walk_act)
        has_run = self.library.has_clip(run_act)
        if force_fast is not None:
            fast = bool(force_fast)
        elif has_walk and has_run:
            fast = random.random() < 0.35
        elif has_run:
            fast = True
        else:
            fast = False
        self._move_speed = 165.0 if fast else 90.0
        act = run_act if fast else walk_act
        self.animator.play(act, loop=True)

    def _start_chase_cursor(self, manual: bool = False) -> None:
        if manual:
            self._manual_action_active = True
        self._sleeping = False
        self._docked_side = None
        self._move_mode = "chase"
        self._move_speed = 215.0
        self._pos_fx = float(self.x())
        self._pos_fy = float(self.y())
        self._chase_deadline = time.monotonic() + 7.0
        cursor = QCursor.pos()
        going_left = cursor.x() < self.geometry().center().x()
        self.animator.play("chase_left" if going_left else "chase_right", loop=True)
        self.say("盯上鼠标啦喵！", 1.8)

    def _stop_movement(self) -> None:
        self._move_mode = None
        self._move_target = None
        self.animator.chase_tilt_deg = 0.0

    # ---------- 贴边探头收纳（带顺滑缓动滑入/滑出） ----------
    def _start_window_slide(self, target_x: int, target_y: int, duration_sec: float = 0.22) -> None:
        self._slide_state = (self.x(), self.y(), int(target_x), int(target_y), time.perf_counter(), max(0.05, duration_sec))

    def _dock_to_edge(self, side: str) -> None:
        avail = self._screen_avail()
        self._sleeping = False
        self._stop_movement()
        # 真实 edge_peek 素材右缘已严丝合缝贴紧画布右边界(x=size)，优先贴右侧屏边实现无缝扒边探头
        if self.library.has_clip("edge_peek"):
            self._docked_side = "right"
            self.animator.edge_side = "right"
            y = max(avail.top() + 20, min(avail.bottom() - self._size - 20, self.y()))
            x = avail.right() - self._size + 1
        else:
            self._docked_side = side
            self.animator.edge_side = side
            y = max(avail.top() + 20, min(avail.bottom() - self._size - 20, self.y()))
            x = avail.right() - int(self._size * 0.56) if side == "right" else avail.left() - int(self._size * 0.44)
        self.animator.play("edge_peek", loop=True)
        self._start_window_slide(x, y, duration_sec=0.22)
        self.say("贴边暗中观察喵~", 2.0)

    def _undock_from_edge(self) -> None:
        avail = self._screen_avail()
        side = self._docked_side
        self._docked_side = None
        nx = avail.right() - self._size - 28 if side == "right" else avail.left() + 28
        self.animator.play("idle_01", loop=True)
        self._start_window_slide(nx, self.y(), duration_sec=0.22)

    # ---------- 全屏检测（可选项） ----------
    def _check_fullscreen(self) -> None:
        mode = self.config.fullscreen_mode
        if mode == "off" or self._manual_hidden:
            if self._fs_hidden_pet:
                self._fs_hidden_pet = False
                self.show()
                self.fullscreenVisibilityChanged.emit(True, True)
            return

        fs, _ = is_foreground_fullscreen({os.getpid()})
        if fs:
            if mode == "hide_all":
                if not self._fs_hidden_pet:
                    self._fs_hidden_pet = True
                    self.hide()
                    self.fullscreenVisibilityChanged.emit(False, False)
            elif mode == "card_only":
                if self._fs_hidden_pet:
                    self._fs_hidden_pet = False
                    self.show()
                self.fullscreenVisibilityChanged.emit(True, False)
        else:
            if self._fs_hidden_pet:
                self._fs_hidden_pet = False
                self.show()
            self.fullscreenVisibilityChanged.emit(True, True)

    # ---------- 主帧循环 ----------
    def _on_tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.1, max(0.001, now - self._last_frame_ts))
        self._last_frame_ts = now

        slide = getattr(self, "_slide_state", None)
        if slide is not None and not self._dragging:
            sx, sy, ex, ey, st, dur = slide
            p = min(1.0, (now - st) / dur)
            ease = 1.0 - (1.0 - p) ** 3  # cubic ease-out
            nx = int(round(sx + (ex - sx) * ease))
            ny = int(round(sy + (ey - sy) * ease))
            if nx != self.x() or ny != self.y():
                self.move(nx, ny)
                self.moved.emit(nx, ny)
            if p >= 1.0:
                self._slide_state = None
        elif self._dragging:
            self._slide_state = None

        if self._move_mode and not self._dragging and not self._docked_side:
            self._step_movement(dt)

        just_finished = self.animator.tick()
        if just_finished:
            if self.animator.action_id == "idle_sleep_enter" and self._sleeping:
                self.animator.play("idle_sleep_loop", loop=True)
            elif self.animator.action_id == "idle_eat_fish_enter":
                self.animator.play("idle_eat_fish", loop=False, duration_sec=8.0)
            elif self.animator.action_id == "idle_eat_fish" and self.library.has_clip("idle_eat_fish_exit"):
                self.animator.play("idle_eat_fish_exit", loop=False, duration_sec=4.0)
            else:
                # 手动单次动作播完后自动释放高优先级锁，按优先级平滑回到工作态 / 听歌态 / 待机
                self._manual_action_active = False
                if not self._dragging and not self._docked_side:
                    self.animator.play(self._default_resting_action(), loop=True)
                    self._last_habit_ts = time.monotonic()

        self.update()

    def _step_movement(self, dt: float) -> None:
        avail = self._screen_avail()
        if self._move_mode == "chase":
            if time.monotonic() >= getattr(self, "_chase_deadline", 0.0):
                self._stop_movement()
                self._manual_action_active = False
                self.animator.play(self._default_resting_action(), loop=True)
                return
            cur = QCursor.pos()
            center_x = self.geometry().center().x()
            # 左右切换加 20px 防抖死区，鼠标停在头顶正上方时不鬼畜反复翻面
            cur_dir = self.animator.action_id
            if cur_dir not in ("chase_left", "chase_right"):
                desired = "chase_left" if cur.x() < center_x else "chase_right"
            elif cur.x() < center_x - 20:
                desired = "chase_left"
            elif cur.x() > center_x + 20:
                desired = "chase_right"
            else:
                desired = cur_dir

            if self.animator.action_id != desired:
                self.animator.play(desired, loop=True)

            # 对齐视线与伸手高度：让鼠标正好落在她微仰的视线和指尖正前方（绝不遮挡点击）
            going_left = desired == "chase_left"
            offset_x = self._size * 0.46 if going_left else -self._size * 0.46
            tx = int(cur.x() + offset_x - self._size * 0.5)
            ty = int(cur.y() - self._size * 0.28)
            tx = max(avail.left(), min(avail.right() - self._size, tx))
            ty = max(avail.top(), min(avail.bottom() - self._size, ty))
            target = QPoint(tx, ty)

            # 按鼠标相对眼睛的仰俯角，叠加平滑微倾角（约 ±11°），让视线和伸出的小手实时跟着鼠标上下指
            eye_x = self.x() + self._size * (0.42 if going_left else 0.58)
            eye_y = self.y() + self._size * 0.40
            horiz = max(24.0, (eye_x - cur.x()) if going_left else (cur.x() - eye_x))
            aim_deg = math.degrees(math.atan2(cur.y() - eye_y, horiz))
            # 追逐动画本身自带约 -18°（微微仰头）视线角度
            rel_deg = aim_deg - (-18.0)
            target_tilt = max(-11.0, min(12.0, -rel_deg if going_left else rel_deg))
            self.animator.chase_tilt_deg += (target_tilt - self.animator.chase_tilt_deg) * min(1.0, dt * 10.0)
        else:
            self.animator.chase_tilt_deg = 0.0
            target = self._move_target
            if target is None:
                self._stop_movement()
                return

        cur_fx = getattr(self, "_pos_fx", float(self.x()))
        cur_fy = getattr(self, "_pos_fy", float(self.y()))
        dx = float(target.x()) - cur_fx
        dy = float(target.y()) - cur_fy
        dist = math.hypot(dx, dy)
        step = self._move_speed * dt
        if dist <= max(8.0, step):
            self._pos_fx = float(target.x())
            self._pos_fy = float(target.y())
            self.move(target.x(), target.y())
            self.moved.emit(self.x(), self.y())
            was_chase = self._move_mode == "chase"
            self._stop_movement()
            if was_chase:
                if self.library.has_clip("chase_pounce"):
                    self.animator.play("chase_pounce", loop=False, duration_sec=2.4)
                else:
                    self._manual_action_active = False
                    self.animator.play(self._default_resting_action(), loop=True)
                self.say("抓到你啦喵~🐾", 2.0)
            else:
                self._manual_action_active = False
                self.animator.play(self._default_resting_action(), loop=True)
            self._last_habit_ts = time.monotonic()
            return

        # 浮点亚像素累加，确保 60fps 慢速微斜走动时 Y 轴平滑移动不丢失小数步长
        self._pos_fx = cur_fx + (dx / dist) * step
        self._pos_fy = cur_fy + (dy / dist) * step
        nx = round(self._pos_fx)
        ny = round(self._pos_fy)
        if nx != self.x() or ny != self.y():
            self.move(nx, ny)
            self.moved.emit(nx, ny)

    # ---------- 绘制与鼠标交互 ----------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.animator.render(painter, self._size)

        if self._speech_text and time.monotonic() < self._speech_until:
            p = get_palette(self.config.theme_mode)
            font = QFont("Microsoft YaHei UI", 10, QFont.Weight.DemiBold)
            painter.setFont(font)
            fm = painter.fontMetrics()
            tw = min(self._size - 16, fm.horizontalAdvance(self._speech_text) + 18)
            th = fm.height() + 10
            bx = (self._size - tw) // 2
            by = 4
            bg = QColor(p["bg_panel"])
            bg.setAlpha(235)
            painter.setBrush(bg)
            painter.setPen(QColor(p["accent_secondary"]))
            painter.drawRoundedRect(bx, by, tw, th, 10, 10)
            painter.setPen(QColor(p["text_primary"]))
            painter.drawText(QRect(bx + 6, by, tw - 12, th), Qt.AlignmentFlag.AlignCenter, self._speech_text)
        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._drag_offset = self._press_global - self.frameGeometry().topLeft()
            self._dragging = False
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self._open_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._press_global is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            cur = event.globalPosition().toPoint()
            if not self._dragging and (cur - self._press_global).manhattanLength() >= 6:
                self._dragging = True
                self._sleeping = False
                self._docked_side = None
                self._stop_movement()
                self.animator.play("drag_scruff", loop=True)
                self.audio.play("drag_scruff")
            if self._dragging and self._drag_offset is not None:
                dest = cur - self._drag_offset
                self.move(dest)
                self.moved.emit(dest.x(), dest.y())
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._press_global is not None:
            was_dragging = self._dragging
            self._press_global = None
            self._drag_offset = None
            self._dragging = False

            if was_dragging:
                avail = self._screen_avail()
                # 检测是否拖到屏幕边缘触发贴边探头收纳（真实 edge_peek 素材为贴右边框，拖到左边缘正常落地不瞬移）
                if self.config.enable_edge_dock and self.x() + self._size >= avail.right() - 12:
                    self._dock_to_edge("right")
                elif (
                    self.config.enable_edge_dock
                    and not self.library.has_clip("edge_peek")
                    and self.x() <= avail.left() + 12
                ):
                    self._dock_to_edge("left")
                else:
                    cx = max(avail.left(), min(avail.right() - self._size, self.x()))
                    cy = max(avail.top(), min(avail.bottom() - self._size, self.y()))
                    self.move(cx, cy)
                    self.config.pet_x = cx
                    self.config.pet_y = cy
                    self.config.save()
                    if self._roll_hidden_hiss():
                        self.trigger_hiss(from_drag=True)
                    else:
                        self._manual_action_active = True
                        self.animator.play("landing", loop=False, duration_sec=1.6)
                        self.audio.play("landing")
                    self.moved.emit(cx, cy)
            else:
                if self._docked_side:
                    self._manual_action_active = False
                    self._undock_from_edge()
                elif self._sleeping and self.library.has_clip("idle_sleep_wake"):
                    self._manual_action_active = False
                    self._wake_if_sleeping()
                else:
                    # 统一由 trigger_meow(allow_hiss=True) 进行单次哈气概率判定，避免漏判或重复判定
                    self.trigger_meow(allow_hiss=True)
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.openConsoleRequested.emit("chat")
            event.accept()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta != 0:
                step = 16 if delta > 0 else -16
                self.set_pet_size(self._size + step, persist=True, show_tip=True)
            event.accept()
            return
        super().wheelEvent(event)

    def _open_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        act_console = QAction("✦ 打开客户端控制台", self)
        act_chat = QAction("💬 和猫娘聊聊天", self)
        hk = (self.config.screenshot_hotkey or "").strip()
        hk_label = f"📸 区域截图识图 ({hk})" if (self.config.screenshot_hotkey_enabled and hk) else "📸 区域截图识图"
        act_shot = QAction(hk_label, self)
        act_pet = QAction("🐾 摸头贴贴", self)
        act_meow = QAction("♪ 喵喵叫", self)
        act_card = QAction("📋 显示/隐藏状态卡", self)

        menu.addAction(act_console)
        menu.addAction(act_chat)
        menu.addAction(act_shot)
        menu.addSeparator()
        menu.addAction(act_pet)
        menu.addAction(act_meow)
        menu.addAction(act_card)

        size_menu = menu.addMenu(f"📏 调节桌宠大小（当前 {self._size}px）")
        act_inc = QAction("➕ 放大 (+20px)", self)
        act_dec = QAction("➖ 缩小 (-20px)", self)
        act_inc.triggered.connect(lambda: self.set_pet_size(self._size + 20, persist=True, show_tip=True))
        act_dec.triggered.connect(lambda: self.set_pet_size(self._size - 20, persist=True, show_tip=True))
        size_menu.addActions([act_inc, act_dec])
        size_menu.addSeparator()
        for label, val in (
            ("超小 (140px)", 140),
            ("偏小 (180px)", 180),
            ("标准 (220px)", 220),
            ("偏大 (280px)", 280),
            ("超大 (360px)", 360),
        ):
            a = QAction(label, self)
            a.setCheckable(True)
            a.setChecked(abs(self._size - val) <= 10)
            a.triggered.connect(lambda _=False, v=val: self.set_pet_size(v, persist=True, show_tip=True))
            size_menu.addAction(a)

        act_habits = menu.addMenu("🎬 动作列表（手动触发）")
        act_hiss = QAction("😾 小猫哈气（隐藏动作）", self)
        act_fish = QAction("🐟 喂小鱼干", self)
        act_box = QAction("📦 钻纸箱发呆", self)
        act_nod = QAction("😪 打瞌睡小鸡啄米", self)
        act_sleep = QAction("💤 趴地上睡觉", self)
        act_lick = QAction("✨ 像猫一样舔手", self)
        act_walk = QAction("🚶 左右散步（水平/微斜）", self)
        act_run = QAction("🏃 左右小跑（水平/微斜）", self)
        act_chase = QAction("🎯 追鼠标光标", self)
        act_work = QAction("💻 用电脑工作", self)
        act_music = QAction("🎵 听歌小音箱摇头", self)
        act_dock = QAction("👀 贴边探头收纳", self)
        act_habits.addAction(act_hiss)
        act_habits.addSeparator()
        act_habits.addActions([act_fish, act_box, act_nod, act_sleep, act_lick, act_walk, act_run, act_chase, act_music, act_work, act_dock])

        act_quit = QAction("退出基米奈桌宠", self)

        act_console.triggered.connect(lambda: self.openConsoleRequested.emit("settings"))
        act_chat.triggered.connect(lambda: self.openConsoleRequested.emit("chat"))
        act_shot.triggered.connect(self.screenshotRequested.emit)
        act_pet.triggered.connect(lambda _=False: self.trigger_pet_head())
        act_meow.triggered.connect(lambda _=False: self.trigger_meow())
        act_card.triggered.connect(self.toggleCardRequested.emit)
        act_hiss.triggered.connect(lambda: self.trigger_hiss(from_drag=False))
        act_fish.triggered.connect(lambda: self.trigger_eat_fish(show_tip=True, manual=True))
        act_box.triggered.connect(lambda: self.trigger_cardboard_box(loop=True, show_tip=True, manual=True))
        act_nod.triggered.connect(lambda: self.trigger_nod_off(manual=True))
        act_sleep.triggered.connect(lambda: self._enter_sleep(manual=True))
        act_lick.triggered.connect(lambda: self.trigger_lick_paw(manual=True))
        act_walk.triggered.connect(lambda: self._start_wander(force_fast=False, manual=True))
        act_run.triggered.connect(lambda: self._start_wander(force_fast=True, manual=True))
        act_chase.triggered.connect(lambda: self._start_chase_cursor(manual=True))
        act_music.triggered.connect(lambda: self.trigger_music_speaker(manual=True))
        act_work.triggered.connect(self._manual_play_work)
        act_dock.triggered.connect(lambda: self._dock_to_edge("right"))
        act_quit.triggered.connect(self.quitRequested.emit)

        menu.addSeparator()
        menu.addAction(act_quit)
        menu.exec(global_pos)
