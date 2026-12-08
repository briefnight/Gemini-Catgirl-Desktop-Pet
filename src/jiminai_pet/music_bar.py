"""猫娘脚底正下方的动感音乐频谱 + 「正在播放: xxx  作者名」半透明星空胶囊条（点击穿透 + 实时 FFT + 跑马灯）。"""
from __future__ import annotations

import time

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .audio_spectrum import AudioSpectrumAnalyzer
from .theme import get_palette


class MusicNowPlayingBar(QWidget):
    """紧贴猫娘脚底正下方的双层音乐浮窗：上层 24 段实时动感频谱，下层「♪ 正在播放: 歌名  作者名」。"""

    def __init__(self, theme_mode: str = "dark") -> None:
        super().__init__(None)
        self.theme_mode = theme_mode
        self._text: str = ""
        self._scroll_px: float = 0.0
        self._hold_ticks: int = 24
        self._max_width: int = 340
        self._min_width: int = 216
        self._spec_height: int = 34
        self._gap_height: int = 4
        self._capsule_height: int = 28
        self._total_height: int = self._spec_height + self._gap_height + self._capsule_height

        self._num_bars = 24
        self._spectrum = AudioSpectrumAnalyzer(num_bars=self._num_bars)
        self._bars: list[float] = [0.0] * self._num_bars
        self._peaks: list[float] = [0.0] * self._num_bars

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(self._min_width, self._total_height)

        # 约 40fps 刷新频谱跳动与跑马灯滚动（仅在显示音乐时运行，平时 0 占用）
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(25)
        self._anim_timer.timeout.connect(self._on_anim_tick)

    def apply_theme(self, theme_mode: str) -> None:
        self.theme_mode = theme_mode
        self.update()

    def set_playing_text(self, text: str) -> None:
        cleaned = (text or "").strip()
        if cleaned == self._text:
            return
        self._text = cleaned
        self._scroll_px = 0.0
        self._hold_ticks = 28

        if not cleaned:
            self._anim_timer.stop()
            self._spectrum.set_active(False)
            self._bars = [0.0] * self._num_bars
            self._peaks = [0.0] * self._num_bars
            self.hide()
            return

        font = QFont("Microsoft YaHei UI", 9, QFont.Weight.DemiBold)
        self.setFont(font)
        fm = self.fontMetrics()
        content_w = fm.horizontalAdvance(self._text) + 34
        w = max(self._min_width, min(self._max_width, content_w))
        self.setFixedSize(w, self._total_height)
        self._spectrum.set_active(True)
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def anchor_below_pet(self, pet_x: int, pet_y: int, pet_size: int, avail: QRect) -> None:
        if not self._text:
            return
        cx = pet_x + pet_size // 2
        x = max(avail.left() + 8, min(avail.right() - self.width() - 8, cx - self.width() // 2))
        y = pet_y + pet_size - 8
        if y + self.height() > avail.bottom() - 4:
            y = max(avail.top() + 8, avail.bottom() - self.height() - 4)
        if x != self.x() or y != self.y():
            self.move(x, y)

    def _on_anim_tick(self) -> None:
        if not self._text:
            return
        # 1) 更新 24 段实时音频频谱与金色顶部峰值帽下落
        raw_bars = self._spectrum.get_bars(time.perf_counter())
        for i in range(self._num_bars):
            target = raw_bars[i] if i < len(raw_bars) else 0.0
            cur = self._bars[i]
            cur = cur * 0.35 + target * 0.65 if target > cur else cur * 0.78 + target * 0.22
            self._bars[i] = cur
            if cur >= self._peaks[i]:
                self._peaks[i] = cur
            else:
                self._peaks[i] = max(cur, self._peaks[i] - 0.022)

        # 2) 更新超长歌名跑马灯
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self._text)
        avail_w = max(40, self.width() - 34)
        overflow = text_w - avail_w
        if overflow > 4:
            if self._hold_ticks > 0:
                self._hold_ticks -= 1
            else:
                self._scroll_px += 0.85
                if self._scroll_px > overflow + 36:
                    self._scroll_px = 0.0
                    self._hold_ticks = 30
        else:
            self._scroll_px = 0.0

        if self.isVisible():
            self.update()

    def paintEvent(self, event) -> None:
        if not self._text:
            return
        p = get_palette(self.theme_mode)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # ---------- 1) 上层：24 段星空霓虹动感音乐频谱 ----------
        spec_pad_x = 12.0
        spec_w = self.width() - spec_pad_x * 2.0
        spec_bottom = float(self._spec_height - 2)
        max_bar_h = float(self._spec_height - 7)
        slot_w = spec_w / float(self._num_bars)
        bar_w = max(3.0, slot_w * 0.62)

        # 底部一条极细星光基线，让频谱像立在猫娘脚下的发光舞台上
        base_grad = QLinearGradient(spec_pad_x, spec_bottom, self.width() - spec_pad_x, spec_bottom)
        base_grad.setColorAt(0.0, QColor(140, 123, 255, 0))
        base_grad.setColorAt(0.2, QColor(200, 140, 255, 165))
        base_grad.setColorAt(0.5, QColor(255, 209, 102, 205))
        base_grad.setColorAt(0.8, QColor(200, 140, 255, 165))
        base_grad.setColorAt(1.0, QColor(140, 123, 255, 0))
        painter.setPen(QPen(base_grad, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(int(spec_pad_x), int(spec_bottom), int(self.width() - spec_pad_x), int(spec_bottom))

        bar_grad = QLinearGradient(0.0, spec_bottom, 0.0, spec_bottom - max_bar_h)
        if self.theme_mode == "dark":
            bar_grad.setColorAt(0.0, QColor(124, 115, 240, 225))
            bar_grad.setColorAt(0.55, QColor(232, 134, 247, 240))
            bar_grad.setColorAt(1.0, QColor(255, 213, 112, 250))
        else:
            bar_grad.setColorAt(0.0, QColor(108, 92, 231, 225))
            bar_grad.setColorAt(0.55, QColor(214, 96, 229, 240))
            bar_grad.setColorAt(1.0, QColor(245, 166, 35, 250))

        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(self._num_bars):
            val = max(0.05, min(1.0, self._bars[i]))
            bh = max(3.0, val * max_bar_h)
            bx = spec_pad_x + i * slot_w + (slot_w - bar_w) * 0.5
            by = spec_bottom - bh

            # 柔和外发光背底
            glow = QColor("#D982FF")
            glow.setAlpha(55)
            painter.setBrush(glow)
            painter.drawRoundedRect(QRectF(bx - 1.0, by - 1.0, bar_w + 2.0, bh + 1.0), bar_w * 0.5, bar_w * 0.5)

            # 渐变柱体
            painter.setBrush(bar_grad)
            painter.drawRoundedRect(QRectF(bx, by, bar_w, bh), bar_w * 0.45, bar_w * 0.45)

            # 顶部悬浮金色峰值小帽
            pk = max(val, min(1.0, self._peaks[i]))
            py = spec_bottom - pk * max_bar_h - 3.2
            cap_col = QColor("#FFE082" if self.theme_mode == "dark" else "#F5A623")
            cap_col.setAlpha(235)
            painter.setBrush(cap_col)
            painter.drawRoundedRect(QRectF(bx, max(1.0, py), bar_w, 2.2), 1.1, 1.1)

        # ---------- 2) 下层：半透明星空曲目胶囊「♪ 正在播放: xxx  作者名」 ----------
        cap_y = self._spec_height + self._gap_height
        rect = QRectF(1.0, float(cap_y) + 1.0, float(self.width() - 2), float(self._capsule_height - 2))
        bg = QColor(p["bg_panel"])
        bg.setAlpha(232)
        border = QColor(p["accent_secondary"])
        border.setAlpha(210)

        path = QPainterPath()
        path.addRoundedRect(rect, 12.0, 12.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.fillPath(path, bg)
        painter.strokePath(path, QPen(border, 1.3))

        # 左侧精致矢量八分音符图标（不依赖系统字形）
        note_col = QColor("#FFD166" if self.theme_mode == "dark" else "#9B5DE5")
        painter.save()
        painter.translate(15.5, cap_y + self._capsule_height * 0.5 + 1.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(note_col)
        painter.save()
        painter.translate(-2.0, 3.2)
        painter.rotate(-22.0)
        painter.drawEllipse(QRectF(-3.1, -2.2, 6.2, 4.4))
        painter.restore()
        stem_pen = QPen(note_col, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(stem_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        flag_path = QPainterPath()
        flag_path.moveTo(0.6, 2.4)
        flag_path.lineTo(0.6, -5.8)
        flag_path.cubicTo(4.2, -5.0, 5.2, -2.2, 3.4, -0.4)
        painter.drawPath(flag_path)
        painter.restore()

        text_rect = QRect(26, cap_y, self.width() - 35, self._capsule_height)
        painter.save()
        painter.setClipRect(text_rect)
        text_font = QFont("Microsoft YaHei UI", 9, QFont.Weight.DemiBold)
        painter.setFont(text_font)
        painter.setPen(QColor(p["text_primary"]))
        adv = painter.fontMetrics().horizontalAdvance(self._text)
        draw_x = text_rect.left() - int(round(self._scroll_px))
        painter.drawText(
            QRect(draw_x, cap_y, max(text_rect.width(), adv + 20), self._capsule_height),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._text,
        )
        painter.restore()

        if adv > text_rect.width() + 4:
            grad = QLinearGradient(text_rect.right() - 16, cap_y, text_rect.right() + 2, cap_y)
            c0 = QColor(bg)
            c0.setAlpha(0)
            grad.setColorAt(0.0, c0)
            grad.setColorAt(1.0, bg)
            painter.fillRect(QRect(text_rect.right() - 16, cap_y + 3, 18, self._capsule_height - 6), grad)

        painter.end()

    def closeEvent(self, event) -> None:
        self._anim_timer.stop()
        self._spectrum.stop()
        super().closeEvent(event)
