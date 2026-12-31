"""Compact, high-contrast win-rate history graph."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from nightygo.i18n import translate


class AnalysisGraph(QtWidgets.QWidget):
    """Draw per-move win rates from White's perspective."""

    move_selected = QtCore.Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._points: tuple[tuple[int, float], ...] = ()
        self._language = "en"
        self._theme = "Dark"
        self._font_size = 14
        self._current_move: int | None = None
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(126)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )

    def set_points(self, points: list[tuple[int, float]]) -> None:
        self._points = tuple(points)
        self.update()

    def set_language(self, language: str) -> None:
        self._language = language
        self.update()

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_font_size(self, size: int) -> None:
        self._font_size = size
        self.update()

    def set_current_move(self, move: int | None) -> None:
        self._current_move = move
        self.update()

    def _plot_rect(self) -> QtCore.QRect:
        return self.rect().adjusted(42, 10, -10, -22)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self._points:
            first, last = self._points[0][0], self._points[-1][0]
            rect = self._plot_rect()
            target = first + (event.position().x() - rect.left()) / max(1, rect.width()) * (last - first)
            move, _ = min(self._points, key=lambda point: abs(point[0] - target))
            self.move_selected.emit(move)
        super().mousePressEvent(event)

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        rect = self._plot_rect()
        dark = self._theme not in ("Warm light", "Mimi Mode")
        panel = QtGui.QColor("#0f1722" if dark else "#f4f7fa")
        guide = QtGui.QColor("#2b3848" if dark else "#d7e0e9")
        label = QtGui.QColor("#98a8bc" if dark else "#68788b")
        trace = QtGui.QColor("#63dfc6" if dark else "#00766b")
        dot = QtGui.QColor("#e6f1ff" if dark else "#17496a")
        cursor = QtGui.QColor("#ffd166" if dark else "#a73c05")
        if self._theme == "Mimi Mode":
            trace, dot = QtGui.QColor("#bf4b13"), QtGui.QColor("#763c24")
            panel, guide, label = map(QtGui.QColor, ("#fff7ef", "#e5c2a9", "#785545"))
        painter.fillRect(self.rect(), panel)
        painter.setFont(QtGui.QFont(painter.font().family(), max(8, round(self._font_size * 0.58))))
        for value in (0.25, 0.5, 0.75):
            y = rect.bottom() - value * rect.height()
            painter.setPen(QtGui.QPen(guide, 1, QtCore.Qt.PenStyle.DashLine))
            painter.drawLine(QtCore.QPointF(rect.left(), y), QtCore.QPointF(rect.right(), y))
            painter.setPen(label)
            painter.drawText(QtCore.QRectF(0, y - 8, 38, 16), QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, f"{int(value * 100)}%")
        painter.setPen(label)
        painter.drawText(QtCore.QRectF(rect.left(), rect.bottom() + 4, 70, 16), QtCore.Qt.AlignmentFlag.AlignLeft, translate("Move", self._language))
        if not self._points:
            painter.setPen(label)
            painter.drawText(rect, QtCore.Qt.AlignmentFlag.AlignCenter, translate("Run a game review to build the graph", self._language))
            painter.end()
            return
        first, last = self._points[0][0], self._points[-1][0]
        path = QtGui.QPainterPath()
        points = {}
        for move, winrate in self._points:
            fraction = (move - first) / (last - first) if first != last else 0.5
            x = rect.left() + fraction * rect.width()
            y = rect.bottom() - min(1.0, max(0.0, winrate)) * rect.height()
            point = QtCore.QPointF(x, y)
            if points:
                path.lineTo(point)
            else:
                path.moveTo(point)
            points[move] = point
        painter.setPen(QtGui.QPen(trace, 2.5))
        painter.drawPath(path)
        painter.setBrush(dot)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        for point in points.values():
            painter.drawEllipse(point, 2.1, 2.1)
        if self._current_move in points:
            selected = points[self._current_move]
            painter.setPen(QtGui.QPen(cursor, 1.5, QtCore.Qt.PenStyle.DashLine))
            painter.drawLine(QtCore.QPointF(selected.x(), rect.top()), QtCore.QPointF(selected.x(), rect.bottom()))
            painter.setBrush(cursor)
            painter.setPen(QtGui.QPen(panel, 1.5))
            painter.drawEllipse(selected, 5, 5)
        painter.end()
