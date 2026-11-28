"""Cached stone images and translucent hover previews."""

from __future__ import annotations

import random
from functools import lru_cache
from pathlib import Path

from PySide6 import QtCore, QtGui

from nightygo.materials import STONE_MATERIALS

_STONE_FILES = {
    1: "black_stone.svg",
    2: "white_stone.svg",
}


@lru_cache(maxsize=2 * len(STONE_MATERIALS))
def stone_pixmap(color: int, material: str = "classic") -> QtGui.QPixmap:
    """Load or generate and cache a stone image."""
    if color not in _STONE_FILES:
        raise ValueError(f"Unsupported stone color: {color}")
    if material not in STONE_MATERIALS.values():
        raise ValueError(f"Unsupported stone material: {material}")
    if material == "mimi":
        return _cat_ear_stone(color)
    if material != "classic":
        return _textured_stone(color, material)
    image_path = Path(__file__).resolve().parent / "assets" / _STONE_FILES[color]
    pixmap = QtGui.QPixmap(str(image_path))
    if pixmap.isNull():
        raise FileNotFoundError(f"Could not load stone image: {image_path}")
    return pixmap


@lru_cache(maxsize=2 * len(STONE_MATERIALS))
def stone_preview(color: int, material: str = "classic") -> QtGui.QPixmap:
    """Return a cached semi-transparent stone preview."""
    source = stone_pixmap(color, material)
    preview = QtGui.QPixmap(source.size())
    preview.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(preview)
    painter.setOpacity(0.42)
    painter.drawPixmap(0, 0, source)
    painter.end()
    return preview


def _cat_ear_stone(color: int) -> QtGui.QPixmap:
    image = QtGui.QPixmap(250, 250)
    image.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
    for mirror in (False, True):
        painter.save()
        if mirror:
            painter.translate(250, 0)
            painter.scale(-1, 1)
        ear = QtGui.QPainterPath(QtCore.QPointF(38, 88))
        ear.quadTo(23, 47, 32, 12)
        ear.quadTo(42, -1, 86, 51)
        ear.closeSubpath()
        painter.setPen(QtGui.QPen(QtGui.QColor("#34313a" if color == 1 else "#bbb5b0"), 3))
        painter.setBrush(QtGui.QColor("#2e3037" if color == 1 else "#f9f8f4"))
        painter.drawPath(ear)
        inner = QtGui.QPainterPath(QtCore.QPointF(46, 63))
        inner.quadTo(37, 43, 39, 25)
        inner.quadTo(55, 36, 67, 52)
        inner.closeSubpath()
        painter.fillPath(inner, QtGui.QColor("#d99596" if color == 1 else "#e9b3a8"))
        painter.restore()
    painter.drawPixmap(QtCore.QRectF(12, 28, 226, 218), stone_pixmap(color), QtCore.QRectF(0, 0, 250, 250))
    painter.end()
    return image


def _textured_stone(color: int, material: str) -> QtGui.QPixmap:
    image = QtGui.QPixmap(250, 250)
    image.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    clip = QtGui.QPainterPath()
    clip.addEllipse(QtCore.QRectF(9, 9, 232, 232))
    painter.setClipPath(clip)

    if material == "starfield":
        colors = (
            ("#506ab9", "#191634", "#070916")
            if color == 1
            else ("#ffffff", "#d5e1ff", "#8995b8")
        )
        seed = 109 if color == 1 else 211
    else:
        colors = (
            ("#7b8792", "#313b48", "#171d27")
            if color == 1
            else ("#fffdf4", "#d9d8d1", "#9c9e9f")
        )
        seed = 317 if color == 1 else 419

    gradient = QtGui.QRadialGradient(80, 66, 225)
    gradient.setColorAt(0, QtGui.QColor(colors[0]))
    gradient.setColorAt(0.55, QtGui.QColor(colors[1]))
    gradient.setColorAt(1, QtGui.QColor(colors[2]))
    painter.fillRect(image.rect(), gradient)

    if material == "starfield":
        _draw_stars(painter, seed)
    else:
        _draw_moon_craters(painter, color, seed)
    edge_shade = QtGui.QRadialGradient(145, 150, 158)
    edge_shade.setColorAt(0, QtGui.QColor(0, 0, 0, 0))
    edge_shade.setColorAt(0.64, QtGui.QColor(0, 0, 0, 14))
    edge_shade.setColorAt(1, QtGui.QColor(0, 0, 0, 118))
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(edge_shade)
    painter.drawEllipse(QtCore.QRectF(10, 10, 230, 230))
    painter.end()

    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 145), 2.2))
    painter.drawEllipse(QtCore.QRectF(10, 10, 230, 230))
    rim_color = (
        QtGui.QColor(172, 198, 255, 115)
        if material == "starfield"
        else QtGui.QColor(255, 255, 255, 105)
    )
    painter.setPen(QtGui.QPen(rim_color, 1.5))
    painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    painter.drawArc(QtCore.QRectF(13, 13, 224, 224), 35 * 16, 112 * 16)

    highlight = QtGui.QRadialGradient(66, 54, 92)
    highlight.setColorAt(0, QtGui.QColor(255, 255, 255, 105))
    highlight.setColorAt(0.32, QtGui.QColor(255, 255, 255, 55))
    highlight.setColorAt(1, QtGui.QColor(255, 255, 255, 0))
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(highlight)
    painter.drawEllipse(QtCore.QRectF(20, 18, 138, 128))
    glint = QtGui.QRadialGradient(55, 47, 25)
    glint.setColorAt(0, QtGui.QColor(255, 255, 255, 155))
    glint.setColorAt(0.35, QtGui.QColor(255, 255, 255, 80))
    glint.setColorAt(1, QtGui.QColor(255, 255, 255, 0))
    painter.setBrush(glint)
    painter.drawEllipse(QtCore.QRectF(32, 28, 48, 38))
    painter.end()
    return image


def _draw_stars(painter: QtGui.QPainter, seed: int) -> None:
    rng = random.Random(seed)
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    for _ in range(72):
        x, y = rng.uniform(10, 240), rng.uniform(10, 240)
        radius = rng.choices((0.6, 1.0, 1.5, 2.0), (46, 20, 5, 1))[0]
        painter.setBrush(QtGui.QColor(rng.choice(("#ffffff", "#b5d8ff", "#d9bdff"))))
        painter.drawEllipse(QtCore.QPointF(x, y), radius, radius)
    painter.setPen(QtGui.QPen(QtGui.QColor(226, 234, 255, 170), 1.1))
    for x, y in ((74, 149), (177, 82), (156, 191)):
        painter.drawLine(QtCore.QPointF(x - 4, y), QtCore.QPointF(x + 4, y))
        painter.drawLine(QtCore.QPointF(x, y - 4), QtCore.QPointF(x, y + 4))


def _draw_moon_craters(painter: QtGui.QPainter, color: int, seed: int) -> None:
    rng = random.Random(seed)
    shade = QtGui.QColor(20, 28, 38, 24) if color == 1 else QtGui.QColor(78, 85, 93, 34)
    painter.setPen(QtGui.QPen(shade, 1.2))
    painter.setBrush(QtGui.QColor(shade.red(), shade.green(), shade.blue(), 12))
    for _ in range(12):
        x, y = rng.uniform(35, 215), rng.uniform(35, 215)
        radius = rng.uniform(5, 15)
        painter.drawEllipse(QtCore.QPointF(x, y), radius * 1.35, radius)
