"""基米奈客户端控制台：包含对话中心、记忆管理、设定中心与三视图星空主题切换。"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .animation import AnimationLibrary
from .audio import AUDIO_SLOTS, AudioManager
from .codex_quota import CodexQuotaSnapshot
from .config import AppConfig, LLM_PROVIDER_PRESETS, VISION_PROVIDER_PRESETS
from .llm_client import extract_candidate_memories, fetch_available_models, send_chat_completion
from .paths import assets_dir
from .status_card import format_pct, format_tokens
from .storage import LocalStore, TokenSummary
from .theme import console_qss, get_palette
from .win_system import is_autostart_enabled, set_autostart


class _ChatWorker(QThread):
    finishedReply = Signal(str, str)  # (session_id, reply_text)

    def __init__(self, cfg: AppConfig, session_id: str, history: list[dict], memories: list[dict]) -> None:
        super().__init__()
        self.cfg = cfg
        self.session_id = session_id
        self.history = history
        self.memories = memories

    def run(self) -> None:
        reply = send_chat_completion(self.cfg, self.history, self.memories)
        self.finishedReply.emit(self.session_id, reply)


class _ModelFetchWorker(QThread):
    finishedFetch = Signal(str, bool, list, str)  # (target_tag, ok, models, message)

    def __init__(self, target_tag: str, provider: str, base_url: str, api_key: str) -> None:
        super().__init__()
        self.target_tag = target_tag
        self.provider = provider
        self.base_url = base_url
        self.api_key = api_key

    def run(self) -> None:
        ok, models, msg = fetch_available_models(self.provider, self.base_url, self.api_key)
        self.finishedFetch.emit(self.target_tag, ok, models, msg)


class ConsoleWindow(QMainWindow):
    configApplied = Signal(object)  # AppConfig
    petSizePreviewRequested = Signal(int)
    quotaRefreshRequested = Signal()
    assetsReloadRequested = Signal()
    chatActivityChanged = Signal(bool)  # True=思考回复中, False=回复结束
    screenshotRequested = Signal()
    hotkeyConfigChanged = Signal(str, bool)  # (seq, enabled)
    musicMonitorToggled = Signal(bool)

    def __init__(
        self,
        config: AppConfig,
        store: LocalStore,
        library: AnimationLibrary,
        audio: AudioManager,
    ) -> None:
        super().__init__()
        self.config = config
        self.store = store
        self.library = library
        self.audio = audio
        self._current_session_id: str | None = None
        self._chat_worker: _ChatWorker | None = None
        self._model_fetch_worker: _ModelFetchWorker | None = None

        self.setWindowTitle(f"{config.pet_name} · 客户端控制台")
        self.resize(980, 660)
        self.setMinimumSize(820, 560)
        icon_path = assets_dir() / "branding" / "app_icon.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------- 左侧星空侧边栏 ----------
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(210)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(14, 18, 14, 16)
        sb.setSpacing(10)

        avatar_row = QHBoxLayout()
        self.avatar_label = QLabel()
        self.avatar_label.setFixedSize(48, 48)
        self.avatar_label.setScaledContents(True)
        av_path = assets_dir() / "branding" / "chat_avatar.png"
        if av_path.is_file():
            self.avatar_label.setPixmap(QPixmap(str(av_path)))
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.brand_title = QLabel(config.pet_name)
        self.brand_title.setObjectName("Title")
        self.brand_sub = QLabel("✦ 星空猫娘控制台")
        self.brand_sub.setObjectName("SubTitle")
        title_col.addWidget(self.brand_title)
        title_col.addWidget(self.brand_sub)
        avatar_row.addWidget(self.avatar_label)
        avatar_row.addLayout(title_col, 1)
        sb.addLayout(avatar_row)
        sb.addSpacing(8)

        self.nav_buttons: dict[str, QPushButton] = {}
        for key, text in (("chat", "💬 对话中心"), ("memory", "🧠 记忆管理"), ("settings", "⚙️ 设定中心")):
            btn = QPushButton(text)
            btn.setProperty("nav", True)
            btn.clicked.connect(lambda _=False, k=key: self.switch_page(k))
            sb.addWidget(btn)
            self.nav_buttons[key] = btn

        sb.addStretch(1)

        # 本地 Antigravity Token & Codex 额度简报卡片
        token_box = QFrame()
        token_box.setObjectName("Card")
        tb = QVBoxLayout(token_box)
        tb.setContentsMargins(10, 8, 10, 8)
        tb.setSpacing(3)
        tb_title = QLabel("Antigravity 本地 Token")
        tb_title.setObjectName("SubTitle")
        self.sb_today_lbl = QLabel("今日：0")
        self.sb_today_lbl.setObjectName("GoldBadge")
        self.sb_total_lbl = QLabel("累计：0")
        self.sb_total_lbl.setObjectName("SubTitle")
        self.sb_codex_5h_lbl = QLabel("Codex 5h剩余：--%")
        self.sb_codex_5h_lbl.setObjectName("SubTitle")
        self.sb_codex_wk_lbl = QLabel("Codex 周剩余：--%")
        self.sb_codex_wk_lbl.setObjectName("SubTitle")
        tb.addWidget(tb_title)
        tb.addWidget(self.sb_today_lbl)
        tb.addWidget(self.sb_total_lbl)
        tb.addWidget(self.sb_codex_5h_lbl)
        tb.addWidget(self.sb_codex_wk_lbl)
        sb.addWidget(token_box)

        self.btn_theme_toggle = QPushButton("🌙 切换浅色/深色主题")
        self.btn_theme_toggle.clicked.connect(self._toggle_theme_quick)
        sb.addWidget(self.btn_theme_toggle)

        root.addWidget(sidebar)

        # ---------- 右侧页面栈 ----------
        self.pages = QStackedWidget()
        self.page_chat = self._build_chat_page()
        self.page_memory = self._build_memory_page()
        self.page_settings = self._build_settings_page()
        self.pages.addWidget(self.page_chat)      # 0
        self.pages.addWidget(self.page_memory)    # 1
        self.pages.addWidget(self.page_settings)  # 2
        root.addWidget(self.pages, 1)

        self.apply_theme(config.theme_mode)
        self.switch_page("chat")
        self.refresh_sessions()
        self.refresh_memories()

    def closeEvent(self, event) -> None:
        # 关闭控制台只隐藏窗口，不退出桌面猫娘
        event.ignore()
        self.hide()

    def apply_theme(self, mode: str) -> None:
        self.setStyleSheet(console_qss(mode))
        self.btn_theme_toggle.setText("☀️ 切换星空浅色" if mode == "dark" else "🌙 切换星空深色")
        self._render_current_messages()

    def update_token_summary(self, summary: TokenSummary) -> None:
        self.sb_today_lbl.setText(f"今日：{format_tokens(summary.ag_today_total)}")
        self.sb_total_lbl.setText(f"累计：{format_tokens(summary.ag_all_total)}")

    def update_codex_quota(self, quota: CodexQuotaSnapshot) -> None:
        v5 = format_pct(quota.five_hour.remaining_percent if quota.five_hour else None)
        vw = format_pct(quota.weekly.remaining_percent if quota.weekly else None)
        self.sb_codex_5h_lbl.setText(f"Codex 5h剩余：{v5}")
        self.sb_codex_wk_lbl.setText(f"Codex 周剩余：{vw}")
        if hasattr(self, "codex_quota_status_lbl"):
            if quota.has_data:
                self.codex_quota_status_lbl.setText(f"最近读取：5小时剩余 {v5} · 每周剩余 {vw}（{quota.source}）")
            elif quota.error:
                self.codex_quota_status_lbl.setText(f"提示：{quota.error}")

    def switch_page(self, page_key: str) -> None:
        index_map = {"chat": 0, "memory": 1, "settings": 2}
        idx = index_map.get(page_key, 0)
        self.pages.setCurrentIndex(idx)
        for k, btn in self.nav_buttons.items():
            btn.setProperty("active", k == page_key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if page_key == "memory":
            self.refresh_memories()
        elif page_key == "settings":
            self._sync_settings_to_ui()

    def _toggle_theme_quick(self) -> None:
        self.config.theme_mode = "light" if self.config.theme_mode == "dark" else "dark"
        self.config.save()
        self.apply_theme(self.config.theme_mode)
        self.configApplied.emit(self.config)

    # ==================== 1. 对话中心 ====================
    def _build_chat_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("💬 对话中心（查看历史 / 与猫娘对话）")
        title.setObjectName("Title")
        self.chat_search = QLineEdit()
        self.chat_search.setPlaceholderText("搜索历史对话内容…")
        self.chat_search.setFixedWidth(220)
        self.chat_search.textChanged.connect(self._on_search_chat)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.chat_search)
        layout.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 左侧会话列表
        left_w = QWidget()
        ll = QVBoxLayout(left_w)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.setSpacing(8)
        btn_row = QHBoxLayout()
        btn_new = QPushButton("＋ 新建对话")
        btn_new.setProperty("role", "primary")
        btn_del = QPushButton("删除")
        btn_del.setProperty("role", "danger")
        btn_new.clicked.connect(self._new_chat_session)
        btn_del.clicked.connect(self._delete_current_session)
        btn_row.addWidget(btn_new, 1)
        btn_row.addWidget(btn_del)
        ll.addLayout(btn_row)

        self.session_list = QListWidget()
        self.session_list.currentItemChanged.connect(self._on_session_selected)
        ll.addWidget(self.session_list, 1)
        splitter.addWidget(left_w)

        # 右侧对话视图
        right_w = QWidget()
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(6, 0, 0, 0)
        rl.setSpacing(8)

        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(True)
        rl.addWidget(self.chat_view, 1)

        self.chat_hint = QLabel("提示：自动携带你的长期记忆与猫娘人设；在「设定中心」填入 Gemini API Key 即可畅聊。")
        self.chat_hint.setObjectName("SubTitle")
        rl.addWidget(self.chat_hint)

        input_row = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("和基米奈说点什么吧…（按回车发送，说“记住我喜欢…”会自动存记忆）")
        self.chat_input.returnPressed.connect(self._send_chat_message)
        self.btn_send = QPushButton("发送 ✦")
        self.btn_send.setProperty("role", "primary")
        self.btn_send.clicked.connect(self._send_chat_message)
        input_row.addWidget(self.chat_input, 1)
        input_row.addWidget(self.btn_send)
        rl.addLayout(input_row)

        splitter.addWidget(right_w)
        splitter.setSizes([230, 520])
        layout.addWidget(splitter, 1)
        return page

    def refresh_sessions(self) -> None:
        sessions = self.store.list_sessions()
        if not sessions:
            sid = self.store.create_session("初次见面")
            self.store.add_message(
                sid,
                "assistant",
                f"喵~ {self.config.user_title}你好呀！我是{self.config.pet_name}，以后我会陪你一起看 Antigravity 和 Codex 的工作进度哦✦",
            )
            sessions = self.store.list_sessions()

        self.session_list.blockSignals(True)
        self.session_list.clear()
        select_row = 0
        for idx, s in enumerate(sessions):
            ts = datetime.fromtimestamp(s["updated_at"]).strftime("%m-%d %H:%M")
            item = QListWidgetItem(f"{s['title']}\n{ts}")
            item.setData(Qt.ItemDataRole.UserRole, s["id"])
            self.session_list.addItem(item)
            if s["id"] == self._current_session_id:
                select_row = idx
        self.session_list.setCurrentRow(select_row)
        self._current_session_id = sessions[select_row]["id"]
        self.session_list.blockSignals(False)
        self._render_current_messages()

    def _new_chat_session(self) -> None:
        sid = self.store.create_session(f"对话 {datetime.now().strftime('%H:%M')}")
        self._current_session_id = sid
        self.refresh_sessions()

    def _delete_current_session(self) -> None:
        if not self._current_session_id:
            return
        self.store.delete_session(self._current_session_id)
        self._current_session_id = None
        self.refresh_sessions()

    def open_transferred_session(self, title: str, turns: list[dict]) -> None:
        """接收来自独立识图提问浮窗的对话记录，写入本地会话并切到对话页继续深聊。"""
        sid = self.store.create_session(title or "📸 截图识图对话")
        for m in turns:
            role = "user" if m.get("role") == "user" else "assistant"
            content = str(m.get("content", "")).strip()
            if content:
                self.store.add_message(sid, role, content)
        self._current_session_id = sid
        self.refresh_sessions()
        self.switch_page("chat")
        self.show()
        self.raise_()
        self.activateWindow()

    def _on_session_selected(self, current: QListWidgetItem | None, _prev) -> None:
        if current is None:
            return
        self._current_session_id = str(current.data(Qt.ItemDataRole.UserRole))
        self._render_current_messages()

    def _on_search_chat(self, text: str) -> None:
        kw = text.strip()
        if not kw:
            self._render_current_messages()
            return
        hits = self.store.search_messages(kw)
        p = get_palette(self.config.theme_mode)
        blocks = [f"<p style='color:{p['accent_gold']}'><b>搜索「{kw}」找到 {len(hits)} 条记录：</b></p>"]
        for m in hits:
            who = self.config.user_title if m["role"] == "user" else self.config.pet_name
            tstr = datetime.fromtimestamp(m["created_at"]).strftime("%Y-%m-%d %H:%M")
            blocks.append(
                f"<div style='background:{p['bg_card']};padding:8px 10px;border-radius:8px;margin-bottom:6px;'>"
                f"<small style='color:{p['text_secondary']}'>[{m['session_title']}] {who} · {tstr}</small><br/>"
                f"{str(m['content']).replace('<', '&lt;').replace(chr(10), '<br/>')}</div>"
            )
        self.chat_view.setHtml("".join(blocks))

    def _render_current_messages(self) -> None:
        if not self._current_session_id:
            self.chat_view.clear()
            return
        msgs = self.store.get_messages(self._current_session_id)
        p = get_palette(self.config.theme_mode)
        html_parts = []
        for m in msgs:
            is_user = m["role"] == "user"
            bg = p["bubble_user"] if is_user else p["bubble_pet"]
            name = self.config.user_title if is_user else f"✦ {self.config.pet_name}"
            name_color = p["accent_gold"] if is_user else p["accent_secondary"]
            tstr = datetime.fromtimestamp(m["created_at"]).strftime("%H:%M")
            safe = str(m["content"]).replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br/>")
            html_parts.append(
                f"<div style='background:{bg};border:1px solid {p['border']};border-radius:10px;padding:9px 12px;margin-bottom:8px;'>"
                f"<div style='color:{name_color};font-weight:bold;font-size:12px;margin-bottom:3px;'>{name} "
                f"<span style='color:{p['text_secondary']};font-weight:normal;'>{tstr}</span></div>"
                f"<div style='color:{p['text_primary']};line-height:1.5;'>{safe}</div></div>"
            )
        self.chat_view.setHtml("".join(html_parts))
        sb = self.chat_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _send_chat_message(self) -> None:
        text = self.chat_input.text().strip()
        if not text or not self._current_session_id:
            return
        if self._chat_worker and self._chat_worker.isRunning():
            return

        self.chat_input.clear()
        self.store.add_message(self._current_session_id, "user", text)

        # 如果是第一条用户消息，自动更新会话标题
        msgs = self.store.get_messages(self._current_session_id)
        user_msgs = [m for m in msgs if m["role"] == "user"]
        if len(user_msgs) == 1:
            self.store.rename_session(self._current_session_id, text[:16])

        # 自动提取显式记忆
        if self.config.auto_extract_memory:
            cands = extract_candidate_memories(text)
            for content, cat in cands:
                self.store.add_memory(content, category=cat)
            if cands:
                self.chat_hint.setText(f"✦ 已自动记住新记忆：「{cands[0][0]}」（可在记忆管理查看或编辑）")

        self.refresh_sessions()
        self.btn_send.setEnabled(False)
        self.btn_send.setText("思考中…")
        self.chatActivityChanged.emit(True)

        memories = self.store.list_memories()
        self._chat_worker = _ChatWorker(self.config, self._current_session_id, msgs, memories)
        self._chat_worker.finishedReply.connect(self._on_chat_reply)
        self._chat_worker.start()

    def _on_chat_reply(self, session_id: str, reply: str) -> None:
        self.store.add_message(session_id, "assistant", reply)
        self.btn_send.setEnabled(True)
        self.btn_send.setText("发送 ✦")
        self.chatActivityChanged.emit(False)
        self.refresh_sessions()

    # ==================== 2. 记忆管理 ====================
    def _build_memory_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("🧠 长期记忆管理")
        title.setObjectName("Title")
        self.chk_auto_mem = QCheckBox("对话时自动提炼记忆")
        self.chk_auto_mem.setChecked(self.config.auto_extract_memory)
        self.chk_auto_mem.toggled.connect(self._on_auto_mem_toggled)
        self.mem_search = QLineEdit()
        self.mem_search.setPlaceholderText("筛选记忆…")
        self.mem_search.setFixedWidth(180)
        self.mem_search.textChanged.connect(lambda _t: self.refresh_memories())
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.chk_auto_mem)
        top.addWidget(self.mem_search)
        layout.addLayout(top)

        # 新增/编辑区
        add_card = QFrame()
        add_card.setObjectName("Card")
        al = QHBoxLayout(add_card)
        al.setContentsMargins(10, 10, 10, 10)
        self.mem_cat = QComboBox()
        self.mem_cat.addItems(["通用", "称呼", "偏好", "开发习惯", "约定"])
        self.mem_input = QLineEdit()
        self.mem_input.setPlaceholderText("输入想让基米奈记住的信息（例如：偏好 Python + PySide6 开发）")
        self.mem_pin = QCheckBox("置顶")
        btn_add = QPushButton("＋ 添加记忆")
        btn_add.setProperty("role", "primary")
        btn_add.clicked.connect(self._add_memory)
        al.addWidget(self.mem_cat)
        al.addWidget(self.mem_input, 1)
        al.addWidget(self.mem_pin)
        al.addWidget(btn_add)
        layout.addWidget(add_card)

        self.memory_list = QListWidget()
        layout.addWidget(self.memory_list, 1)

        ops = QHBoxLayout()
        btn_edit = QPushButton("✏️ 修改选中记忆")
        btn_pin_toggle = QPushButton("📌 切换置顶")
        btn_del = QPushButton("🗑️ 删除选中")
        btn_del.setProperty("role", "danger")
        btn_edit.clicked.connect(self._edit_selected_memory)
        btn_pin_toggle.clicked.connect(self._toggle_pin_memory)
        btn_del.clicked.connect(self._delete_selected_memory)
        ops.addWidget(btn_edit)
        ops.addWidget(btn_pin_toggle)
        ops.addStretch(1)
        ops.addWidget(btn_del)
        layout.addLayout(ops)
        return page

    def _on_auto_mem_toggled(self, checked: bool) -> None:
        self.config.auto_extract_memory = checked
        self.config.save()

    def refresh_memories(self) -> None:
        self.memory_list.clear()
        items = self.store.list_memories(self.mem_search.text())
        for m in items:
            pin_icon = "📌 " if m["pinned"] else "✦ "
            text = f"{pin_icon}[{m['category']}] {m['content']}"
            li = QListWidgetItem(text)
            li.setData(Qt.ItemDataRole.UserRole, m)
            self.memory_list.addItem(li)

    def _add_memory(self) -> None:
        content = self.mem_input.text().strip()
        if not content:
            return
        self.store.add_memory(content, category=self.mem_cat.currentText(), pinned=self.mem_pin.isChecked())
        self.mem_input.clear()
        self.mem_pin.setChecked(False)
        self.refresh_memories()

    def _selected_memory(self) -> dict | None:
        item = self.memory_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _edit_selected_memory(self) -> None:
        m = self._selected_memory()
        if not m:
            return
        from PySide6.QtWidgets import QInputDialog

        new_text, ok = QInputDialog.getText(self, "编辑记忆", "修改记忆内容：", text=m["content"])
        if ok and new_text.strip():
            self.store.update_memory(m["id"], new_text.strip(), m["category"], bool(m["pinned"]))
            self.refresh_memories()

    def _toggle_pin_memory(self) -> None:
        m = self._selected_memory()
        if not m:
            return
        self.store.update_memory(m["id"], m["content"], m["category"], not bool(m["pinned"]))
        self.refresh_memories()

    def _delete_selected_memory(self) -> None:
        m = self._selected_memory()
        if not m:
            return
        self.store.delete_memory(m["id"])
        self.refresh_memories()

    # ==================== 3. 设定中心 ====================
    def _build_settings_page(self) -> QWidget:
        outer = QWidget()
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(16, 16, 16, 16)
        outer_layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("⚙️ 设定中心（人设 / 猫咪闲置概率 / 监控 / 主题 / 素材与音效）")
        title.setObjectName("Title")
        btn_save = QPushButton("💾 保存并立即生效")
        btn_save.setProperty("role", "primary")
        btn_save.clicked.connect(self._save_settings_from_ui)
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(btn_save)
        outer_layout.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setSpacing(12)

        # ---- 卡片 A：角色与主题 ----
        card_persona = self._make_section("✦ 角色人设与星空主题")
        fp = QFormLayout()
        self.ed_pet_name = QLineEdit()
        self.ed_user_title = QLineEdit()
        self.cb_theme = QComboBox()
        self.cb_theme.addItem("星空深色（三视图午夜星裙紫蓝）", "dark")
        self.cb_theme.addItem("柔雾浅色（三视图梦幻紫粉月白）", "light")
        self.ed_prompt = QPlainTextEdit()
        self.ed_prompt.setFixedHeight(84)
        fp.addRow("桌宠名字：", self.ed_pet_name)
        fp.addRow("对你的称呼：", self.ed_user_title)
        fp.addRow("界面主题：", self.cb_theme)
        fp.addRow("人设 Prompt：", self.ed_prompt)
        card_persona.layout().addLayout(fp)
        bl.addWidget(card_persona)

        # ---- 卡片 B：桌宠交互、贴边、全屏选项、自启 & 猫咪闲置概率 ----
        card_behavior = self._make_section("🐱 桌宠交互、猫咪闲置概率与系统选项")
        fb = QFormLayout()

        size_row = QHBoxLayout()
        self.sl_size = QSlider(Qt.Orientation.Horizontal)
        self.sl_size.setRange(100, 480)
        self.sp_size = QSpinBox()
        self.sp_size.setRange(100, 480)
        self.sp_size.setSuffix(" px")
        self.sl_size.valueChanged.connect(self._on_size_slider_changed)
        self.sp_size.valueChanged.connect(self._on_size_spin_changed)
        size_row.addWidget(self.sl_size, 1)
        size_row.addWidget(self.sp_size)
        self.chk_top = QCheckBox("桌宠窗口置顶显示")
        self.chk_edge = QCheckBox("开启屏幕左右边缘「贴边探头收纳」")
        self.chk_chase = QCheckBox("允许闲置时「追鼠标光标」（仅视觉互动，不抢点击）")
        self.chk_autostart = QCheckBox("Windows 开机自动启动")

        self.cb_fullscreen = QComboBox()
        self.cb_fullscreen.addItem("不隐藏（保留桌宠，适合后续游戏/视频陪伴）", "off")
        self.cb_fullscreen.addItem("全屏时仅隐藏状态卡片，保留猫娘", "card_only")
        self.cb_fullscreen.addItem("全屏游戏/视频时自动隐退（只留托盘）", "hide_all")

        self.sp_idle_interval = QSpinBox()
        self.sp_idle_interval.setRange(6, 180)
        self.sp_idle_interval.setSuffix(" 秒")

        fb.addRow("猫娘尺寸（可实时预览）：", size_row)
        fb.addRow("置顶与收纳：", self.chk_top)
        fb.addRow("", self.chk_edge)
        fb.addRow("", self.chk_chase)
        fb.addRow("全屏模式选项：", self.cb_fullscreen)
        fb.addRow("开机自启：", self.chk_autostart)
        fb.addRow("闲置触发间隔：", self.sp_idle_interval)

        self.weight_sliders: dict[str, tuple[QSlider, QLabel]] = {}
        weight_labels = [
            ("sleep", "趴地上睡觉权重"),
            ("scratch", "像猫一样搔痒权重"),
            ("lick_paw", "像猫一样舔爪子权重"),
            ("wander", "自主屏幕移动权重"),
            ("chase_cursor", "追鼠标光标权重"),
        ]
        for key, label in weight_labels:
            row = QHBoxLayout()
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            val_lbl = QLabel("20")
            val_lbl.setFixedWidth(32)
            slider.valueChanged.connect(lambda v, l=val_lbl: l.setText(str(v)))
            row.addWidget(slider, 1)
            row.addWidget(val_lbl)
            fb.addRow(label + "：", row)
            self.weight_sliders[key] = (slider, val_lbl)

        hiss_row = QHBoxLayout()
        self.sl_hiss_chance = QSlider(Qt.Orientation.Horizontal)
        self.sl_hiss_chance.setRange(0, 100)
        self.lbl_hiss_chance = QLabel("12%")
        self.lbl_hiss_chance.setFixedWidth(40)
        self.sl_hiss_chance.valueChanged.connect(self._on_hiss_chance_changed)
        hiss_row.addWidget(self.sl_hiss_chance, 1)
        hiss_row.addWidget(self.lbl_hiss_chance)
        fb.addRow("隐藏「小猫哈气」触发概率（摸头/移动）：", hiss_row)

        self.chk_music = QCheckBox("开启本地音乐软件检测（网易云/QQ音乐/汽水/Spotify等，自动拿出小音箱摇头并显示曲目）")
        self.chk_music.toggled.connect(self._on_music_monitor_toggled)
        fb.addRow("本地听歌联动：", self.chk_music)

        self.chk_hotkey = QCheckBox("启用全局区域截图识图快捷键（任意窗口按下即可框选识图提问）")
        self.chk_hotkey.toggled.connect(self._on_hotkey_ui_changed)
        hk_row = QHBoxLayout()
        self.key_screenshot = QKeySequenceEdit()
        self.key_screenshot.setMaximumSequenceLength(1)
        self.key_screenshot.editingFinished.connect(self._on_hotkey_ui_changed)
        btn_reset_hk = QPushButton("默认 Ctrl+Shift+A")
        btn_reset_hk.clicked.connect(self._reset_default_hotkey)
        btn_test_shot = QPushButton("📸 立即截图识图")
        btn_test_shot.clicked.connect(self.screenshotRequested.emit)
        hk_row.addWidget(self.key_screenshot, 1)
        hk_row.addWidget(btn_reset_hk)
        hk_row.addWidget(btn_test_shot)
        self.lbl_hotkey_status = QLabel("未绑定")
        self.lbl_hotkey_status.setObjectName("SubTitle")
        fb.addRow("区域截图识图：", self.chk_hotkey)
        fb.addRow("绑定快捷键：", hk_row)
        fb.addRow("快捷键状态：", self.lbl_hotkey_status)

        card_behavior.layout().addLayout(fb)
        bl.addWidget(card_behavior)

        # ---- 卡片 C：双引擎监控（Antigravity + Codex）与 Codex 额度 ----
        card_mon = self._make_section("💻 双引擎进度监控、Antigravity Token 与 Codex 额度")
        fm = QFormLayout()
        self.chk_ag = QCheckBox("开启 Antigravity 工作进度检测与纯本地今日/累计 Token 统计")
        self.ed_ag_dir = QLineEdit()
        self.chk_codex = QCheckBox("开启 Codex 工作进度检测")
        self.ed_codex_dir = QLineEdit()
        self.chk_codex_quota = QCheckBox("开启 Codex 五小时上限与每周剩余额度百分比查询")
        self.ed_codex_cli = QLineEdit()
        self.ed_codex_cli.setPlaceholderText("留空自动查找本机 codex.exe / codex.cmd")
        self.sp_quota_interval = QSpinBox()
        self.sp_quota_interval.setRange(30, 600)
        self.sp_quota_interval.setSuffix(" 秒")

        q_test_row = QHBoxLayout()
        self.btn_test_quota = QPushButton("🔄 立即查询 Codex 额度")
        self.btn_test_quota.clicked.connect(self.quotaRefreshRequested.emit)
        self.codex_quota_status_lbl = QLabel("点击右侧或等待自动刷新读取")
        self.codex_quota_status_lbl.setObjectName("SubTitle")
        q_test_row.addWidget(self.btn_test_quota)
        q_test_row.addWidget(self.codex_quota_status_lbl, 1)

        fm.addRow(self.chk_ag)
        fm.addRow("Antigravity 目录：", self._dir_picker_row(self.ed_ag_dir))
        fm.addRow(self.chk_codex)
        fm.addRow("Codex 会话目录：", self._dir_picker_row(self.ed_codex_dir))
        fm.addRow(self.chk_codex_quota)
        fm.addRow("Codex CLI 路径：", self._file_picker_row(self.ed_codex_cli))
        fm.addRow("额度刷新间隔：", self.sp_quota_interval)
        fm.addRow("额度状态：", q_test_row)
        card_mon.layout().addLayout(fm)
        bl.addWidget(card_mon)

        # ---- 卡片 D：内置对话与识图模型配置 ----
        card_llm = self._make_section("✨ 内置对话与识图模型配置（Gemini / DeepSeek / 兼容接口）")
        fl = QFormLayout()
        self.cb_provider = QComboBox()
        for key, meta in LLM_PROVIDER_PRESETS.items():
            self.cb_provider.addItem(str(meta["label"]), key)
        self.cb_provider.currentIndexChanged.connect(self._on_llm_provider_changed)

        self.ed_api_key = QLineEdit()
        self.ed_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_api_key.setPlaceholderText("填入你的 API Key（仅保存在本机配置）")
        self.ed_base_url = QLineEdit()
        self.ed_base_url.setPlaceholderText("切换服务商会自动填入默认地址，也可按需修改")

        model_row = QHBoxLayout()
        self.cb_model = QComboBox()
        self.cb_model.setEditable(True)
        self.cb_model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        if self.cb_model.lineEdit() is not None:
            self.cb_model.lineEdit().setPlaceholderText("直接下拉选择预设，也可手动输入自定义模型名")
        self.btn_fetch_models = QPushButton("🔄 拉取可用模型")
        self.btn_fetch_models.setToolTip("填写 API Key 后，在线拉取该接口可用的模型列表到下拉选项")
        self.btn_fetch_models.clicked.connect(lambda: self._fetch_models_async("chat"))
        model_row.addWidget(self.cb_model, 1)
        model_row.addWidget(self.btn_fetch_models)

        self.lbl_llm_tip = QLabel("")
        self.lbl_llm_tip.setObjectName("SubTitle")
        self.lbl_llm_tip.setWordWrap(True)
        self.lbl_llm_tip.hide()

        fl.addRow("接口服务商：", self.cb_provider)
        fl.addRow("API Key：", self.ed_api_key)
        fl.addRow("Base URL：", self.ed_base_url)
        fl.addRow("模型名称：", model_row)
        fl.addRow("", self.lbl_llm_tip)

        # 可选：独立的截图识图模型配置（主对话用 DeepSeek 纯文本模型时可单独配 Gemini / Qwen-VL / GLM-4V）
        self.chk_vision_separate = QCheckBox("截图识图使用独立模型配置（主对话用 DeepSeek 等纯文本模型时推荐开启）")
        self.chk_vision_separate.toggled.connect(self._on_vision_separate_toggled)
        fl.addRow("截图识图：", self.chk_vision_separate)

        self.vision_cfg_box = QWidget()
        vfl = QFormLayout(self.vision_cfg_box)
        vfl.setContentsMargins(10, 6, 0, 2)
        self.cb_vision_provider = QComboBox()
        for key, meta in VISION_PROVIDER_PRESETS.items():
            self.cb_vision_provider.addItem(str(meta["label"]), key)
        self.cb_vision_provider.currentIndexChanged.connect(self._on_vision_provider_changed)

        self.ed_vision_api_key = QLineEdit()
        self.ed_vision_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_vision_api_key.setPlaceholderText("填入支持识图的 API Key（Gemini / OpenAI / 硅基流动 / 智谱等）")
        self.ed_vision_base_url = QLineEdit()
        self.ed_vision_base_url.setPlaceholderText("切换服务商会自动填入默认地址")

        vmodel_row = QHBoxLayout()
        self.cb_vision_model = QComboBox()
        self.cb_vision_model.setEditable(True)
        self.cb_vision_model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.btn_fetch_vision_models = QPushButton("🔄 拉取可用模型")
        self.btn_fetch_vision_models.clicked.connect(lambda: self._fetch_models_async("vision"))
        vmodel_row.addWidget(self.cb_vision_model, 1)
        vmodel_row.addWidget(self.btn_fetch_vision_models)

        vfl.addRow("识图服务商：", self.cb_vision_provider)
        vfl.addRow("识图 Key：", self.ed_vision_api_key)
        vfl.addRow("识图地址：", self.ed_vision_base_url)
        vfl.addRow("识图模型：", vmodel_row)
        self.vision_cfg_box.hide()

        card_llm.layout().addLayout(fl)
        card_llm.layout().addWidget(self.vision_cfg_box)
        bl.addWidget(card_llm)

        # ---- 卡片 E：动画素材包与后期音效/语音槽位 ----
        card_assets = self._make_section("🎨 动画素材包与后期音效/语音槽位")
        fa = QVBoxLayout()
        row_a = QHBoxLayout()
        self.assets_status_lbl = QLabel()
        self.cb_quality = QComboBox()
        self.cb_quality.addItem("轻量画质 (512px)", "light")
        self.cb_quality.addItem("高清画质 (720px)", "hd")
        btn_reload = QPushButton("🔄 热重载动作包")
        btn_open_raw = QPushButton("📂 打开原料目录 assets/raw")
        btn_reload.clicked.connect(self._on_reload_assets)
        btn_open_raw.clicked.connect(self._open_assets_dir)
        row_a.addWidget(self.assets_status_lbl, 1)
        row_a.addWidget(self.cb_quality)
        row_a.addWidget(btn_reload)
        row_a.addWidget(btn_open_raw)
        fa.addLayout(row_a)

        self.chk_audio = QCheckBox("启用音效与语音播报（空槽位自动静音，后期填充后立即生效）")
        self.chk_audio.toggled.connect(self._on_audio_enabled_toggled)
        fa.addWidget(self.chk_audio)

        vol_row = QHBoxLayout()
        vol_lbl_title = QLabel("内置音量大小：")
        self.sl_volume = QSlider(Qt.Orientation.Horizontal)
        self.sl_volume.setRange(0, 100)
        self.lbl_volume = QLabel("70%")
        self.lbl_volume.setFixedWidth(42)
        self.sl_volume.valueChanged.connect(self._on_volume_slider_changed)
        vol_row.addWidget(vol_lbl_title)
        vol_row.addWidget(self.sl_volume, 1)
        vol_row.addWidget(self.lbl_volume)
        fa.addLayout(vol_row)

        audio_form = QFormLayout()
        self.audio_slot_labels: dict[str, QLabel] = {}
        for slot, desc in AUDIO_SLOTS.items():
            sr = QHBoxLayout()
            lbl = QLabel("（未填充）")
            lbl.setObjectName("SubTitle")
            btn_pick = QPushButton("选择音频")
            btn_test = QPushButton("试听")
            btn_clear = QPushButton("清空")
            btn_pick.clicked.connect(lambda _=False, s=slot: self._pick_audio_slot(s))
            btn_test.clicked.connect(lambda _=False, s=slot: self.audio.play(s))
            btn_clear.clicked.connect(lambda _=False, s=slot: self._clear_audio_slot(s))
            sr.addWidget(lbl, 1)
            sr.addWidget(btn_pick)
            sr.addWidget(btn_test)
            sr.addWidget(btn_clear)
            audio_form.addRow(desc + "：", sr)
            self.audio_slot_labels[slot] = lbl
        fa.addLayout(audio_form)
        card_assets.layout().addLayout(fa)
        bl.addWidget(card_assets)

        bl.addStretch(1)
        scroll.setWidget(body)
        outer_layout.addWidget(scroll, 1)
        self._sync_settings_to_ui()
        return outer

    def _make_section(self, title: str) -> QFrame:
        frame = QFrame()
        frame.setObjectName("Card")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lbl = QLabel(title)
        lbl.setStyleSheet("font-size: 14px; font-weight: 700;")
        lay.addWidget(lbl)
        return frame

    def _dir_picker_row(self, line_edit: QLineEdit) -> QWidget:
        w = QWidget()
        hl = QHBoxLayout(w)
        hl.setContentsMargins(0, 0, 0, 0)
        btn = QPushButton("浏览…")
        btn.clicked.connect(lambda: self._browse_dir(line_edit))
        hl.addWidget(line_edit, 1)
        hl.addWidget(btn)
        return w

    def _file_picker_row(self, line_edit: QLineEdit) -> QWidget:
        w = QWidget()
        hl = QHBoxLayout(w)
        hl.setContentsMargins(0, 0, 0, 0)
        btn = QPushButton("选择文件…")
        btn.clicked.connect(lambda: self._browse_file(line_edit))
        hl.addWidget(line_edit, 1)
        hl.addWidget(btn)
        return w

    def _browse_file(self, target: QLineEdit) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "选择 Codex 可执行文件", target.text() or str(Path.home()), "可执行文件 (*.exe *.cmd *.bat);;所有文件 (*.*)"
        )
        if chosen:
            target.setText(chosen)

    def _on_size_slider_changed(self, value: int) -> None:
        self.sp_size.blockSignals(True)
        self.sp_size.setValue(value)
        self.sp_size.blockSignals(False)
        self.petSizePreviewRequested.emit(value)

    def _on_size_spin_changed(self, value: int) -> None:
        self.sl_size.blockSignals(True)
        self.sl_size.setValue(value)
        self.sl_size.blockSignals(False)
        self.petSizePreviewRequested.emit(value)

    def _on_hiss_chance_changed(self, value: int) -> None:
        v = max(0, min(100, int(value)))
        self.lbl_hiss_chance.setText(f"{v}%")
        self.config.hiss_trigger_chance = v
        self.config.save()

    def _on_audio_enabled_toggled(self, checked: bool) -> None:
        self.audio.enabled = bool(checked)
        self.config.audio_enabled = bool(checked)
        self.config.save()
        if not checked:
            self.audio.stop()

    def _on_volume_slider_changed(self, value: int) -> None:
        v = max(0, min(100, int(value)))
        self.lbl_volume.setText(f"{v}%")
        vol = round(v / 100.0, 2)
        self.audio.set_volume(vol)
        self.config.audio_volume = vol
        self.config.save()

    def _on_music_monitor_toggled(self, checked: bool) -> None:
        self.config.music_monitor_enabled = bool(checked)
        self.config.save()
        self.musicMonitorToggled.emit(bool(checked))

    def _on_hotkey_ui_changed(self, *_args) -> None:
        seq = self.key_screenshot.keySequence().toString(QKeySequence.SequenceFormat.PortableText).strip()
        enabled = self.chk_hotkey.isChecked()
        self.config.screenshot_hotkey = seq
        self.config.screenshot_hotkey_enabled = enabled
        self.config.save()
        self.hotkeyConfigChanged.emit(seq, enabled)

    def _reset_default_hotkey(self) -> None:
        self.key_screenshot.setKeySequence(QKeySequence("Ctrl+Shift+A"))
        self._on_hotkey_ui_changed()

    def set_hotkey_status(self, ok: bool, message: str) -> None:
        color = "#7CE8A5" if ok else "#FF7A90"
        self.lbl_hotkey_status.setStyleSheet(f"color: {color}; font-weight: 600;")
        self.lbl_hotkey_status.setText(message)

    def _populate_model_combo(self, combo: QComboBox, models: list[str], current_value: str) -> None:
        combo.blockSignals(True)
        combo.clear()
        seen: set[str] = set()
        for m in models:
            m = m.strip()
            if m and m not in seen:
                combo.addItem(m)
                seen.add(m)
        val = (current_value or "").strip()
        if val:
            if val not in seen:
                combo.insertItem(0, val)
            combo.setCurrentText(val)
        elif combo.count() > 0:
            combo.setCurrentIndex(0)
        combo.blockSignals(False)

    def _update_llm_tip(self, provider: str) -> None:
        if provider == "deepseek":
            self.lbl_llm_tip.setText(
                "💡 DeepSeek 官方接口支持文字对话与记忆（deepseek-chat / deepseek-reasoner），暂不支持直接传图；"
                "如需使用 Ctrl+Shift+A 截图识图，请勾选下方「截图识图使用独立模型配置」。"
            )
            self.lbl_llm_tip.show()
        else:
            self.lbl_llm_tip.hide()

    def _on_llm_provider_changed(self, _index: int = -1) -> None:
        provider = str(self.cb_provider.currentData() or "gemini")
        preset = LLM_PROVIDER_PRESETS.get(provider, LLM_PROVIDER_PRESETS["gemini"])
        known_urls = {str(v["base_url"]).rstrip("/") for v in LLM_PROVIDER_PRESETS.values()}
        cur_url = self.ed_base_url.text().strip().rstrip("/")
        if not cur_url or cur_url in known_urls or provider in ("gemini", "deepseek"):
            self.ed_base_url.setText(str(preset["base_url"]))
        self._populate_model_combo(self.cb_model, list(preset["models"]), str(preset["default_model"]))
        self._update_llm_tip(provider)

    def _on_vision_provider_changed(self, _index: int = -1) -> None:
        provider = str(self.cb_vision_provider.currentData() or "gemini")
        preset = VISION_PROVIDER_PRESETS.get(provider, VISION_PROVIDER_PRESETS["gemini"])
        known_urls = {str(v["base_url"]).rstrip("/") for v in VISION_PROVIDER_PRESETS.values()}
        cur_url = self.ed_vision_base_url.text().strip().rstrip("/")
        if not cur_url or cur_url in known_urls or provider == "gemini":
            self.ed_vision_base_url.setText(str(preset["base_url"]))
        self._populate_model_combo(self.cb_vision_model, list(preset["models"]), str(preset["default_model"]))

    def _on_vision_separate_toggled(self, checked: bool) -> None:
        self.vision_cfg_box.setVisible(bool(checked))

    def _fetch_models_async(self, target_tag: str) -> None:
        if self._model_fetch_worker is not None and self._model_fetch_worker.isRunning():
            return
        if target_tag == "vision":
            provider = str(self.cb_vision_provider.currentData() or "gemini")
            base_url = self.ed_vision_base_url.text().strip()
            api_key = self.ed_vision_api_key.text().strip()
            btn = self.btn_fetch_vision_models
        else:
            provider = str(self.cb_provider.currentData() or "gemini")
            base_url = self.ed_base_url.text().strip()
            api_key = self.ed_api_key.text().strip()
            btn = self.btn_fetch_models

        if not api_key:
            QMessageBox.information(self, "提示", "请先填写 API Key，再点击「拉取可用模型」喵~")
            return
        btn.setEnabled(False)
        btn.setText("⏳ 拉取中...")
        self._model_fetch_worker = _ModelFetchWorker(target_tag, provider, base_url, api_key)
        self._model_fetch_worker.finishedFetch.connect(self._on_models_fetched)
        self._model_fetch_worker.start()

    def _on_models_fetched(self, target_tag: str, ok: bool, models: list, message: str) -> None:
        if target_tag == "vision":
            btn = self.btn_fetch_vision_models
            combo = self.cb_vision_model
        else:
            btn = self.btn_fetch_models
            combo = self.cb_model
        btn.setEnabled(True)
        btn.setText("🔄 拉取可用模型")
        if ok and models:
            cur = combo.currentText().strip()
            self._populate_model_combo(combo, [str(x) for x in models], cur if cur in models else str(models[0]))
            QMessageBox.information(self, "拉取成功", f"{message}，现在可以直接在下拉框里选择啦喵~")
        else:
            QMessageBox.warning(self, "拉取失败", message or "未能获取到可用模型列表。")

    def _browse_dir(self, target: QLineEdit) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "选择日志目录", target.text() or str(Path.home()))
        if chosen:
            target.setText(chosen)

    def _sync_settings_to_ui(self) -> None:
        c = self.config
        self.ed_pet_name.setText(c.pet_name)
        self.ed_user_title.setText(c.user_title)
        self.cb_theme.setCurrentIndex(0 if c.theme_mode == "dark" else 1)
        self.ed_prompt.setPlainText(c.personality_prompt)

        self.sl_size.blockSignals(True)
        self.sp_size.blockSignals(True)
        self.sl_size.setValue(c.pet_size)
        self.sp_size.setValue(c.pet_size)
        self.sl_size.blockSignals(False)
        self.sp_size.blockSignals(False)
        self.chk_top.setChecked(c.always_on_top)
        self.chk_edge.setChecked(c.enable_edge_dock)
        self.chk_chase.setChecked(c.enable_chase_cursor)
        self.chk_autostart.setChecked(is_autostart_enabled())

        fs_idx = max(0, self.cb_fullscreen.findData(c.fullscreen_mode))
        self.cb_fullscreen.setCurrentIndex(fs_idx)
        self.sp_idle_interval.setValue(c.idle_interval_sec)

        for key, (slider, lbl) in self.weight_sliders.items():
            val = int(getattr(c.idle_weights, key, 20))
            slider.setValue(val)
            lbl.setText(str(val))
        hiss_v = max(0, min(100, int(getattr(c, "hiss_trigger_chance", 12))))
        self.sl_hiss_chance.blockSignals(True)
        self.sl_hiss_chance.setValue(hiss_v)
        self.sl_hiss_chance.blockSignals(False)
        self.lbl_hiss_chance.setText(f"{hiss_v}%")

        self.chk_music.blockSignals(True)
        self.chk_music.setChecked(bool(getattr(c, "music_monitor_enabled", True)))
        self.chk_music.blockSignals(False)
        self.chk_hotkey.blockSignals(True)
        self.chk_hotkey.setChecked(bool(getattr(c, "screenshot_hotkey_enabled", True)))
        self.chk_hotkey.blockSignals(False)
        self.key_screenshot.blockSignals(True)
        self.key_screenshot.setKeySequence(QKeySequence(str(getattr(c, "screenshot_hotkey", "Ctrl+Shift+A"))))
        self.key_screenshot.blockSignals(False)

        self.chk_ag.setChecked(c.monitor_antigravity)
        self.ed_ag_dir.setText(c.antigravity_brain_dir)
        self.chk_codex.setChecked(c.monitor_codex)
        self.ed_codex_dir.setText(c.codex_sessions_dir)
        self.chk_codex_quota.setChecked(c.codex_quota_enabled)
        self.ed_codex_cli.setText(c.codex_cli_path)
        self.sp_quota_interval.setValue(max(30, min(600, int(c.codex_quota_interval_sec))))

        self.cb_provider.blockSignals(True)
        p_idx = self.cb_provider.findData(c.llm_provider)
        if p_idx < 0:
            p_idx = 0
        self.cb_provider.setCurrentIndex(p_idx)
        self.cb_provider.blockSignals(False)
        p_key = str(self.cb_provider.currentData() or "gemini")
        p_preset = LLM_PROVIDER_PRESETS.get(p_key, LLM_PROVIDER_PRESETS["gemini"])
        self.ed_api_key.setText(c.llm_api_key)
        self.ed_base_url.setText(c.llm_base_url or str(p_preset["base_url"]))
        self._populate_model_combo(self.cb_model, list(p_preset["models"]), c.llm_model or str(p_preset["default_model"]))
        self._update_llm_tip(p_key)

        self.chk_vision_separate.blockSignals(True)
        v_sep = bool(getattr(c, "vision_separate_enabled", False))
        self.chk_vision_separate.setChecked(v_sep)
        self.chk_vision_separate.blockSignals(False)
        self.vision_cfg_box.setVisible(v_sep)

        self.cb_vision_provider.blockSignals(True)
        vp_idx = self.cb_vision_provider.findData(getattr(c, "vision_provider", "gemini"))
        if vp_idx < 0:
            vp_idx = 0
        self.cb_vision_provider.setCurrentIndex(vp_idx)
        self.cb_vision_provider.blockSignals(False)
        vp_key = str(self.cb_vision_provider.currentData() or "gemini")
        vp_preset = VISION_PROVIDER_PRESETS.get(vp_key, VISION_PROVIDER_PRESETS["gemini"])
        self.ed_vision_api_key.setText(str(getattr(c, "vision_api_key", "")))
        self.ed_vision_base_url.setText(str(getattr(c, "vision_base_url", "")) or str(vp_preset["base_url"]))
        self._populate_model_combo(
            self.cb_vision_model,
            list(vp_preset["models"]),
            str(getattr(c, "vision_model", "")) or str(vp_preset["default_model"]),
        )

        self.cb_quality.setCurrentIndex(0 if c.quality_tier == "light" else 1)
        self.chk_audio.blockSignals(True)
        self.chk_audio.setChecked(c.audio_enabled)
        self.chk_audio.blockSignals(False)
        vol_pct = max(0, min(100, int(round(float(getattr(c, "audio_volume", 0.7)) * 100))))
        self.sl_volume.blockSignals(True)
        self.sl_volume.setValue(vol_pct)
        self.sl_volume.blockSignals(False)
        self.lbl_volume.setText(f"{vol_pct}%")
        self._refresh_asset_and_audio_status()

    def _refresh_asset_and_audio_status(self) -> None:
        count = len(self.library.available_action_ids())
        self.assets_status_lbl.setText(f"已加载动画动作：{count} 个（未生成动作自动使用基准立绘微动效）")
        for slot, lbl in self.audio_slot_labels.items():
            resolved = self.audio.resolve_slot(slot)
            lbl.setText(resolved.name if resolved else "（未填充，保持静音）")

    def _pick_audio_slot(self, slot: str) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择音效或语音文件", str(assets_dir() / "audio"), "音频文件 (*.wav *.mp3 *.ogg)"
        )
        if file_path:
            self.audio.bind_slot(slot, file_path)
            self._refresh_asset_and_audio_status()

    def _clear_audio_slot(self, slot: str) -> None:
        self.audio.bind_slot(slot, "")
        self._refresh_asset_and_audio_status()

    def _open_assets_dir(self) -> None:
        raw = assets_dir() / "raw"
        target = raw if raw.is_dir() else assets_dir()
        target.mkdir(parents=True, exist_ok=True)
        os.startfile(str(target))

    def _on_reload_assets(self) -> None:
        tier = str(self.cb_quality.currentData())
        self.config.quality_tier = tier
        self.config.save()
        count = self.library.reload(tier)
        self._refresh_asset_and_audio_status()
        self.assetsReloadRequested.emit()
        QMessageBox.information(self, "热重载完成", f"已重新加载动画素材包，当前就绪动作数：{count}")

    def _save_settings_from_ui(self) -> None:
        c = self.config
        c.pet_name = self.ed_pet_name.text().strip() or "基米奈"
        c.user_title = self.ed_user_title.text().strip() or "主人"
        c.theme_mode = str(self.cb_theme.currentData())
        c.personality_prompt = self.ed_prompt.toPlainText().strip() or c.personality_prompt

        c.pet_size = int(self.sp_size.value())
        c.always_on_top = self.chk_top.isChecked()
        c.enable_edge_dock = self.chk_edge.isChecked()
        c.enable_chase_cursor = self.chk_chase.isChecked()
        c.fullscreen_mode = str(self.cb_fullscreen.currentData())
        c.idle_interval_sec = int(self.sp_idle_interval.value())

        for key, (slider, _lbl) in self.weight_sliders.items():
            setattr(c.idle_weights, key, int(slider.value()))
        c.hiss_trigger_chance = int(self.sl_hiss_chance.value())
        c.music_monitor_enabled = self.chk_music.isChecked()
        c.screenshot_hotkey_enabled = self.chk_hotkey.isChecked()
        c.screenshot_hotkey = self.key_screenshot.keySequence().toString(QKeySequence.SequenceFormat.PortableText).strip()

        c.monitor_antigravity = self.chk_ag.isChecked()
        c.antigravity_brain_dir = self.ed_ag_dir.text().strip()
        c.monitor_codex = self.chk_codex.isChecked()
        c.codex_sessions_dir = self.ed_codex_dir.text().strip()
        c.codex_quota_enabled = self.chk_codex_quota.isChecked()
        c.codex_cli_path = self.ed_codex_cli.text().strip()
        c.codex_quota_interval_sec = int(self.sp_quota_interval.value())

        c.llm_provider = str(self.cb_provider.currentData() or "gemini")
        p_preset = LLM_PROVIDER_PRESETS.get(c.llm_provider, LLM_PROVIDER_PRESETS["gemini"])
        c.llm_api_key = self.ed_api_key.text().strip()
        c.llm_base_url = self.ed_base_url.text().strip() or str(p_preset["base_url"])
        c.llm_model = self.cb_model.currentText().strip() or str(p_preset["default_model"])

        c.vision_separate_enabled = self.chk_vision_separate.isChecked()
        c.vision_provider = str(self.cb_vision_provider.currentData() or "gemini")
        vp_preset = VISION_PROVIDER_PRESETS.get(c.vision_provider, VISION_PROVIDER_PRESETS["gemini"])
        c.vision_api_key = self.ed_vision_api_key.text().strip()
        c.vision_base_url = self.ed_vision_base_url.text().strip() or str(vp_preset["base_url"])
        c.vision_model = self.cb_vision_model.currentText().strip() or str(vp_preset["default_model"])

        c.quality_tier = str(self.cb_quality.currentData())
        c.audio_enabled = self.chk_audio.isChecked()
        c.audio_volume = round(self.sl_volume.value() / 100.0, 2)

        # 应用开机自启
        want_auto = self.chk_autostart.isChecked()
        ok, msg = set_autostart(want_auto)
        if ok:
            c.autostart_enabled = want_auto
        else:
            QMessageBox.warning(self, "开机自启提示", msg)

        c.save()
        self.brand_title.setText(c.pet_name)
        self.setWindowTitle(f"{c.pet_name} · 客户端控制台")
        self.apply_theme(c.theme_mode)
        self.audio.enabled = c.audio_enabled
        self.audio.set_volume(c.audio_volume)
        self.library.reload(c.quality_tier)
        self.configApplied.emit(c)
        QMessageBox.information(self, "保存成功", "设定已保存并立即生效喵~ ✦")
