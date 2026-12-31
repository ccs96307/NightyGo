"""A graphical SGF tree with vertical move lines and visible forks."""

from __future__ import annotations

import time

from PySide6 import QtCore, QtGui, QtWidgets

from nightygo.i18n import translate
from nightygo.materials import STONE_MATERIALS
from nightygo.model import BLACK, WHITE
from nightygo.preview import stone_pixmap
from nightygo.sgf import SgfNode


class _MoveItem(QtWidgets.QGraphicsObject):
    clicked = QtCore.Signal(object)

    def __init__(
        self,
        node: SgfNode,
        move_number: int,
        color: int | None,
        selected: bool,
        tooltip: str,
        font_size: int,
        stone_material: str,
        accent: QtGui.QColor,
    ) -> None:
        super().__init__()
        self.node = node
        self.move_number = move_number
        self.color = color
        self.selected = selected
        self.font_size = font_size
        self.stone_material = stone_material
        self.accent = accent
        self.radius = max(12.0, font_size * 0.9)
        self.setToolTip(tooltip)
        self.setAcceptedMouseButtons(QtCore.Qt.MouseButton.LeftButton)
        self.setZValue(1)

    def boundingRect(self) -> QtCore.QRectF:
        return QtCore.QRectF(-self.radius, -self.radius, self.radius * 2, self.radius * 2)

    def paint(self, painter, _option, _widget=None) -> None:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        if self.color is None:
            painter.setPen(QtGui.QPen(QtGui.QColor("#756550"), 1.5))
            painter.setBrush(QtGui.QColor("#e0b96f"))
            painter.drawEllipse(self.boundingRect().adjusted(4, 4, -4, -4))
        else:
            image = stone_pixmap(self.color, self.stone_material)
            image_rect = self.boundingRect().adjusted(1, 1, -1, -1)
            painter.drawPixmap(image_rect, image, QtCore.QRectF(image.rect()))
        if self.selected:
            halo = QtGui.QColor(self.accent)
            halo.setAlpha(48)
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(self.boundingRect().adjusted(-3, -3, 3, 3))
            painter.setPen(QtGui.QPen(self.accent, 2.5))
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            painter.drawEllipse(self.boundingRect().adjusted(0, 0, 0, 0))
        if self.move_number and self.color is not None:
            text = QtGui.QColor("#fffdf8" if self.color == BLACK else "#24211d")
            painter.setPen(text)
            font = painter.font()
            font.setPointSizeF(max(8.0, self.font_size * 0.52))
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(
                self.boundingRect(),
                QtCore.Qt.AlignmentFlag.AlignCenter,
                str(self.move_number),
            )

    def mousePressEvent(self, event) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.clicked.emit(self.node)
            event.accept()
            return
        super().mousePressEvent(event)


