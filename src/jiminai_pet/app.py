"""应用总装配：串联猫娘桌宠、浮动状态卡、客户端控制台、双源监控、Codex 额度异步刷新与系统托盘。"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import APP_TITLE
from .animation import AnimationLibrary
from .audio import AudioManager
from .codex_quota import CodexQuotaSnapshot, fetch_codex_quota_via_cli
from .config import AppConfig
from .console_window import ConsoleWindow
from .hotkey import GlobalHotkeyManager
from .monitors import DualActivityMonitor
from .music_bar import MusicNowPlayingBar
from .music_monitor import LocalMusicMonitor
from .paths import assets_dir
from .pet_window import PetWindow
from .screenshot import ScreenCaptureOverlay
from .status_card import StatusCardWindow
from .storage import LocalStore
from .vision_dialog import VisionAskDialog


class _CodexQuotaWorker(QThread):
    quotaReady = Signal(object)  # CodexQuotaSnapshot

    def __init__(self, cli_path: str) -> None:
        super().__init__()
        self.cli_path = cli_path

    def run(self) -> None:
        snap = fetch_codex_quota_via_cli(custom_path=self.cli_path, timeout=15.0)
        self.quotaReady.emit(snap)


class JiminaiApplication:
    def __init__(self, qt_app: QApplication) -> None:
        self.qt_app = qt_app
        self.qt_app.setQuitOnLastWindowClosed(False)

        self.config = AppConfig.load()
        self.store = LocalStore()
        primary_screen = qt_app.primaryScreen()
        init_dpr = float(primary_screen.devicePixelRatio()) if primary_screen is not None else 1.0
        self.library = AnimationLibrary(
            self.config.quality_tier,
            initial_render_px=int(round(self.config.pet_size * init_dpr)),
        )
        self.audio = AudioManager(enabled=self.config.audio_enabled, volume=self.config.audio_volume)

        self.monitor = DualActivityMonitor(
            store=self.store,
            antigravity_dir=Path(self.config.antigravity_brain_dir) if self.config.antigravity_brain_dir else None,
            codex_dir=Path(self.config.codex_sessions_dir) if self.config.codex_sessions_dir else None,
            enable_antigravity=self.config.monitor_antigravity,
            enable_codex=self.config.monitor_codex,
        )

        self.pet = PetWindow(self.config, self.library, self.audio)
        self.card = StatusCardWindow(theme_mode=self.config.theme_mode)
        self.card.set_pet_name(self.config.pet_name)
        self.music_bar = MusicNowPlayingBar(theme_mode=self.config.theme_mode)
        self.console = ConsoleWindow(self.config, self.store, self.library, self.audio)

        self.music_monitor = LocalMusicMonitor(enabled=self.config.music_monitor_enabled)
        self.hotkey_mgr = GlobalHotkeyManager(qt_app)
        self._capture_overlay: ScreenCaptureOverlay | None = None
        self._vision_dialogs: list[VisionAskDialog] = []

        self._card_manual_hidden = False
        self._fs_allow_card = True
        self._latest_quota = CodexQuotaSnapshot()
        self._quota_worker: _CodexQuotaWorker | None = None

        self._connect_signals()
        self._setup_tray()
        self._apply_screenshot_hotkey(self.config.screenshot_hotkey, self.config.screenshot_hotkey_enabled)
        self.music_monitor.start()

        # 双源监控轮询（1 秒一次，增量读取零卡顿）
        self._poll_timer = QTimer()
        self._poll_timer.setInterval(1000)
        self._poll_timer.timeout.connect(self._poll_monitors)
        self._poll_timer.start()

        # Codex 五小时 & 每周剩余额度定时后台刷新
        self._quota_timer = QTimer()
        self._quota_timer.setInterval(max(30, int(self.config.codex_quota_interval_sec)) * 1000)
        self._quota_timer.timeout.connect(lambda: self.refresh_codex_quota(manual=False))
        self._quota_timer.start()

    def _connect_signals(self) -> None:
        self.pet.openConsoleRequested.connect(self.open_console)
        self.pet.toggleCardRequested.connect(self._toggle_card_visibility)
        self.pet.screenshotRequested.connect(self.start_region_screenshot)
        self.pet.quitRequested.connect(self.quit)
        self.pet.moved.connect(lambda _x, _y: self._reposition_overlays())
        self.pet.fullscreenVisibilityChanged.connect(self._on_fs_visibility)

        self.card.openConsoleRequested.connect(self.open_console)
        self.card.meowRequested.connect(lambda: self.pet.trigger_meow())
        self.card.quotaRefreshRequested.connect(lambda: self.refresh_codex_quota(manual=True))

        self.console.configApplied.connect(self._apply_config)
        self.console.petSizePreviewRequested.connect(lambda sz: self.pet.set_pet_size(sz, persist=True, show_tip=True))
        self.console.quotaRefreshRequested.connect(lambda: self.refresh_codex_quota(manual=True))
        self.console.chatActivityChanged.connect(self._on_console_chat_activity)
        self.console.screenshotRequested.connect(self.start_region_screenshot)
        self.console.hotkeyConfigChanged.connect(self._apply_screenshot_hotkey)
        self.console.musicMonitorToggled.connect(self._on_music_monitor_toggled)

        self.hotkey_mgr.triggered.connect(self.start_region_screenshot)

    def _setup_tray(self) -> None:
        icon_path = assets_dir() / "branding" / "app_icon.ico"
        icon = QIcon(str(icon_path)) if icon_path.is_file() else self.qt_app.style().standardIcon(
            self.qt_app.style().StandardPixmap.SP_ComputerIcon
        )
        self.qt_app.setWindowIcon(icon)

        self.tray = QSystemTrayIcon(icon, self.qt_app)
        self.tray.setToolTip(f"{self.config.pet_name} · Windows 桌面猫娘助手")
        menu = QMenu()

        act_show = QAction("🐾 找回/显示猫娘", menu)
        act_console = QAction("✦ 打开客户端控制台", menu)
        act_chat = QAction("💬 和猫娘聊聊天", menu)
        act_shot = QAction("📸 区域截图识图", menu)
        act_card = QAction("📋 显示/隐藏状态卡", menu)
        act_quota = QAction("🔄 刷新 Codex 额度", menu)
        act_quit = QAction("退出", menu)

        act_show.triggered.connect(self._summon_pet)
        act_console.triggered.connect(lambda: self.open_console("settings"))
        act_chat.triggered.connect(lambda: self.open_console("chat"))
        act_shot.triggered.connect(self.start_region_screenshot)
        act_card.triggered.connect(self._toggle_card_visibility)
        act_quota.triggered.connect(lambda: self.refresh_codex_quota(manual=True))
        act_quit.triggered.connect(self.quit)

        menu.addAction(act_show)
        menu.addAction(act_console)
        menu.addAction(act_chat)
        menu.addAction(act_shot)
        menu.addAction(act_card)
        menu.addAction(act_quota)
        menu.addSeparator()
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.open_console("chat")
        elif reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._summon_pet()

    def _summon_pet(self) -> None:
        self.pet._manual_hidden = False
        if self.pet._docked_side:
            self.pet._undock_from_edge()
        self.pet.show()
        self.pet.raise_()
        if not self._card_manual_hidden:
            self.card.show()
            self._reposition_card()

    def _toggle_card_visibility(self) -> None:
        self._card_manual_hidden = not self._card_manual_hidden
        if self._card_manual_hidden:
            self.card.hide()
        else:
            self.card.show()
            self._reposition_card()

    def _on_fs_visibility(self, pet_visible: bool, card_visible: bool) -> None:
        self._fs_allow_card = card_visible
        if not card_visible:
            self.card.hide()
        elif not self._card_manual_hidden:
            self.card.show()
            self._reposition_card()
        if not pet_visible:
            self.music_bar.hide()
        else:
            self._sync_music_bar()

    def _reposition_card(self) -> None:
        if not self.card.isVisible():
            return
        avail = self.pet._screen_avail()
        self.card.anchor_near_pet(self.pet.x(), self.pet.y(), self.pet.width(), avail)

    def _reposition_overlays(self) -> None:
        self._reposition_card()
        self._sync_music_bar()

    def _sync_music_bar(self) -> None:
        msnap = self.music_monitor.get_snapshot()
        text = msnap.display_text
        self.music_bar.set_playing_text(text)
        can_show = bool(text) and self.pet.isVisible() and not self.pet._docked_side
        if can_show:
            avail = self.pet._screen_avail()
            self.music_bar.anchor_below_pet(self.pet.x(), self.pet.y(), self.pet.width(), avail)
            if not self.music_bar.isVisible():
                self.music_bar.show()
        else:
            if self.music_bar.isVisible():
                self.music_bar.hide()

    def _apply_screenshot_hotkey(self, seq: str, enabled: bool) -> None:
        ok, msg = self.hotkey_mgr.register(seq, enabled=enabled)
        self.console.set_hotkey_status(ok, msg)

    def _on_music_monitor_toggled(self, enabled: bool) -> None:
        self.music_monitor.set_enabled(enabled)
        msnap = self.music_monitor.get_snapshot()
        self.pet.apply_music_snapshot(msnap)
        self._sync_music_bar()

    def start_region_screenshot(self) -> None:
        if self._capture_overlay is not None:
            return
        overlay = ScreenCaptureOverlay()
        self._capture_overlay = overlay
        overlay.captured.connect(self._on_screenshot_captured)
        overlay.canceled.connect(self._on_screenshot_canceled)
        overlay.begin_capture()

    def _on_screenshot_canceled(self) -> None:
        self._capture_overlay = None

    def _on_screenshot_captured(self, pm, auto_ask: bool) -> None:
        self._capture_overlay = None
        dlg = VisionAskDialog(self.config, self.store, pm, auto_ask=auto_ask)
        dlg.transferToConsoleRequested.connect(self._on_vision_transfer)
        dlg.busyChanged.connect(self._on_console_chat_activity)
        dlg.destroyed.connect(lambda _=None, d=dlg: self._vision_dialogs.remove(d) if d in self._vision_dialogs else None)
        self._vision_dialogs.append(dlg)
        # 居中偏上展示识图浮窗，避免挡死屏幕边缘
        avail = self.pet._screen_avail()
        dx = avail.left() + max(20, (avail.width() - dlg.width()) // 2)
        dy = avail.top() + max(20, (avail.height() - dlg.height()) // 2)
        dlg.move(dx, dy)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_vision_transfer(self, title: str, turns: list) -> None:
        self.console.open_transferred_session(title, turns)

    def open_console(self, page: str = "settings") -> None:
        self.console.switch_page(page)
        self.console.show()
        self.console.raise_()
        self.console.activateWindow()

    def _apply_config(self, cfg: AppConfig) -> None:
        self.config = cfg
        self.audio.enabled = cfg.audio_enabled
        self.audio.set_volume(cfg.audio_volume)
        self.pet.apply_config(cfg)
        self.card.set_pet_name(cfg.pet_name)
        self.card.apply_theme(cfg.theme_mode)
        self.music_bar.apply_theme(cfg.theme_mode)
        self.music_monitor.set_enabled(cfg.music_monitor_enabled)
        self._apply_screenshot_hotkey(cfg.screenshot_hotkey, cfg.screenshot_hotkey_enabled)
        self.monitor.configure(
            antigravity_dir=Path(cfg.antigravity_brain_dir) if cfg.antigravity_brain_dir else None,
            codex_dir=Path(cfg.codex_sessions_dir) if cfg.codex_sessions_dir else None,
            enable_antigravity=cfg.monitor_antigravity,
            enable_codex=cfg.monitor_codex,
        )
        self._quota_timer.setInterval(max(30, int(cfg.codex_quota_interval_sec)) * 1000)
        if cfg.codex_quota_enabled:
            self.refresh_codex_quota(manual=False)
        self._reposition_overlays()

    def _on_console_chat_activity(self, busy: bool) -> None:
        if busy:
            if not self.pet._manual_action_active and not self.pet._dragging and not self.pet._docked_side:
                self.pet.animator.play("work_pc", loop=True)
        else:
            if not self.pet._manual_action_active and not self.pet._dragging and not self.pet._docked_side:
                self.pet.animator.request_exit(next_action=self.pet._default_resting_action(), next_loop=True)

    def refresh_codex_quota(self, manual: bool = False) -> None:
        if not self.config.codex_quota_enabled and not manual:
            return
        if self._quota_worker is not None and self._quota_worker.isRunning():
            return
        self.card.set_quota_loading(True)
        self._quota_worker = _CodexQuotaWorker(self.config.codex_cli_path)
        self._quota_worker.quotaReady.connect(self._on_codex_quota_ready)
        self._quota_worker.start()

    def _on_codex_quota_ready(self, snap: CodexQuotaSnapshot) -> None:
        self.card.set_quota_loading(False)
        if snap.has_data or not self._latest_quota.has_data:
            self._latest_quota = snap
            self.card.update_codex_quota(snap)
            self.console.update_codex_quota(snap)
            if self.card.isVisible():
                self._reposition_card()

    def _poll_monitors(self) -> None:
        snapshot = self.monitor.poll()
        tokens = self.store.get_token_summary()

        # 若 Codex 本地日志中带有更新的 5h/周额度快照，同步更新显示
        log_q = snapshot.codex_quota_from_log
        if log_q is not None and log_q.has_data and (
            not self._latest_quota.has_data or log_q.updated_at > self._latest_quota.updated_at
        ):
            self._latest_quota = log_q
            self.card.update_codex_quota(log_q)
            self.console.update_codex_quota(log_q)

        self.pet.apply_monitor_snapshot(snapshot)
        msnap = self.music_monitor.get_snapshot()
        self.pet.apply_music_snapshot(msnap)
        self.card.update_status(snapshot, tokens)
        self.console.update_token_summary(tokens)
        self._reposition_overlays()

    def start(self) -> int:
        self.pet.show()
        self.card.show()
        self._reposition_overlays()
        self._poll_monitors()
        if self.config.codex_quota_enabled:
            self.refresh_codex_quota(manual=False)
        self.audio.play("greeting")
        self.pet.say(f"喵~ {self.config.user_title}，{self.config.pet_name}来陪你工作啦✦", 3.5)
        return self.qt_app.exec()

    def quit(self) -> None:
        self._poll_timer.stop()
        self._quota_timer.stop()
        self.music_monitor.stop()
        self.hotkey_mgr.shutdown()
        if self._quota_worker is not None and self._quota_worker.isRunning():
            self._quota_worker.wait(800)
        for dlg in list(self._vision_dialogs):
            dlg.close()
        self.tray.hide()
        self.music_bar.close()
        self.card.close()
        self.pet.close()
        self.qt_app.quit()


def main() -> int:
    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName(APP_TITLE)
    runner = JiminaiApplication(qt_app)
    return runner.start()
