"""独立轻量化「基米奈识图助手」提问浮窗：展示截图缩略图、一键快捷识别、支持围绕截图多轮连续追问与转入控制台。"""
from __future__ import annotations

import html

from PySide6.QtCore import QBuffer, QIODevice, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig
from .llm_client import resolve_vision_credentials, send_vision_chat_completion
from .paths import assets_dir
from .storage import LocalStore
from .theme import console_qss, get_palette


def pixmap_to_png_bytes(pm: QPixmap) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pm.save(buf, "PNG")
    return bytes(buf.data())


class _VisionWorker(QThread):
    finishedReply = Signal(str)

    def __init__(self, cfg: AppConfig, img_bytes: bytes, turns: list[dict], memories: list[dict]) -> None:
        super().__init__()
        self.cfg = cfg
        self.img_bytes = img_bytes
        self.turns = turns
        self.memories = memories

    def run(self) -> None:
        reply = send_vision_chat_completion(self.cfg, self.img_bytes, self.turns, self.memories)
        self.finishedReply.emit(reply)


class _AskInputEdit(QPlainTextEdit):
    submitRequested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submitRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class VisionAskDialog(QWidget):
    """独立轻量化识图连续提问浮窗。"""

    transferToConsoleRequested = Signal(str, list)  # (title, turns)
    busyChanged = Signal(bool)

    def __init__(self, cfg: AppConfig, store: LocalStore, screenshot: QPixmap, auto_ask: bool = False) -> None:
        super().__init__()
        self.config = cfg
        self.store = store
        self.screenshot = screenshot
        self.img_bytes = pixmap_to_png_bytes(screenshot)
        self.turns: list[dict] = []
        self._worker: _VisionWorker | None = None

        self.setWindowTitle(f"✦ {cfg.pet_name} · 识图助手")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.resize(520, 620)
        self.setMinimumSize(420, 480)
        icon_path = assets_dir() / "branding" / "app_icon.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.setStyleSheet(console_qss(cfg.theme_mode))
        p = get_palette(cfg.theme_mode)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # ---- 顶部：截图预览 + 操作栏 ----
        preview_card = QFrame()
        preview_card.setObjectName("Card")
        pl = QHBoxLayout(preview_card)
        pl.setContentsMargins(10, 10, 10, 10)
        pl.setSpacing(12)

        self.thumb_btn = QPushButton()
        self.thumb_btn.setFixedSize(148, 100)
        self.thumb_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.thumb_btn.setToolTip("点击查看高清原图")
        scaled = screenshot.scaled(
            142, 94, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        self.thumb_btn.setIcon(QIcon(scaled))
        self.thumb_btn.setIconSize(scaled.size())
        self.thumb_btn.clicked.connect(self._open_full_preview)

        meta_col = QVBoxLayout()
        meta_col.setSpacing(5)
        lbl_t = QLabel(f"📸 已截取区域（{screenshot.width()} × {screenshot.height()} px）")
        lbl_t.setStyleSheet("font-weight: 700; font-size: 13px;")
        _, _, _, active_vision_model = resolve_vision_credentials(cfg)
        lbl_sub = QLabel(f"当前识图模型：{active_vision_model} · 支持连续追问")
        lbl_sub.setObjectName("SubTitle")

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        btn_copy = QPushButton("📋 复制截图")
        btn_copy.clicked.connect(lambda: QApplication.clipboard().setPixmap(self.screenshot))
        self.btn_transfer = QPushButton("💬 转入控制台")
        self.btn_transfer.setToolTip("把本次识图问答保存到主控制台继续深聊")
        self.btn_transfer.clicked.connect(self._on_transfer)
        btn_row.addWidget(btn_copy)
        btn_row.addWidget(self.btn_transfer)
        btn_row.addStretch(1)

        meta_col.addWidget(lbl_t)
        meta_col.addWidget(lbl_sub)
        meta_col.addLayout(btn_row)
        meta_col.addStretch(1)

        pl.addWidget(self.thumb_btn)
        pl.addLayout(meta_col, 1)
        root.addWidget(preview_card)

        # ---- 快捷提问胶囊行 ----
        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        quick_prompts = [
            ("✨ 直接识别", "请识别并清晰总结这张截图中的核心内容。"),
            ("📝 提取文字", "请完整、准确地提取这张截图中的所有文字（保持原有排版）。"),
            ("🌐 翻译中文", "请识别图中的外文并准确翻译成通顺的中文。"),
            ("🐛 排查报错", "请分析截图中的代码或报错信息，指出原因并给出修复方法。"),
        ]
        for label, prompt in quick_prompts:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, pr=prompt: self._submit_question(pr))
            quick_row.addWidget(b)
        root.addLayout(quick_row)

        # ---- 多轮问答展示区 ----
        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(True)
        self.chat_view.setStyleSheet(
            f"QTextBrowser {{ background: {p['bg_panel']}; border: 1px solid {p['border']}; border-radius: 10px; padding: 8px; }}"
        )
        root.addWidget(self.chat_view, 1)
        self._render_turns()

        # ---- 底部输入框 ----
        in_row = QHBoxLayout()
        in_row.setSpacing(8)
        self.input_edit = _AskInputEdit()
        self.input_edit.setPlaceholderText("围绕这张截图向基米奈提问…（Enter 发送，Shift+Enter 换行）")
        self.input_edit.setFixedHeight(68)
        self.input_edit.submitRequested.connect(self._on_send_clicked)

        self.btn_send = QPushButton("发送 ✦")
        self.btn_send.setObjectName("PrimaryBtn")
        self.btn_send.setFixedSize(88, 68)
        self.btn_send.clicked.connect(self._on_send_clicked)

        in_row.addWidget(self.input_edit, 1)
        in_row.addWidget(self.btn_send)
        root.addLayout(in_row)

        if auto_ask:
            self._submit_question("请识别并清晰总结这张截图中的核心内容。")
        else:
            self.input_edit.setFocus()

    def _open_full_preview(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("截图原图预览")
        dlg.resize(min(1100, self.screenshot.width() + 40), min(760, self.screenshot.height() + 40))
        lay = QVBoxLayout(dlg)
        sc = QScrollArea(dlg)
        lbl = QLabel()
        lbl.setPixmap(self.screenshot)
        sc.setWidget(lbl)
        lay.addWidget(sc)
        dlg.exec()

    def _on_send_clicked(self) -> None:
        text = self.input_edit.toPlainText().strip()
        if not text:
            return
        self.input_edit.clear()
        self._submit_question(text)

    def _submit_question(self, text: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.turns.append({"role": "user", "content": text})
        self._render_turns(thinking=True)
        self.btn_send.setEnabled(False)
        self.btn_send.setText("识图中…")
        self.busyChanged.emit(True)

        memories = self.store.list_memories()
        self._worker = _VisionWorker(self.config, self.img_bytes, list(self.turns), memories)
        self._worker.finishedReply.connect(self._on_reply_ready)
        self._worker.start()

    def _on_reply_ready(self, reply: str) -> None:
        self.turns.append({"role": "assistant", "content": reply})
        self.btn_send.setEnabled(True)
        self.btn_send.setText("发送 ✦")
        self._render_turns(thinking=False)
        self.busyChanged.emit(False)
        self.input_edit.setFocus()

    def _render_turns(self, thinking: bool = False) -> None:
        p = get_palette(self.config.theme_mode)
        if not self.turns:
            self.chat_view.setHtml(
                f"<div style='color:{p['text_secondary']}; padding:18px; text-align:center;'>"
                f"✦ 点击上方快捷按钮一键识别，或在下方输入任何想问的问题喵~"
                f"</div>"
            )
            return

        blocks: list[str] = []
        for m in self.turns:
            is_u = m["role"] == "user"
            who = html.escape(self.config.user_title if is_u else self.config.pet_name)
            bg = p["bubble_user"] if is_u else p["bubble_pet"]
            align = "right" if is_u else "left"
            body = html.escape(str(m["content"])).replace("\n", "<br>")
            blocks.append(
                f"<div style='text-align:{align}; margin:8px 2px;'>"
                f"<div style='font-size:11px; color:{p['text_secondary']}; margin-bottom:2px;'>{who}</div>"
                f"<div style='display:inline-block; text-align:left; background:{bg}; color:{p['text_primary']}; "
                f"padding:8px 12px; border-radius:10px; line-height:1.55; max-width:92%;'>{body}</div>"
                f"</div>"
            )
        if thinking:
            blocks.append(
                f"<div style='color:{p['accent_secondary']}; font-size:12px; margin:8px 4px;'>"
                f"✦ {html.escape(self.config.pet_name)}正在仔细看截图并思考中…"
                f"</div>"
            )
        self.chat_view.setHtml("".join(blocks))
        sb = self.chat_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_transfer(self) -> None:
        title = "📸 截图识图对话"
        if self.turns:
            first_q = str(self.turns[0].get("content", "")).strip()
            if first_q:
                title = f"📸 {first_q[:16]}"
        self.transferToConsoleRequested.emit(title, list(self.turns))

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(500)
        super().closeEvent(event)