class GameTreeView(QtWidgets.QGraphicsView):
    """Draw move sequences vertically and fork only where SGF branches."""

    node_selected = QtCore.Signal(object)
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QtWidgets.QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        self.setDragMode(QtWidgets.QGraphicsView.DragMode.ScrollHandDrag)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setMinimumWidth(210)
        self.setBackgroundBrush(QtGui.QColor("#faf8f3"))
        self._font_size = 14
        self._stone_material = "classic"
        self._main_only = False
        self._root = None
        self._current = None
        self._board_size = 19
        self._language = "en"
        self._theme = "Dark"
        self._motion_level = "full"
        self._accent = QtGui.QColor("#69e2cf")
        self._connector = QtGui.QColor("#506178")
        self._path_highlights: list[QtWidgets.QGraphicsPathItem] = []
        self._path_animation_started = 0.0
        self._path_animation_timer = QtCore.QTimer(self)
        self._path_animation_timer.setInterval(16)
        self._path_animation_timer.timeout.connect(self._advance_path_highlight)
        self._scroll_animation_group: QtCore.QParallelAnimationGroup | None = None
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        dark = theme not in ("Warm light", "Mimi Mode")
        self._accent = QtGui.QColor("#69e2cf" if dark else "#087e76")
        self._connector = QtGui.QColor("#506178" if dark else "#aebac7")
        self.setBackgroundBrush(QtGui.QColor("#0e1621" if dark else "#f3f6f9"))
        if theme == "Mimi Mode":
            self._accent = QtGui.QColor("#b64c12")
            self._connector = QtGui.QColor("#c69778")
            self.setBackgroundBrush(QtGui.QColor("#fff7ef"))
        if self._root is not None:
            self.set_tree(self._root, self._current, self._board_size)

    def set_language(self, language: str) -> None:
        self._language = language
        if self._root is not None:
            self.set_tree(self._root, self._current, self._board_size)

    def set_font_size(self, size: int) -> None:
        """Resize move labels and nodes with the application font setting."""
        self._font_size = size
        if self._root is not None:
            self.set_tree(self._root, self._current, self._board_size)

    def set_motion_level(self, level: str) -> None:
        """Enable or suppress tree selection and path motion."""
        self._motion_level = level if level in ("off", "subtle", "full") else "full"
        if self._motion_level == "off":
            self._path_animation_timer.stop()
            for item in self._path_highlights:
                item.setOpacity(0.92)
            self._path_highlights.clear()
            if self._scroll_animation_group:
                self._scroll_animation_group.stop()
                self._scroll_animation_group.deleteLater()
                self._scroll_animation_group = None

    def set_stone_material(self, material: str) -> None:
        """Set the material used for move markers in the tree."""
        self._stone_material = STONE_MATERIALS.get(material, "classic")
        if self._root is not None:
            self.set_tree(self._root, self._current, self._board_size)

    def set_main_only(self, enabled: bool) -> None:
        self._main_only = enabled
        if self._root is not None:
            self.set_tree(self._root, self._current, self._board_size)

    def fit_tree(self) -> None:
        """Toggle overview without changing the current SGF selection."""
        if self._scroll_animation_group:
            self._scroll_animation_group.stop()
        if self.transform().isIdentity():
            self.fitInView(self.sceneRect(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
            if self.transform().m11() <= 1:
                return
        self.resetTransform()
        for item in self._scene.items():
            if isinstance(item, _MoveItem) and item.selected:
                self.centerOn(item)
                break

    def set_tree(self, root: SgfNode, current: SgfNode, board_size: int) -> None:
        """Replace the drawing with the supplied SGF tree and selection."""
        visible_path = _find_path(root, current)
        previous_current = self._current
        animate_selection = (
            previous_current is not None
            and previous_current is not current
            and self._motion_level != "off"
            and self.isVisible()
            and (not self._main_only or all(
                parent.children[0] is node for parent, node in zip(visible_path, visible_path[1:])
            ))
        )
        self._path_animation_timer.stop()
        self._path_highlights.clear()
        self._root = root
        self._current = current
        self._board_size = board_size
        self._scene.clear()
        selected_path = visible_path
        selected_path_ids = {id(node) for node in selected_path}
        diameter = max(24.0, self._font_size * 1.8)
        node_radius = max(12.0, self._font_size * 0.9)
        x_spacing = diameter + 48.0
        y_spacing = diameter + 32.0
        positions: dict[int, tuple[float, float]] = {}
        metadata: dict[int, tuple[int, int | None]] = {}
        self.resetTransform()
        # Each first child continues straight down. Allocate a new lane only
        # after reaching the leaf of the preceding variation.
        nodes = []
        lane = 0
        pending = [(root, 0, 0)]
        while pending:
            node, depth, number = pending.pop()
            nodes.append(node)
            positions[id(node)] = (lane * x_spacing, depth * y_spacing)
            color = BLACK if node.values("B") else WHITE if node.values("W") else None
            number += int(color is not None)
            metadata[id(node)] = (number, color)
            children = node.children[:1] if self._main_only else node.children
            if not children:
                lane += 1
            pending.extend((child, depth + 1, number) for child in reversed(children))

        for parent in nodes:
            parent_x, parent_y = positions[id(parent)]
            for child in parent.children:
                if id(child) not in positions:
                    continue
                child_x, child_y = positions[id(child)]
                path = QtGui.QPainterPath(
                    QtCore.QPointF(parent_x, parent_y + node_radius)
                )
                if abs(parent_x - child_x) < 0.01:
                    path.lineTo(child_x, child_y - node_radius)
                else:
                    middle_y = (parent_y + child_y) / 2
                    path.cubicTo(
                        parent_x,
                        middle_y,
                        child_x,
                        middle_y,
                        child_x,
                        child_y - node_radius,
                    )
                pen = QtGui.QPen(self._connector, 1.8)
                self._scene.addPath(path, pen)
                if id(parent) in selected_path_ids and id(child) in selected_path_ids:
                    active_pen = QtGui.QPen(self._accent, 3.4)
                    active_pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
                    active_path = self._scene.addPath(path, active_pen)
                    active_path.setZValue(0.5)
                    active_path.setOpacity(0.0 if animate_selection else 0.92)
                    self._path_highlights.append(active_path)

        for node in nodes:
            key = id(node)
            number, color = metadata[key]
            move_value = node.values("B") or node.values("W")
            details = [
                translate("Move {number}", self._language, number=number)
                if number
                else translate("Start", self._language)
            ]
            if color is not None:
                details.append(translate("Black" if color == BLACK else "White", self._language))
                point = move_value[0]
                if not point or (point == "tt" and board_size <= 19):
                    details.append(translate("Pass", self._language))
                else:
                    details.append(_format_point(point, board_size))
            comments = node.values("C")
            if comments:
                details.append(" ".join(comments))
            item = _MoveItem(
                node,
                number if color is not None else 0,
                color,
                node is current,
                " · ".join(details),
                self._font_size,
                self._stone_material,
                self._accent,
            )
            item.setPos(*positions[key])
            item.clicked.connect(self.node_selected)
            self._scene.addItem(item)

        self._scene.setSceneRect(self._scene.itemsBoundingRect().adjusted(-30, -30, 30, 30))
        selected_items = [
            item for item in self._scene.items()
            if isinstance(item, _MoveItem) and item.node is current
        ]
        if selected_items:
            if animate_selection:
                self._animate_scroll_to(selected_items[0])
                if self._path_highlights:
                    self._path_animation_started = time.monotonic()
                    self._path_animation_timer.start()
            else:
                self.centerOn(selected_items[0])

    def _advance_path_highlight(self) -> None:
        progress = min(1.0, (time.monotonic() - self._path_animation_started) / 0.18)
        eased = 1.0 - (1.0 - progress) ** 3
        for item in self._path_highlights:
            item.setOpacity(0.92 * eased)
        if progress >= 1.0:
            self._path_animation_timer.stop()

    def _animate_scroll_to(self, item: QtWidgets.QGraphicsItem) -> None:
        if self._scroll_animation_group:
            self._scroll_animation_group.stop()
            self._scroll_animation_group.deleteLater()
        center = self.mapFromScene(item.sceneBoundingRect().center())
        offset_x = center.x() - self.viewport().width() / 2
        offset_y = center.y() - self.viewport().height() / 2
        group = QtCore.QParallelAnimationGroup(self)
        duration = 150 if self._motion_level == "subtle" else 210
        for bar, offset in (
            (self.horizontalScrollBar(), offset_x),
            (self.verticalScrollBar(), offset_y),
        ):
            animation = QtCore.QPropertyAnimation(bar, b"value", group)
            animation.setDuration(duration)
            animation.setStartValue(bar.value())
            animation.setEndValue(max(bar.minimum(), min(bar.maximum(), int(bar.value() + offset))))
            animation.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
            group.addAnimation(animation)
        group.finished.connect(lambda group=group: self._finish_scroll_animation(group))
        self._scroll_animation_group = group
        group.start()

    def _finish_scroll_animation(self, group: QtCore.QParallelAnimationGroup) -> None:
        if self._scroll_animation_group is group:
            self._scroll_animation_group = None
        group.deleteLater()


def _walk_nodes(root: SgfNode):
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(reversed(node.children))


def _find_path(root: SgfNode, target: SgfNode) -> list[SgfNode]:
    """Return the root-to-node path, or an empty list if the target is detached."""
    pending: list[tuple[SgfNode, list[SgfNode]]] = [(root, [root])]
    while pending:
        node, path = pending.pop()
        if node is target:
            return path
        pending.extend((child, [*path, child]) for child in reversed(node.children))
    return []


def _format_point(value: str, board_size: int) -> str:
    x = ord(value[0]) - ord("a")
    y = ord(value[1]) - ord("a")
    column = chr(ord("A") + x + (1 if x >= 8 else 0))
    return f"{column}{board_size - y}"
