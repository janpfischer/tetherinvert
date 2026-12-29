"""The black, grey and white handles under the frame's histogram, on Develop.

The scale is one of density (invert.py): the film base on the left, dark, the frame's densest tone
towards the right, light. What lies left of black is cut to black, what lies right of white to
white; grey is the tone that comes out in the middle. The strip under the histogram shows the greys
the print gets between them. A handle dragged to the right makes the picture denser, as + D does.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .. import invert
from . import style

FINE = 0.2  # of the pointer's way, with Shift
TONE = QColor("#f5a623")  # the tone under the pointer in the picture, and the handle it would move
FILLS = {"black": "#17171a", "white": "#ffffff", "grey": "#8b8b88"}  # painted in this order: grey is reached first where they meet
MOVES = {"black": "shadows", "grey": "midtones", "white": "highlights"}


class ToneScale(QWidget):
    moved = Signal(str, float)  # a handle dragged, to this place on the density scale
    back = Signal(str)  # a handle double-clicked: to where the base has it
    held = Signal(bool)  # a handle taken, let go

    PAD, TOP, RAMP, FOOT = 8, 15, 7, 13  # px: at the sides, over the histogram for the marks' names, the strip of greys, the handles

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(108)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.lines: Optional[np.ndarray] = None  # development.Tones.histogram
        self.handles = self.preset = invert.Handles(*(invert.SCALE[0], 0.5, invert.SCALE[1]))
        self.first = 0.0  # the picture's first tone
        self.tone: Optional[float] = None
        self.target: Optional[str] = None  # the handle a drag on that tone would move
        self._drag: Optional[tuple[str, float, float]] = None  # which, the pointer's x, the handle's place

    def show_handles(self, handles: invert.Handles, preset: invert.Handles, first: float) -> None:
        self.handles, self.preset, self.first = handles, preset, first
        self.update()

    def show_histogram(self, lines: Optional[np.ndarray]) -> None:
        self.lines = lines
        self.update()

    def show_tone(self, tone: Optional[float], target: Optional[str] = None) -> None:
        if (tone, target) != (self.tone, self.target):
            self.tone, self.target = tone, target
            self.update()

    def x_of(self, place: float) -> float:
        low, high = invert.SCALE
        return self.PAD + (min(max(place, low), high) - low) / (high - low) * (self.width() - 2 * self.PAD)

    def _nearest(self, x: float) -> str:
        return min(reversed(FILLS), key=lambda name: abs(x - self.x_of(self.handles.place(name))))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            x = event.position().x()
            name = self._nearest(x)
            self._drag = (name, x, self.handles.place(name))
            self.held.emit(True)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None:
            return
        name, last, place = self._drag
        x = event.position().x()
        fine = FINE if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
        place += (x - last) / (self.width() - 2 * self.PAD) * (invert.SCALE[1] - invert.SCALE[0]) * fine
        self._drag = (name, x, place)
        self.moved.emit(name, place)

    def mouseReleaseEvent(self, _event) -> None:
        if self._drag is not None:
            self._drag = None
            self.held.emit(False)

    def mouseDoubleClickEvent(self, event) -> None:
        self.back.emit(self._nearest(event.position().x()))

    def paintEvent(self, _event) -> None:
        t = style.tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bottom = self.height() - self.FOOT - self.RAMP
        plot = QRectF(self.PAD, self.TOP, self.width() - 2 * self.PAD, bottom - self.TOP)
        painter.fillRect(plot, QColor(style.SURROUND))
        if not self.isEnabled():
            return
        if self.lines is not None:
            self._paint_lines(painter, plot)
        black, grey, white = (self.x_of(self.handles.place(name)) for name in invert.HANDLES)
        painter.fillRect(QRectF(plot.left(), plot.top(), black - plot.left(), plot.height()), QColor(0, 0, 0, 130))
        painter.fillRect(QRectF(white, plot.top(), plot.right() - white, plot.height()), QColor(255, 255, 255, 70))

        font = self.font()
        font.setPixelSize(10)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        muted = QColor(t.muted)
        taken = plot.right() + self.PAD  # names are set from the right; one that would run into the next is left out, its line stays
        for place, name, aside in ((1.0, "densest", 0), (self.first, "first tone", 1), (0.0, "film base", -1)):
            x, wide = self.x_of(place), metrics.horizontalAdvance(name)
            painter.setPen(QPen(muted, 1, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(x, self.TOP - 2), QPointF(x, bottom))
            painter.setPen(muted)
            left = max(x - wide + 2 if aside < 0 else x - 2 if aside > 0 else x - wide / 2, 0)
            if left + wide + 6 <= taken:
                painter.drawText(QPointF(left, self.TOP - 4), name)
                taken = left
        painter.setPen(QPen(QColor(255, 255, 255, 170), 1))
        for x in (black, white):
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, bottom))
        if self.tone is not None:
            self._paint_tone(painter, plot)

        greys = QLinearGradient(black, 0, max(white, black + 1), 0)
        for step in range(17):  # enough straight pieces for the bend
            level = round(255 * float(invert.bend(np.float32(step / 16), self.handles.grey)))
            greys.setColorAt(step / 16, QColor(level, level, level))
        painter.fillRect(QRectF(plot.left(), bottom, plot.width(), self.RAMP), greys)
        homes = {"black": self.x_of(self.preset.black), "white": self.x_of(self.preset.white), "grey": (black + white) / 2}
        top = bottom + self.RAMP
        for name, fill in FILLS.items():
            x = self.x_of(self.handles.place(name))
            away = abs(homes[name] - x) > 0.5
            if away:  # where the base has it
                painter.setPen(QPen(muted, 1.5))
                painter.drawLine(QPointF(homes[name], top), QPointF(homes[name], top + 5))
            edge = QPen(TONE, 3) if name == self.target else QPen(QColor(t.accent), 2) if away else QPen(muted, 1.2)
            painter.setPen(edge)
            painter.setBrush(QColor(fill))
            painter.drawPolygon(QPolygonF([QPointF(x, top - 3), QPointF(x + 6.5, top + 9), QPointF(x - 6.5, top + 9)]))

    def _paint_lines(self, painter: QPainter, plot: QRectF) -> None:
        colour = len(self.lines) == 3
        fills = (QColor(230, 90, 80, 150), QColor(90, 190, 100, 150), QColor(90, 130, 235, 150)) if colour else (QColor(205, 205, 200, 220),)
        modes = QPainter.CompositionMode
        painter.setCompositionMode(modes.CompositionMode_Plus if colour else modes.CompositionMode_SourceOver)  # light adds up: grey where all three are
        for line, fill in zip(self.lines, fills, strict=True):
            path = QPainterPath(plot.bottomLeft())
            for i, high in enumerate(line):
                path.lineTo(plot.left() + (i + 0.5) / len(line) * plot.width(), plot.bottom() - high * (plot.height() - 4))
            path.lineTo(plot.bottomRight())
            painter.fillPath(path, fill)
        painter.setCompositionMode(modes.CompositionMode_SourceOver)

    def _paint_tone(self, painter: QPainter, plot: QRectF) -> None:
        """The tone under the pointer in the picture, and what dragging it would move."""
        x = self.x_of(self.tone)
        painter.setPen(QPen(TONE, 2))
        painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        if self.target:
            words = MOVES[self.target]
            wide = painter.fontMetrics().horizontalAdvance(words)
            left = x + 5 if x + 7 + wide < plot.right() else x - 5 - wide
            painter.fillRect(QRectF(left - 2, plot.top() + 2, wide + 4, 13), QColor(0, 0, 0, 170))
            painter.drawText(QPointF(left, plot.top() + 12), words)
