"""桌面浮动状态卡：迷你胶囊 ↔ 展开卡片，展示 Antigravity/Codex 工作进度、Codex 5h/周剩余额度与 Antigravity 纯本地 Token。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .codex_quota import CodexQuotaSnapshot
from .monitors import MonitorSnapshot
from .storage import TokenSummary
from .theme import get_palette


def format_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def format_pct(val: float | None) -> str:
    if val is None:
        return "--%"
    if abs(val - round(val)) < 0.05:
        return f"{int(round(val))}%"
    return f"{val:.1f}%"


class StatusCardWindow(QWidget):
    openConsoleRequested = Signal(str)  # "settings" | "chat" | "memory"
    meowRequested = Signal()
    quotaRefreshRequested = Signal()

    def __init__(self, theme_mode: str = "dark") -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.theme_mode = theme_mode
        self.expanded = False
        self._snapshot = MonitorSnapshot()
        self._token_summary = TokenSummary()
        self._codex_quota = CodexQuotaSnapshot()
        self._quota_loading = False
        self._pet_name = "基米奈"

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(6, 6, 6, 6)

        self._container = QFrame(self)
        self._container.setObjectName("FloatingShell")
        self._root_layout.addWidget(self._container)

        self._shell_layout = QVBoxLayout(self._container)
        self._shell_layout.setContentsMargins(12, 8, 12, 8)
        self._shell_layout.setSpacing(8)

        # ---- 1) 胶囊顶栏（折叠与展开共用） ----
        top_row = QHBoxLayout()
        top_row.setSpacing(6)

        self.dot_label = QLabel("●")
        self.dot_label.setFixedWidth(13)
        self.status_label = QLabel("✦ 待机中")
        self.status_label.setMinimumWidth(86)

        self.capsule_metric_label = QLabel("AG 0")
        self.toggle_btn = QPushButton("展开")
        self.toggle_btn.setFixedHeight(24)
        self.toggle_btn.clicked.connect(self.toggle_expanded)

        top_row.addWidget(self.dot_label)
        top_row.addWidget(self.status_label, 1)
        top_row.addWidget(self.capsule_metric_label)
        top_row.addWidget(self.toggle_btn)
        self._shell_layout.addLayout(top_row)

        # ---- 2) 展开详情区 ----
        self.detail_box = QWidget(self._container)
        detail_layout = QVBoxLayout(self.detail_box)
        detail_layout.setContentsMargins(0, 4, 0, 2)
        detail_layout.setSpacing(8)

        # 模块 A：Antigravity & Codex 实时工作进度
        self.monitor_frame = QFrame()
        self.monitor_frame.setObjectName("SubCard")
        ml = QVBoxLayout(self.monitor_frame)
        ml.setContentsMargins(10, 8, 10, 8)
        ml.setSpacing(4)
        self.monitor_title = QLabel("工作进度（Antigravity & Codex）")
        self.monitor_body = QLabel("当前空闲，猫娘正在桌面上自由玩耍中~")
        self.monitor_body.setWordWrap(True)
        ml.addWidget(self.monitor_title)
        ml.addWidget(self.monitor_body)
        detail_layout.addWidget(self.monitor_frame)

        # 模块 B：Codex 5小时上限 & 每周剩余额度百分比
        self.quota_frame = QFrame()
        self.quota_frame.setObjectName("SubCard")
        ql = QVBoxLayout(self.quota_frame)
        ql.setContentsMargins(10, 8, 10, 8)
        ql.setSpacing(6)

        q_head = QHBoxLayout()
        self.quota_title = QLabel("Codex 剩余额度")
        self.btn_refresh_quota = QPushButton("刷新")
        self.btn_refresh_quota.setFixedHeight(22)
        self.btn_refresh_quota.clicked.connect(self.quotaRefreshRequested.emit)
        q_head.addWidget(self.quota_title)
        q_head.addStretch(1)
        q_head.addWidget(self.btn_refresh_quota)
        ql.addLayout(q_head)

        # 5小时窗口
        row_5h = QHBoxLayout()
        self.lbl_5h_name = QLabel("5小时上限剩余")
        self.lbl_5h_reset = QLabel("")
        self.lbl_5h_pct = QLabel("--%")
        row_5h.addWidget(self.lbl_5h_name)
        row_5h.addStretch(1)
        row_5h.addWidget(self.lbl_5h_reset)
        row_5h.addWidget(self.lbl_5h_pct)
        self.bar_5h = QProgressBar()
        self.bar_5h.setRange(0, 100)
        self.bar_5h.setValue(0)
        self.bar_5h.setTextVisible(False)
        self.bar_5h.setFixedHeight(7)
        ql.addLayout(row_5h)
        ql.addWidget(self.bar_5h)

        # 每周窗口
        row_wk = QHBoxLayout()
        self.lbl_wk_name = QLabel("每周额度剩余")
        self.lbl_wk_reset = QLabel("")
        self.lbl_wk_pct = QLabel("--%")
        row_wk.addWidget(self.lbl_wk_name)
        row_wk.addStretch(1)
        row_wk.addWidget(self.lbl_wk_reset)
        row_wk.addWidget(self.lbl_wk_pct)
        self.bar_wk = QProgressBar()
        self.bar_wk.setRange(0, 100)
        self.bar_wk.setValue(0)
        self.bar_wk.setTextVisible(False)
        self.bar_wk.setFixedHeight(7)
        ql.addLayout(row_wk)
        ql.addWidget(self.bar_wk)

        self.quota_hint_lbl = QLabel("等待读取本机 Codex 额度…")
        self.quota_hint_lbl.setWordWrap(True)
        ql.addWidget(self.quota_hint_lbl)
        detail_layout.addWidget(self.quota_frame)

        # 模块 C：Antigravity 纯本地 Token 统计
        self.token_frame = QFrame()
        self.token_frame.setObjectName("SubCard")
        tl = QVBoxLayout(self.token_frame)
        tl.setContentsMargins(10, 8, 10, 8)
        tl.setSpacing(4)
        self.token_title = QLabel("Antigravity 本地 Token 统计")
        row_t = QHBoxLayout()
        self.today_token_val = QLabel("今日：0")
        self.total_token_val = QLabel("累计：0")
        row_t.addWidget(self.today_token_val)
        row_t.addStretch(1)
        row_t.addWidget(self.total_token_val)
        self.ag_token_detail = QLabel("今日 输入 0 · 输出 0 · 缓存 0")
        tl.addWidget(self.token_title)
        tl.addLayout(row_t)
        tl.addWidget(self.ag_token_detail)
        detail_layout.addWidget(self.token_frame)

        # 底部快捷操作栏
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.btn_chat = QPushButton("💬 聊聊天")
        self.btn_console = QPushButton("✦ 控制台")
        self.btn_meow = QPushButton("🐾 喵一声")
        self.btn_chat.clicked.connect(lambda: self.openConsoleRequested.emit("chat"))
        self.btn_console.clicked.connect(lambda: self.openConsoleRequested.emit("settings"))
        self.btn_meow.clicked.connect(self.meowRequested.emit)
        btn_row.addWidget(self.btn_chat)
        btn_row.addWidget(self.btn_console)
        btn_row.addWidget(self.btn_meow)
        detail_layout.addLayout(btn_row)

        self.detail_box.setVisible(False)
        self._shell_layout.addWidget(self.detail_box)

        self.apply_theme(theme_mode)
        self.setFixedWidth(292)
        self.adjustSize()

    def set_pet_name(self, name: str) -> None:
        self._pet_name = name or "基米奈"
        self._refresh_view()

    def set_quota_loading(self, loading: bool) -> None:
        self._quota_loading = loading
        self.btn_refresh_quota.setEnabled(not loading)
        self.btn_refresh_quota.setText("查询中…" if loading else "刷新")

    def update_codex_quota(self, quota: CodexQuotaSnapshot) -> None:
        self._codex_quota = quota
        self._refresh_view()

    def apply_theme(self, mode: str) -> None:
        self.theme_mode = mode
        p = get_palette(mode)
        self.setStyleSheet(
            f"""
            QFrame#FloatingShell {{
                background-color: {p['bg_panel']};
                border: 1.5px solid {p['border']};
                border-radius: 16px;
            }}
            QFrame#SubCard {{
                background-color: {p['bg_card']};
                border: 1px solid {p['border']};
                border-radius: 10px;
            }}
            QLabel {{
                color: {p['text_primary']};
                background: transparent;
                font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
                font-size: 12px;
            }}
            QPushButton {{
                background-color: {p['bg_card']};
                color: {p['text_primary']};
                border: 1px solid {p['border']};
                border-radius: 8px;
                padding: 3px 9px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                border-color: {p['accent_secondary']};
            }}
            QProgressBar {{
                background-color: {p['bg_input']};
                border: none;
                border-radius: 3px;
            }}
            """
        )
        for lbl in (self.monitor_title, self.quota_title, self.token_title):
            lbl.setStyleSheet(f"color: {p['text_secondary']}; font-weight: 600;")
        self.capsule_metric_label.setStyleSheet(f"color: {p['accent_gold']}; font-weight: 600; font-size: 11px;")
        self.today_token_val.setStyleSheet(f"color: {p['accent_gold']}; font-weight: 700; font-size: 13px;")
        self.total_token_val.setStyleSheet(f"color: {p['accent_secondary']}; font-weight: 700; font-size: 13px;")
        self.ag_token_detail.setStyleSheet(f"color: {p['text_secondary']}; font-size: 11px;")
        self.quota_hint_lbl.setStyleSheet(f"color: {p['text_secondary']}; font-size: 11px;")
        self.lbl_5h_reset.setStyleSheet(f"color: {p['text_secondary']}; font-size: 11px;")
        self.lbl_wk_reset.setStyleSheet(f"color: {p['text_secondary']}; font-size: 11px;")
        self._refresh_quota_bars()
        self._refresh_dot()

    def _bar_style(self, pct: float | None, grad_from: str, grad_to: str) -> str:
        p = get_palette(self.theme_mode)
        if pct is not None and pct <= 20.0:
            chunk = f"background-color: {p['danger']}; border-radius: 3px;"
        else:
            chunk = (
                f"background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {grad_from},stop:1 {grad_to});"
                "border-radius: 3px;"
            )
        return f"QProgressBar{{background-color:{p['bg_input']};border:none;border-radius:3px;}}QProgressBar::chunk{{{chunk}}}"

    def _refresh_quota_bars(self) -> None:
        p = get_palette(self.theme_mode)
        q = self._codex_quota

        v5 = q.five_hour.remaining_percent if q.five_hour else None
        vw = q.weekly.remaining_percent if q.weekly else None

        self.lbl_5h_pct.setText(format_pct(v5))
        self.lbl_5h_pct.setStyleSheet(
            f"color: {p['danger'] if (v5 is not None and v5 <= 20) else p['accent_secondary']}; font-weight: 700;"
        )
        self.lbl_5h_reset.setText(q.five_hour.reset_countdown_text() if q.five_hour else "")
        self.bar_5h.setValue(int(round(v5)) if v5 is not None else 0)
        self.bar_5h.setStyleSheet(self._bar_style(v5, p["accent_primary"], p["accent_secondary"]))

        self.lbl_wk_pct.setText(format_pct(vw))
        self.lbl_wk_pct.setStyleSheet(
            f"color: {p['danger'] if (vw is not None and vw <= 20) else p['accent_gold']}; font-weight: 700;"
        )
        self.lbl_wk_reset.setText(q.weekly.reset_countdown_text() if q.weekly else "")
        self.bar_wk.setValue(int(round(vw)) if vw is not None else 0)
        self.bar_wk.setStyleSheet(self._bar_style(vw, p["accent_primary"], p["accent_gold"]))

        if q.has_data:
            src_name = "Codex CLI 实时" if q.source == "cli" else "Codex 本地日志"
            plan_txt = f" · {q.plan.upper()}" if q.plan else ""
            self.quota_hint_lbl.setText(f"来源：{src_name}{plan_txt}")
        elif q.error:
            self.quota_hint_lbl.setText(q.error)
        else:
            self.quota_hint_lbl.setText("暂未读到 Codex 额度，可点右侧「刷新」检测")

    def toggle_expanded(self) -> None:
        self.set_expanded(not self.expanded)

    def set_expanded(self, expanded: bool) -> None:
        self.expanded = expanded
        self.detail_box.setVisible(expanded)
        self.toggle_btn.setText("收起" if expanded else "展开")
        self.setFixedWidth(332 if expanded else 292)
        self.adjustSize()

    def update_status(self, snapshot: MonitorSnapshot, tokens: TokenSummary) -> None:
        self._snapshot = snapshot
        self._token_summary = tokens
        self._refresh_view()

    def _refresh_dot(self) -> None:
        p = get_palette(self.theme_mode)
        if self._snapshot.is_working:
            color = p["accent_gold"]
        else:
            color = p["accent_primary"]
        self.dot_label.setStyleSheet(f"color: {color}; font-size: 14px; font-weight: bold;")

    def _refresh_view(self) -> None:
        self._refresh_dot()
        self._refresh_quota_bars()

        t = self._token_summary
        q = self._codex_quota
        # 胶囊栏紧凑显示：优先展示 Codex 5h/周剩余%，若无则显示 Antigravity 今日 Token
        if q.has_data:
            v5 = format_pct(q.five_hour.remaining_percent if q.five_hour else None)
            vw = format_pct(q.weekly.remaining_percent if q.weekly else None)
            self.capsule_metric_label.setText(f"5h {v5} · 周 {vw}")
        else:
            self.capsule_metric_label.setText(f"AG今日 {format_tokens(t.ag_today_total)}")

        self.today_token_val.setText(f"今日：{format_tokens(t.ag_today_total)}")
        self.total_token_val.setText(f"累计：{format_tokens(t.ag_all_total)}")
        self.ag_token_detail.setText(
            f"今日 输入 {format_tokens(t.ag_today_input)} · 输出 {format_tokens(t.ag_today_output)} · 缓存 {format_tokens(t.ag_today_cache)}"
        )

        if self._snapshot.is_working:
            first = self._snapshot.tasks[0]
            self.status_label.setText(f"[{first.source_label}] 工作中")
            lines = [f"• [{tk.source_label}] {tk.summary}" for tk in self._snapshot.tasks[:3]]
            self.monitor_body.setText("\n".join(lines))
        else:
            self.status_label.setText(f"✦ {self._pet_name} 待机中")
            self.monitor_body.setText("当前空闲，猫娘正在桌面上自由玩耍中~")

        self.setFixedWidth(332 if self.expanded else 292)
        self.adjustSize()

    def anchor_near_pet(self, pet_x: int, pet_y: int, pet_size: int, screen_rect) -> None:
        self.adjustSize()
        w, h = self.width(), self.height()
        tx = pet_x + (pet_size - w) // 2
        ty = pet_y - h - 6
        if ty < screen_rect.top() + 8:
            ty = pet_y + pet_size + 6
        tx = max(screen_rect.left() + 8, min(screen_rect.right() - w - 8, tx))
        ty = max(screen_rect.top() + 8, min(screen_rect.bottom() - h - 8, ty))
        self.move(tx, ty)
