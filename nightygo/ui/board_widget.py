"""PySide6 board renderer and pointer interaction."""

from dataclasses import asdict
import math
import time

from PySide6 import QtCore, QtGui, QtWidgets

from nightygo.materials import BOARD_MATERIALS, STONE_MATERIALS, board_texture
from nightygo.model import EMPTY, GoGame
from nightygo.ui.candidate_hint import CandidateHint
from nightygo.preview import stone_pixmap, stone_preview


class BoardWidget(QtWidgets.QWidget):
    """Draw a Go board and emit clicked intersections."""

    point_clicked = QtCore.Signal(int, int)
    ownershipChanged = QtCore.Signal(list)
    touchChanged = QtCore.Signal(list)
    markupChanged = QtCore.Signal('QVariantMap')
    candidatesChanged = QtCore.Signal(list)
    candidateClicked = QtCore.Signal(str)
    markupRequested = QtCore.Signal(int, int, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._game: GoGame | None = None
        self._board_snapshot: tuple[tuple[int, ...], ...] | None = None
        self._hover_point: tuple[int, int] | None = None
        self._analysis_points: tuple[CandidateHint, ...] = ()
        self._ownership: tuple[float, ...] = ()
        self._ownership_size = 0
        self._rule_markers = []
        self.previewing_variation = False
        self._markup_properties: dict[str, list[str]] = {
            key: [] for key in ("TR", "SQ", "CR", "MA", "LB", "AR", "LN")
        }
        self._markup_mode = ""
        self._board_material = "wood"
        self._stone_material = "classic"
        self._animation_phase = 0.0
        self._animation_started = time.monotonic()
        self._motion_level = "full"
        self._stone_transitions: dict[tuple[int, int], tuple[int, str]] = {}
        self._stone_transition_started = 0.0
        self._stone_transition_duration = 0.19
        self._preview_opacity = 0.0
        self._preview_target_opacity = 0.0
        self._ui_theme = "Dark"
        self._material_strength = 100
        self._fps_frames = 0
        self._fps_started = time.monotonic()
        self._render_fps = 0
        self._show_performance = False
        self._theme_animation_timer = QtCore.QTimer(self)
        self._theme_animation_timer.setInterval(33)
        self._theme_animation_timer.timeout.connect(self._advance_theme_animation)
        self._interaction_timer = QtCore.QTimer(self)
        self._interaction_timer.setInterval(16)
        self._interaction_timer.timeout.connect(self._advance_interactions)
        self._last_interaction_tick = 0.0
        self.setMinimumSize(340, 340)
        self.setMouseTracking(True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_AcceptTouchEvents)
        self._touch_point = None
        self._touch_confirm = None
        self._touch_cancelled = False
        self._quick = None

    @staticmethod
    def available_board_materials() -> tuple[str, ...]:
        """Return user-facing board texture names."""
        return tuple(BOARD_MATERIALS)

    def set_board_material(self, material: str) -> None:
        """Set the board surface texture and repaint."""
        if material in BOARD_MATERIALS:
            self._board_material = BOARD_MATERIALS[material]
            self._sync_theme_animation()
            self.update()

    def set_material_strength(self, strength: int) -> None:
        self._material_strength = min(100, max(0, int(strength)))
        self.update()

    def set_performance_overlay(self, enabled: bool) -> None:
        self._show_performance = bool(enabled)
        self.update()

    @property
    def render_fps(self) -> int:
        return self._render_fps

    def set_animations_enabled(self, enabled: bool) -> None:
        """Enable or stop ambient board animation."""
        self.set_motion_level("full" if enabled else "off")

    def set_motion_level(self, level: str) -> None:
        """Set the intensity of ambient and interaction motion."""
        if level not in ("off", "subtle", "full"):
            level = "full"
        self._motion_level = level
        self._theme_animation_timer.setInterval(100 if level == "subtle" else 33)
        self._sync_theme_animation()
        if level == "off":
            self._stone_transitions.clear()
            self._preview_opacity = self._preview_target_opacity
            self._interaction_timer.stop()
        self.update()

    def set_ui_theme(self, theme: str) -> None:
        """Set the frame and surrounding surface to match the application."""
        self._ui_theme = theme
        self.update()

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        QtCore.QTimer.singleShot(0, self._sync_theme_animation)

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        self._theme_animation_timer.stop()
        super().hideEvent(event)

    def _sync_theme_animation(self) -> None:
        if self.isVisible() and self._board_material in ("starfield", "night_sky") and self._motion_level != "off":
            self._theme_animation_timer.start()
        else:
            self._theme_animation_timer.stop()

    def _advance_theme_animation(self) -> None:
        # Derive the phase from a monotonic clock instead of wrapping an
        # incremented phase. Wrapped coordinates made stars and meteors jump
        # back to their starting positions at the end of each cycle.
        elapsed = time.monotonic() - self._animation_started
        speed = 0.55 if self._motion_level == "subtle" else 1.65
        self._animation_phase = elapsed * speed
        side = min(self.width(), self.height())
        surface = QtCore.QRect(
            int((self.width() - side) / 2),
            int((self.height() - side) / 2),
            side,
            side,
        )
        self.update(surface)

    def _advance_interactions(self) -> None:
        now = time.monotonic()
        elapsed = min(0.05, now - self._last_interaction_tick)
        self._last_interaction_tick = now
        delta = elapsed / (0.09 if self._motion_level == "subtle" else 0.075)
        if self._preview_opacity < self._preview_target_opacity:
            self._preview_opacity = min(self._preview_target_opacity, self._preview_opacity + delta)
        elif self._preview_opacity > self._preview_target_opacity:
            self._preview_opacity = max(self._preview_target_opacity, self._preview_opacity - delta)
        active_transition = time.monotonic() - self._stone_transition_started < self._stone_transition_duration
        if not active_transition:
            self._stone_transitions.clear()
        self.update()
        if not active_transition and abs(self._preview_opacity - self._preview_target_opacity) < 0.001:
            self._interaction_timer.stop()

    def _start_interaction_animation(self) -> None:
        if self._motion_level == "off":
            return
        self._last_interaction_tick = time.monotonic()
        self._interaction_timer.start()

    def set_stone_material(self, material: str) -> None:
        """Set the material used to render placed and preview stones."""
        if material in STONE_MATERIALS:
            self._stone_material = STONE_MATERIALS[material]
            self.update()

    def set_game(self, game: GoGame) -> None:
        """Set the model snapshot to draw."""
        previous = self._board_snapshot
        if self._game is not game or previous != game.board:
            self._clear_pointer()
        if previous and len(previous) != game.size:
            previous = None
            self._stone_transitions.clear()
        transitions: dict[tuple[int, int], tuple[int, str]] = {}
        if previous is not None and previous != game.board and self._motion_level != "off":
            for y, (old_row, new_row) in enumerate(zip(previous, game.board)):
                for x, (old_color, new_color) in enumerate(zip(old_row, new_row)):
                    if old_color == new_color:
                        continue
                    if old_color:
                        transitions[(x, y)] = (old_color, "out")
                    if new_color:
                        transitions[(x, y)] = (new_color, "in")
            if len(transitions) <= 18:
                self._stone_transitions = transitions
                self._stone_transition_started = time.monotonic()
                self._stone_transition_duration = 0.14 if self._motion_level == "subtle" else 0.19
                self._start_interaction_animation()
            else:
                self._stone_transitions.clear()
        elif previous == game.board:
            self._stone_transitions.clear()
        self._game = game
        self._board_snapshot = game.board
        self.update()

    def set_candidate_hints(self, hints: list[CandidateHint]) -> None:
        """Send the same annotations to the painter and the QML board."""
        points = tuple(hints)
        if self._analysis_points != points:
            self._analysis_points = points
            self.candidatesChanged.emit([asdict(hint) for hint in hints])
            self.update()

    def set_ownership(self, values: tuple[float, ...] | list[float], board_size: int) -> None:
        """Display KataGo ownership as a subtle heat map beneath stones."""
        self._ownership = tuple(values)
        self._ownership_size = board_size
        self.ownershipChanged.emit(list(values))
        self.update()

    def set_rule_markers(self, markers: list[list]) -> None:
        self._rule_markers = markers
        self.update()

    def set_markup(self, properties: dict[str, list[str]]) -> None:
        """Set SGF annotations for the currently displayed node."""
        keys = ("TR", "SQ", "CR", "MA", "LB", "AR", "LN")
        self._markup_properties = {key: list(properties.get(key, [])) for key in keys}
        self.markupChanged.emit(self._markup_properties)
        self.update()

    def set_markup_mode(self, mode: str = "") -> None:
        """Route the next board click to a markup tool instead of playing."""
        self._clear_pointer()
        self._markup_mode = mode
        if self._quick is not None:
            self._quick.rootObject().setProperty("marking", bool(mode))
        self.setCursor(
            QtCore.Qt.CursorShape.CrossCursor
            if mode
            else QtCore.Qt.CursorShape.ArrowCursor
        )

    def _grid_geometry(self) -> tuple[float, float, float]:
        size = self._game.size if self._game else 19
        side = min(self.width(), self.height())
        frame = max(14.0, min(24.0, side * 0.03))
        content_side = max(0.0, side - 2 * (frame + 9.0))
        margin = content_side * 0.075
        span = max(0.0, content_side - 2 * margin)
        step = span / max(1, size - 1)
        left = (self.width() - content_side) / 2 + margin
        top = (self.height() - content_side) / 2 + margin
        return left, top, step

    def _point_at(self, position: QtCore.QPointF | QtCore.QPoint) -> tuple[int, int] | None:
        if self._game is None:
            return None
        left, top, step = self._grid_geometry()
        if step <= 0:
            return None
        x = round((position.x() - left) / step)
        y = round((position.y() - top) / step)
        if not (0 <= x < self._game.size and 0 <= y < self._game.size):
            return None
        if abs(position.x() - (left + x * step)) > step * 0.48:
            return None
        if abs(position.y() - (top + y * step)) > step * 0.48:
            return None
        return x, y

    def _clear_pointer(self) -> None:
        if self._touch_point is not None:
            self.touchChanged.emit([])
        self._touch_point = self._touch_confirm = self._hover_point = None
        self._preview_target_opacity = self._preview_opacity = 0.0
        self.update()

    def _activate_point(self, point: tuple[int, int]) -> None:
        if self.previewing_variation:
            return
        if self._markup_mode:
            mode = self._markup_mode
            self.markupRequested.emit(*point, mode)
            return
        for hint in self._analysis_points:
            if (hint.x, hint.y) == point:
                self.candidateClicked.emit(hint.vertex)
                return
        self.point_clicked.emit(*point)

    def bind_quick_board(self, widget) -> None:
        """Share the same touch confirmation state with the Qt Quick canvas."""
        self._quick = widget
        widget.setAttribute(QtCore.Qt.WidgetAttribute.WA_AcceptTouchEvents)
        widget.installEventFilter(self)
        quick = widget.rootObject()
        self.ownershipChanged.connect(lambda values: quick.setProperty("ownership", values))
        self.markupChanged.connect(lambda props: quick.setProperty("markup", props))
        self.touchChanged.connect(lambda point: quick.setProperty("touchPoint", point))
        quick.playRequested.connect(lambda x, y: self._activate_point((x, y)))

    def eventFilter(self, watched, event) -> bool:
        if watched is self._quick and self._handle_touch(event, watched):
            return True
        return super().eventFilter(watched, event)

    def event(self, event: QtCore.QEvent) -> bool:
        return self._handle_touch(event) or super().event(event)

    def _handle_touch(self, event, quick=None) -> bool:
        kind = event.type()
        types = QtCore.QEvent.Type
        if kind in (types.TouchBegin, types.TouchUpdate, types.TouchEnd, types.TouchCancel):
            event.accept()
            points = event.points()
            if kind == types.TouchBegin:
                self._touch_cancelled = False
            if kind == types.TouchCancel or len(points) != 1 or self.previewing_variation:
                self._touch_cancelled = True
                self._clear_pointer()
            if not self._touch_cancelled:
                pos = points[0].position()
                if quick is not None and self._game:
                    span = min(quick.width(), quick.height()) * .94 * .85
                    step = span / max(1, self._game.size - 1)
                    x = round((pos.x() - (quick.width() - span) / 2) / step) if step else -1
                    y = round((pos.y() - (quick.height() - span) / 2) / step) if step else -1
                    point = (x, y) if 0 <= x < self._game.size and 0 <= y < self._game.size else None
                else:
                    point = self._point_at(pos)
                self._touch(kind, point)
            return True
        return False

    def _touch(self, kind, point) -> None:
        """A drag previews; only a separate tap at that intersection plays."""
        if point is None:
            self._clear_pointer()
            return
        direct = self._markup_mode or any((c.x, c.y) == point for c in self._analysis_points)
        if not direct and self._game.board[point[1]][point[0]] != EMPTY:
            self._clear_pointer()
            return
        if kind == QtCore.QEvent.Type.TouchBegin:
            self._touch_confirm = self._touch_point
        if self._touch_confirm != point:
            self._touch_confirm = None
        if kind == QtCore.QEvent.Type.TouchEnd and (direct or self._touch_confirm == point):
            self._clear_pointer()
            self._activate_point(point)
            return
        self._touch_point = self._hover_point = point
        self.touchChanged.emit([] if direct else list(point))
        self._preview_target_opacity = self._preview_opacity = 0.0 if direct else 1.0
        self.update()

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._touch_point is not None:
            self._clear_pointer()
        point = self._point_at(event.position())
        if (self.previewing_variation or self._markup_mode
                or (point is not None and self._game.board[point[1]][point[0]] != EMPTY)
                or any((c.x, c.y) == point for c in self._analysis_points)):
            point = None
        if point != self._hover_point:
            self._hover_point = point
            self._preview_target_opacity = 1.0 if point is not None else 0.0
            if self._motion_level != "off":
                self._start_interaction_animation()
            else:
                self._preview_opacity = self._preview_target_opacity
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QtCore.QEvent) -> None:
        if self._touch_point is None:
            self._clear_pointer()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._clear_pointer()
            point = self._point_at(event.position())
            if point is not None:
                self._activate_point(point)
        super().mousePressEvent(event)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        dark = self._ui_theme not in ("Warm light", "Mimi Mode")
        outside_color = "#0b1018" if dark else "#e7edf2"
        if self._ui_theme == "Mimi Mode":
            outside_color = "#fff4e8"
        painter.fillRect(self.rect(), QtGui.QColor(outside_color))
        if self._game is None:
            painter.end()
            return

        left, top, step = self._grid_geometry()
        side = min(self.width(), self.height())
        frame = max(14.0, min(24.0, side * 0.03))
        outer = QtCore.QRectF(
            (self.width() - side) / 2 + frame,
            (self.height() - side) / 2 + frame,
            side - frame * 2,
            side - frame * 2,
        )
        shadow_rect = outer.translated(0, 8)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(0, 0, 0, 86 if dark else 42))
        painter.drawRoundedRect(shadow_rect, 18, 18)
        bezel = QtGui.QLinearGradient(outer.topLeft(), outer.bottomRight())
        bezel.setColorAt(0, QtGui.QColor("#344252" if dark else "#d2dbe4"))
        bezel.setColorAt(1, QtGui.QColor("#1c2734" if dark else "#bac7d3"))
        if self._ui_theme == "Mimi Mode":
            bezel.setColorAt(0, QtGui.QColor("#ffe6cf"))
            bezel.setColorAt(1, QtGui.QColor("#eab791"))
        painter.setBrush(bezel)
        painter.setPen(QtGui.QPen(QtGui.QColor("#425267" if dark else "#c4ced8"), 1))
        painter.drawRoundedRect(outer, 18, 18)
        surface = outer.adjusted(9, 9, -9, -9)
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(surface, 12, 12)
        painter.save()
        painter.setClipPath(clip)
        if self._material_strength < 100:
            base = QtGui.QColor("#ddb46e" if self._board_material in ("wood", "mimi") else "#101827")
            painter.fillRect(surface, base)
        painter.setOpacity(self._material_strength / 100.0)
        painter.drawImage(surface, board_texture(self._board_material))
        painter.setOpacity(1.0)
        if self._board_material in ("starfield", "night_sky"):
            self._draw_animated_sky(painter, surface)
        last = left + (self._game.size - 1) * step
        bottom = top + (self._game.size - 1) * step
        line_color = {
            "wood": "#392a1b",
            "mimi": "#804424",
            "starfield": "#a9b8df",
            "night_sky": "#c4d4e8",
        }[self._board_material]
        pen = QtGui.QPen(QtGui.QColor(line_color), max(1.0, step * 0.035))
        painter.setPen(pen)
        for index in range(self._game.size):
            offset = index * step
            painter.drawLine(QtCore.QPointF(left + offset, top), QtCore.QPointF(left + offset, bottom))
            painter.drawLine(QtCore.QPointF(left, top + offset), QtCore.QPointF(last, top + offset))

        self._draw_star_points(painter, left, top, step)
        if self._ownership_size == self._game.size and len(self._ownership) == self._game.size ** 2:
            painter.save()
            for index, owner in enumerate(self._ownership):
                x, y = index % self._game.size, index // self._game.size
                if abs(owner) <= 0.2 or self._game.board[y][x]:
                    continue
                side = step * (0.13 + 0.22 * min(1, abs(owner)))
                painter.setBrush(QtGui.QColor("#fff9ed" if owner > 0 else "#202a37"))
                painter.setPen(QtGui.QPen(QtGui.QColor("#202a37" if owner > 0 else "#fff9ed"), max(1, step * .04)))
                painter.drawRect(QtCore.QRectF(left + x*step - side/2, top + y*step - side/2, side, side))
            painter.restore()
        self._draw_analysis_points(painter, left, top, step)
        if self._touch_point is not None and self._preview_opacity:
            x, y = self._touch_point
            painter.save()
            for color, width in (("#f5ffff", 3.5), ("#067a82", 1.8)):
                painter.setPen(QtGui.QPen(QtGui.QColor(color), width))
                painter.drawLine(QtCore.QPointF(left, top + y*step), QtCore.QPointF(last, top + y*step))
                painter.drawLine(QtCore.QPointF(left + x*step, top), QtCore.QPointF(left + x*step, bottom))
            painter.restore()
        diameter = step * 0.88
        for y, row in enumerate(self._game.board):
            for x, color in enumerate(row):
                transition = self._stone_transitions.get((x, y))
                if color == EMPTY and not transition:
                    continue
                center = QtCore.QPointF(left + x * step, top + y * step)
                stone_color, transition_kind = transition if transition else (color, "")
                transition_progress = min(
                    1.0,
                    max(0.0, (time.monotonic() - self._stone_transition_started) / self._stone_transition_duration),
                ) if transition else 1.0
                if transition_kind == "in":
                    eased = 1.0 - (1.0 - transition_progress) ** 3
                    scale = 0.68 + 0.32 * eased + 0.06 * math.sin(math.pi * transition_progress) * (1 - transition_progress)
                    opacity = eased
                elif transition_kind == "out":
                    scale = 1.0 - 0.22 * transition_progress
                    opacity = 1.0 - transition_progress
                else:
                    scale = 1.0
                    opacity = 1.0
                target = QtCore.QRectF(
                    center.x() - diameter * scale / 2,
                    center.y() - diameter * scale / 2,
                    diameter * scale,
                    diameter * scale,
                )
                painter.save()
                painter.setOpacity(opacity)
                shadow_center = QtCore.QPointF(
                    center.x() + diameter * 0.08,
                    center.y() + diameter * 0.15,
                )
                shadow = QtGui.QRadialGradient(
                    shadow_center,
                    diameter * 0.56,
                )
                shadow.setColorAt(0, QtGui.QColor(0, 0, 0, 125))
                shadow.setColorAt(0.55, QtGui.QColor(0, 0, 0, 70))
                shadow.setColorAt(1, QtGui.QColor(0, 0, 0, 0))
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.setBrush(shadow)
                painter.drawEllipse(
                    shadow_center,
                    diameter * 0.56,
                    diameter * 0.45,
                )
                pixmap = stone_pixmap(stone_color, self._stone_material)
                if self._material_strength < 100 and self._stone_material != "classic":
                    base = stone_pixmap(stone_color, "classic")
                    painter.drawPixmap(target, base, QtCore.QRectF(base.rect()))
                    painter.setOpacity(self._material_strength / 100.0)
                    painter.drawPixmap(target, pixmap, QtCore.QRectF(pixmap.rect()))
                    painter.setOpacity(1.0)
                else:
                    painter.drawPixmap(target, pixmap, QtCore.QRectF(pixmap.rect()))
                self._draw_sphere_lighting(painter, target)
                painter.restore()

        move = self._game.last_move
        if move is not None and move.point is not None:
            x, y = move.point
            center = QtCore.QPointF(left + x * step, top + y * step)
            marker = step * 0.24
            painter.setPen(QtGui.QPen(QtGui.QColor("#c52b23"), max(1.5, step * 0.055)))
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, marker, marker)

        if self._hover_point is not None and not self.previewing_variation:
            x, y = self._hover_point
            if self._game.board[y][x] == EMPTY:
                center = QtCore.QPointF(left + x * step, top + y * step)
                target = QtCore.QRectF(center.x() - diameter / 2, center.y() - diameter / 2, diameter, diameter)
                preview = stone_preview(self._game.to_play, self._stone_material)
                painter.save()
                painter.setOpacity(self._preview_opacity)
                painter.drawPixmap(target, preview, QtCore.QRectF(preview.rect()))
                painter.restore()
        if self._rule_markers:
            painter.save()
            font = painter.font()
            font.setBold(True)
            font.setPixelSize(max(9, round(step * 0.4)))
            painter.setFont(font)
            radius = step * 0.245
            for point, symbol, ink, background in self._rule_markers:
                x, y = point % self._game.size, point // self._game.size
                rect = QtCore.QRectF(left + x*step - radius, top + y*step - radius, 2*radius, 2*radius)
                painter.setPen(QtGui.QPen(QtGui.QColor(ink), 0.8))
                painter.setBrush(QtGui.QColor(background))
                painter.drawEllipse(rect)
                painter.drawText(rect, QtCore.Qt.AlignmentFlag.AlignCenter, symbol)
            painter.restore()
        self._draw_markup(painter, left, top, step)
        painter.restore()
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 36 if dark else 120), 1))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(surface, 12, 12)
        now = time.monotonic()
        self._fps_frames += 1
        elapsed = now - self._fps_started
        if elapsed >= 1.0:
            self._render_fps = round(self._fps_frames / elapsed)
            self._fps_frames = 0
            self._fps_started = now
        if self._show_performance:
            painter.setPen(QtGui.QColor("#d8e4f4"))
            painter.setBrush(QtGui.QColor(8, 14, 24, 190))
            badge = QtCore.QRectF(surface.left() + 8, surface.top() + 8, 82, 25)
            painter.drawRoundedRect(badge, 8, 8)
            painter.drawText(badge, QtCore.Qt.AlignmentFlag.AlignCenter, f"{self._render_fps} FPS")
        painter.end()

    def _draw_markup(
        self,
        painter: QtGui.QPainter,
        left: float,
        top: float,
        step: float,
    ) -> None:
        size = self._game.size
        ink = QtGui.QColor("#d6422f" if self._board_material in ("wood", "mimi") else "#ffd166")
        pen = QtGui.QPen(ink, max(1.5, step * 0.075))
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)

        def point(value: str) -> QtCore.QPointF | None:
            if len(value) != 2:
                return None
            x, y = ord(value[0]) - ord("a"), ord(value[1]) - ord("a")
            if not (0 <= x < size and 0 <= y < size):
                return None
            return QtCore.QPointF(left + x * step, top + y * step)

        radius = step * 0.34
        for key in ("TR", "SQ", "CR", "MA"):
            for value in self._markup_properties[key]:
                center = point(value)
                if center is None:
                    continue
                if key == "CR":
                    painter.drawEllipse(center, radius, radius)
                elif key == "SQ":
                    painter.drawRect(QtCore.QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2))
                elif key == "MA":
                    painter.drawLine(center + QtCore.QPointF(-radius, -radius), center + QtCore.QPointF(radius, radius))
                    painter.drawLine(center + QtCore.QPointF(-radius, radius), center + QtCore.QPointF(radius, -radius))
                else:
                    path = QtGui.QPainterPath(
                        center + QtCore.QPointF(0, -radius)
                    )
                    path.lineTo(center + QtCore.QPointF(radius, radius * 0.8))
                    path.lineTo(center + QtCore.QPointF(-radius, radius * 0.8))
                    path.closeSubpath()
                    painter.drawPath(path)

        for value in self._markup_properties["LB"]:
            point_value, separator, label = value.partition(":")
            center = point(point_value)
            if center is None or not separator:
                continue
            font = painter.font()
            font.setBold(True)
            font.setPointSizeF(max(8.0, step * 0.32))
            painter.setFont(font)
            painter.setPen(QtGui.QColor("#f4f6fb" if self._board_material in ("starfield", "night_sky") else "#20170e"))
            painter.drawText(QtCore.QRectF(center.x() - step * 0.4, center.y() - step * 0.4, step * 0.8, step * 0.8), QtCore.Qt.AlignmentFlag.AlignCenter, label)
            painter.setPen(pen)

        for key in ("AR", "LN"):
            for value in self._markup_properties[key]:
                start, separator, end = value.partition(":")
                first, last = point(start), point(end)
                if not separator or first is None or last is None:
                    continue
                painter.drawLine(first, last)
                if key == "AR":
                    direction = last - first
                    unit = direction / max(1.0, math.hypot(direction.x(), direction.y()))
                    perpendicular = QtCore.QPointF(-unit.y(), unit.x())
                    base = last - unit * (step * 0.38)
                    painter.drawLine(last, base + perpendicular * (step * 0.2))
                    painter.drawLine(last, base - perpendicular * (step * 0.2))

    def _draw_analysis_points(
        self,
        painter: QtGui.QPainter,
        left: float,
        top: float,
        step: float,
    ) -> None:
        if not self._analysis_points:
            return
        for hint in self._analysis_points:
            if self._game.board[hint.y][hint.x] != EMPTY:
                continue
            center = QtCore.QPointF(left + hint.x * step, top + hint.y * step)
            radius = step * (0.32 if hint.uncertain else 0.46)
            bounds = QtCore.QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
            fill = QtGui.QColor(hint.fill)
            fill.setAlphaF(0.62 if hint.uncertain else 1.0)
            painter.setBrush(fill)
            border = max(.8, step * .027)
            painter.setPen(QtGui.QPen(QtGui.QColor(26, 31, 37, 140), border))
            painter.drawEllipse(bounds)
            if hint.best:
                painter.setPen(QtGui.QPen(QtGui.QColor("#0ac8fa"), max(1.6, step * .065)))
                painter.drawEllipse(bounds.adjusted(border, border, -border, -border))
            label = hint.label_for_step(step)
            if label:
                font = painter.font()
                font.setBold(True)
                font.setPixelSize(max(7, round(min(16, step*.53) if step < 27 else min(20, step*.35))))
                painter.save()
                painter.setFont(font)
                painter.setPen(QtGui.QColor(hint.ink))
                text_width = max(1, painter.fontMetrics().horizontalAdvance(label))
                painter.translate(center)
                painter.scale(min(1, radius*1.78/text_width), 1)
                rect = QtCore.QRectF(-step*2, -radius, step*4, 2*radius)
                painter.drawText(rect, QtCore.Qt.AlignmentFlag.AlignCenter, label)
                painter.restore()

    @staticmethod
    def _draw_sphere_lighting(painter: QtGui.QPainter, target: QtCore.QRectF) -> None:
        """Add directional highlights and edge shading at board display size."""
        diameter = target.width()
        center = target.center()
        painter.save()
        clip = QtGui.QPainterPath()
        clip.addEllipse(target)
        painter.setClipPath(clip)

        # Keep the desktop highlight profile aligned with the web canvas renderer.
        radius = diameter / 2
        light_center = QtCore.QPointF(center.x() - radius * 0.4, center.y() - radius * 0.48)
        light = QtGui.QRadialGradient(light_center, radius * 1.36)
        light.setColorAt(0, QtGui.QColor(255, 255, 255, 82))
        light.setColorAt(0.38, QtGui.QColor(255, 255, 255, 25))
        light.setColorAt(1, QtGui.QColor(255, 255, 255, 0))
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(light)
        painter.drawEllipse(target)

        shade = QtGui.QRadialGradient(
            QtCore.QPointF(center.x() + radius * 0.68, center.y() + radius * 0.7),
            radius * 1.12,
        )
        shade.setColorAt(0, QtGui.QColor(0, 0, 0, 98))
        shade.setColorAt(0.52, QtGui.QColor(0, 0, 0, 30))
        shade.setColorAt(1, QtGui.QColor(0, 0, 0, 0))
        painter.setBrush(shade)
        painter.drawEllipse(target)

        specular = QtGui.QRadialGradient(
            QtCore.QPointF(center.x() - radius * 0.48, center.y() - radius * 0.56),
            radius * 0.36,
        )
        specular.setColorAt(0, QtGui.QColor(255, 255, 255, 190))
        specular.setColorAt(0.42, QtGui.QColor(255, 255, 255, 95))
        specular.setColorAt(1, QtGui.QColor(255, 255, 255, 0))
        painter.setBrush(specular)
        painter.drawEllipse(
            QtCore.QRectF(
                center.x() - radius * 0.8,
                center.y() - radius * 0.84,
                radius * 0.7,
                radius * 0.5,
            )
        )

        rim = target.adjusted(diameter * 0.11, diameter * 0.11, -diameter * 0.11, -diameter * 0.11)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 125), max(0.7, diameter * 0.025)))
        painter.drawArc(rim, 38 * 16, 105 * 16)
        painter.restore()

    def _draw_animated_sky(self, painter: QtGui.QPainter, surface: QtCore.QRectF) -> None:
        """Draw inexpensive animated nebula light and softly twinkling stars."""
        painter.save()
        painter.setClipRect(surface)
        phase = self._animation_phase
        side = surface.width()
        glow_colors = (
            (QtGui.QColor(108, 77, 255, 112), QtGui.QColor(24, 191, 235, 86))
            if self._board_material == "starfield"
            else (QtGui.QColor(43, 177, 223, 102), QtGui.QColor(184, 94, 218, 78))
        )
        for index, color in enumerate(glow_colors):
            angle = phase * (0.8 if index == 0 else -0.57) + index * 2.5
            center = QtCore.QPointF(
                surface.left() + side * (0.5 + 0.3 * math.cos(angle)),
                surface.top() + side * (0.5 + 0.27 * math.sin(angle)),
            )
            gradient = QtGui.QRadialGradient(center, side * 0.36)
            gradient.setColorAt(0, color)
            edge = QtGui.QColor(color)
            edge.setAlpha(0)
            gradient.setColorAt(1, edge)
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(gradient)
            painter.drawEllipse(center, side * 0.36, side * 0.36)

        # Broad, slowly bending aurora ribbons make the sky's motion visible
        # while the grid is redrawn on top and stays crisp.
        ribbon_colors = (
            (QtGui.QColor(67, 232, 225), QtGui.QColor(175, 89, 255))
            if self._board_material == "starfield"
            else (QtGui.QColor(100, 212, 244), QtGui.QColor(201, 123, 235))
        )
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        for index, color in enumerate(ribbon_colors):
            angle = phase * (0.7 if index == 0 else -0.52) + index * 2.1
            base_y = 0.38 + index * 0.23 + 0.13 * math.sin(angle)
            path = QtGui.QPainterPath(
                QtCore.QPointF(surface.left() - side * 0.12, surface.top() + side * base_y)
            )
            path.cubicTo(
                surface.left() + side * 0.25,
                surface.top() + side * (base_y - 0.2 * math.cos(angle)),
                surface.left() + side * 0.68,
                surface.top() + side * (base_y + 0.18 * math.sin(angle + 1.2)),
                surface.left() + side * 1.12,
                surface.top() + side * (base_y - 0.14 * math.cos(angle + 0.8)),
            )
            painter.setPen(
                QtGui.QPen(
                    QtGui.QColor(color.red(), color.green(), color.blue(), 9),
                    side * 0.105,
                    QtCore.Qt.PenStyle.SolidLine,
                    QtCore.Qt.PenCapStyle.RoundCap,
                )
            )
            painter.drawPath(path)
            painter.setPen(
                QtGui.QPen(
                    QtGui.QColor(color.red(), color.green(), color.blue(), 24),
                    side * 0.043,
                    QtCore.Qt.PenStyle.SolidLine,
                    QtCore.Qt.PenCapStyle.RoundCap,
                )
            )
            painter.drawPath(path)
            painter.setPen(
                QtGui.QPen(
                    QtGui.QColor(218, 250, 255, 65),
                    max(1.0, side * 0.0045),
                    QtCore.Qt.PenStyle.SolidLine,
                    QtCore.Qt.PenCapStyle.RoundCap,
                )
            )
            painter.drawPath(path)

        # The meteor enters from outside the left edge, crosses the board, and
        # exits the right edge. The long quiet gap makes each repeat invisible.
        meteor_progress = ((time.monotonic() - self._animation_started) % 24.0) / 24.0
        if meteor_progress < 0.22:
            travel = meteor_progress / 0.22
            x = surface.left() + side * (-0.12 + travel * 1.24)
            y = surface.top() + side * (0.12 + travel * 0.64)
            meteor = QtCore.QPointF(x, y)
            tail = QtCore.QPointF(x - side * 0.11, y - side * 0.055)
            fade = min(1.0, travel / 0.12, (1.0 - travel) / 0.12)
            painter.setPen(QtGui.QPen(QtGui.QColor(160, 203, 255, int(75 * fade)), max(2.0, side * 0.009)))
            painter.drawLine(tail, meteor)
            painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, int(235 * fade)), max(1.5, side * 0.004)))
            painter.drawPoint(meteor)

        for index in range(42):
            x = (index * 0.61803398875) % 1.0
            y = (index * 0.75487766625 + 0.17) % 1.0
            twinkle = (1 + math.sin(phase * 3.2 + index * 2.13)) / 2
            alpha = int(25 + twinkle * 220)
            point = QtCore.QPointF(
                surface.left() + x * side,
                surface.top() + y * side,
            )
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QColor(230, 239, 255, alpha))
            radius = 0.7 + twinkle * 1.2
            painter.drawEllipse(point, radius, radius)
        painter.restore()

    def _draw_star_points(self, painter: QtGui.QPainter, left: float, top: float, step: float) -> None:
        size = self._game.size
        if size == 19:
            coordinates = (3, 9, 15)
        elif size == 13:
            coordinates = (3, 6, 9)
        elif size == 9:
            coordinates = (2, 4, 6)
        else:
            coordinates = (size // 2,)
        star_color = {
            "wood": "#392a1b",
            "mimi": "#804424",
            "starfield": "#fff0bd",
            "night_sky": "#e5efff",
        }[self._board_material]
        radius = max(2.2, step * 0.095)
        for x in coordinates:
            for y in coordinates:
                center = QtCore.QPointF(left + x * step, top + y * step)
                # A subtle halo separates each hoshi from busy cosmic textures.
                painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 95), max(1.0, step * 0.06)))
                painter.setBrush(QtGui.QColor(255, 255, 255, 34))
                painter.drawEllipse(center, radius * 1.9, radius * 1.9)
                painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 165), max(0.8, step * 0.035)))
                painter.setBrush(QtGui.QColor(star_color))
                painter.drawEllipse(center, radius, radius)
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.setBrush(QtGui.QColor(255, 255, 255, 115))
                painter.drawEllipse(
                    QtCore.QPointF(center.x() - radius * 0.2, center.y() - radius * 0.2),
                    radius * 0.28,
                    radius * 0.28,
                )
