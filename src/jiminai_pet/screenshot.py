"""多显示器高 DPI 区域截图蒙层（星光紫金选框 + 实时像素尺寸 + 选区下方快捷工具条）。"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QKeyEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QPushButton, QWidget


def grab_virtual_desktop() -> tuple[QPixmap, QRect]:
    """抓取所有显示器拼接后的完整桌面图像，严格兼容多屏与高 DPI 缩放。"""
    screens = QGuiApplication.screens()
    if not screens:
        return QPixmap(800, 600), QRect(0, 0, 800, 600)

    virtual_rect = QRect()
    for scr in screens:
        virtual_rect = virtual_rect.united(scr.geometry())

    # 统一按 1:1 逻辑虚拟桌面坐标系合成，避免跨不同 DPI 屏幕时选区偏移
    # 为保留清晰度，采用最大设备像素比作为合成画布 DPR
    max_dpr = max((float(s.devicePixelRatio()) for s in screens), default=1.0)
    canvas = QImage(
        max(1, int(round(virtual_rect.width() * max_dpr))),
        max(1, int(round(virtual_rect.height() * max_dpr))),
        QImage.Format.Format_ARGB32,
    )
    canvas.setDevicePixelRatio(max_dpr)
    canvas.fill(QColor(0, 0, 0))

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    for scr in screens:
        g = scr.geometry()
        pm = scr.grabWindow(0)
        if not pm.isNull():
            target = QRect(g.x() - virtual_rect.x(), g.y() - virtual_rect.y(), g.width(), g.height())
            painter.drawPixmap(target, pm)
    painter.end()

    return QPixmap.fromImage(canvas), virtual_rect


class ScreenCaptureOverlay(QWidget):
    """全屏冻结区域框选蒙层。

    信号：
    - captured(QPixmap, bool): (裁剪后的高清截图, auto_ask=True 表示立即一键识别)
    - canceled(): 用户按 Esc 或右键取消
    """

    captured = Signal(object, bool)
    canceled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

        self._desktop_pm = QPixmap()
        self._virtual_rect = QRect()
        self._origin: QPoint | None = None
        self._selection = QRect()
        self._selecting = False

        # 选区完成后的底部悬浮工具条
        self._toolbar = QFrame(self)
        self._toolbar.setStyleSheet(
            """
            QFrame {
                background-color: rgba(28, 25, 48, 240);
                border: 1px solid #C48BFF;
                border-radius: 10px;
            }
            QPushButton {
                background-color: #362E5E;
                color: #F6F1FF;
                border: 1px solid #594C8F;
                border-radius: 7px;
                padding: 5px 11px;
                font-family: "Microsoft YaHei UI";
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #51428A;
                border-color: #E79BFF;
            }
            QPushButton#Primary {
                background-color: #9A5BFF;
                border-color: #E79BFF;
                color: #FFFFFF;
            }
            QPushButton#Primary:hover {
                background-color: #B07BFF;
            }
            """
        )
        tb = QHBoxLayout(self._toolbar)
        tb.setContentsMargins(8, 6, 8, 6)
        tb.setSpacing(6)

        btn_ask = QPushButton("✨ 识图并提问")
        btn_ask.setObjectName("Primary")
        btn_quick = QPushButton("🔍 一键识别")
        btn_copy = QPushButton("📋 复制")
        btn_cancel = QPushButton("✕ 取消")

        btn_ask.clicked.connect(lambda: self._confirm(auto_ask=False))
        btn_quick.clicked.connect(lambda: self._confirm(auto_ask=True))
        btn_copy.clicked.connect(self._copy_only)
        btn_cancel.clicked.connect(self._cancel)

        tb.addWidget(btn_ask)
        tb.addWidget(btn_quick)
        tb.addWidget(btn_copy)
        tb.addWidget(btn_cancel)
        self._toolbar.adjustSize()
        self._toolbar.hide()

    def begin_capture(self) -> None:
        self._desktop_pm, self._virtual_rect = grab_virtual_desktop()
        self.setGeometry(self._virtual_rect)
        self._origin = None
        self._selection = QRect()
        self._selecting = False
        self._toolbar.hide()
        self.show()
        self.raise_()
        self.activateWindow()

    def _cropped_selection(self) -> QPixmap | None:
        r = self._selection.normalized()
        if r.width() < 8 or r.height() < 8 or self._desktop_pm.isNull():
            return None
        dpr = float(self._desktop_pm.devicePixelRatio())
        phys = QRect(
            int(round(r.x() * dpr)),
            int(round(r.y() * dpr)),
            max(1, int(round(r.width() * dpr))),
            max(1, int(round(r.height() * dpr))),
        ).intersected(QRect(0, 0, self._desktop_pm.width(), self._desktop_pm.height()))
        if phys.width() < 4 or phys.height() < 4:
            return None
        cropped = self._desktop_pm.copy(phys)
        cropped.setDevicePixelRatio(1.0)
        return cropped

    def _position_toolbar(self) -> None:
        r = self._selection.normalized()
        if r.width() < 8 or r.height() < 8:
            self._toolbar.hide()
            return
        self._toolbar.adjustSize()
        tw, th = self._toolbar.width(), self._toolbar.height()
        x = max(8, min(self.width() - tw - 8, r.right() - tw + 1))
        y = r.bottom() + 10
        if y + th + 8 > self.height():
            y = max(8, r.top() - th - 10)
        self._toolbar.move(x, y)
        self._toolbar.show()
        self._toolbar.raise_()

    def _confirm(self, auto_ask: bool) -> None:
        pm = self._cropped_selection()
        self.hide()
        if pm is not None:
            self.captured.emit(pm, auto_ask)
        else:
            self.canceled.emit()
        self.close()

    def _copy_only(self) -> None:
        pm = self._cropped_selection()
        if pm is not None:
            QApplication.clipboard().setPixmap(pm)
        self.hide()
        self.canceled.emit()
        self.close()

    def _cancel(self) -> None:
        self.hide()
        self.canceled.emit()
        self.close()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self._desktop_pm.isNull():
            p.drawPixmap(0, 0, self._desktop_pm)

        # 全屏暗色遮罩
        p.fillRect(self.rect(), QColor(12, 10, 24, 128))

        r = self._selection.normalized()
        if r.width() >= 4 and r.height() >= 4 and not self._desktop_pm.isNull():
            # 框选区还原清晰原图
            dpr = float(self._desktop_pm.devicePixelRatio())
            src = QRect(
                int(round(r.x() * dpr)),
                int(round(r.y() * dpr)),
                max(1, int(round(r.width() * dpr))),
                max(1, int(round(r.height() * dpr))),
            )
            p.drawPixmap(r, self._desktop_pm, src)

            # 星空紫金双层边框
            p.setPen(QPen(QColor("#D29BFF"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)

            # 四角高亮锚点
            p.setBrush(QColor("#FFD166"))
            p.setPen(Qt.PenStyle.NoPen)
            for cx, cy in (
                (r.left(), r.top()),
                (r.right(), r.top()),
                (r.left(), r.bottom()),
                (r.right(), r.bottom()),
            ):
                p.drawEllipse(QPoint(cx, cy), 4, 4)

            # 实时像素尺寸徽章
            pw = max(1, int(round(r.width() * dpr)))
            ph = max(1, int(round(r.height() * dpr)))
            badge = f"{pw} × {ph} px"
            p.setFont(QFont("Microsoft YaHei UI", 9, QFont.Weight.DemiBold))
            fm = p.fontMetrics()
            bw = fm.horizontalAdvance(badge) + 14
            bh = fm.height() + 6
            bx = max(6, min(self.width() - bw - 6, r.left()))
            by = r.top() - bh - 6 if r.top() - bh - 6 >= 6 else r.top() + 6
            p.setBrush(QColor(26, 22, 46, 220))
            p.setPen(QColor("#C48BFF"))
            p.drawRoundedRect(bx, by, bw, bh, 6, 6)
            p.setPen(QColor("#FFF6D6"))
            p.drawText(QRect(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, badge)
        else:
            # 顶部轻提示
            tip = "拖动框选要识别的区域  ·  Enter 确认  ·  右键 / Esc 取消"
            p.setFont(QFont("Microsoft YaHei UI", 11, QFont.Weight.DemiBold))
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(tip) + 28
            th = fm.height() + 14
            tx = (self.width() - tw) // 2
            ty = 26
            p.setBrush(QColor(26, 22, 46, 225))
            p.setPen(QColor("#C48BFF"))
            p.drawRoundedRect(tx, ty, tw, th, 10, 10)
            p.setPen(QColor("#F5EEFF"))
            p.drawText(QRect(tx, ty, tw, th), Qt.AlignmentFlag.AlignCenter, tip)
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            if self._toolbar.isVisible() and self._toolbar.geometry().contains(pos):
                return
            self._toolbar.hide()
            self._origin = pos
            self._selection = QRect(pos, pos)
            self._selecting = True
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._selecting and self._origin is not None:
            self._selection = QRect(self._origin, event.position().toPoint()).normalized()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._selecting:
            self._selecting = False
            self._selection = QRect(self._origin, event.position().toPoint()).normalized()
            self.update()
            self._position_toolbar()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._selection.width() >= 8 and self._selection.height() >= 8:
            self._confirm(auto_ask=False)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._selection.width() >= 8 and self._selection.height() >= 8:
                self._confirm(auto_ask=False)
        else:
            super().keyPressEvent(event)
