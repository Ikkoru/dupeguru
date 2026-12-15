# This software is licensed under the "GPLv3" License as described in the "LICENSE" file,
# which should be included with this package. The terms are also available at
# http://www.gnu.org/licenses/gpl-3.0.html

"""The mark column's look for files outside the filter.

With a filter on, a group shows every one of its files once one matches. The ones that don't
match get a dull red cross until clicked, then a red checkbox, so that marks reaching past the
filter can be told apart from the others.
"""

import colorsys
from functools import lru_cache
from typing import Optional, Tuple

from PyQt5.QtCore import QEvent, QPointF, QRect, QRectF, Qt
from PyQt5.QtGui import QColor, QImage, QPainter, QPainterPath, QPalette, QPen
from PyQt5.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

BLOCKED = "blocked"
ALLOWED = "allowed"

# WCAG contrast ratios against the row background. The cross stays quieter than a checkbox; on
# a selected row it is held lower, since only a near-black red reaches more on the selection.
CROSS_CONTRAST = 3.4
CROSS_SELECTED_CONTRAST = 3.0
CROSS_SATURATION = 0.45
BOX_CONTRAST = 4.5
BOX_SATURATION = 0.85

RGB = Tuple[int, int, int]


def _luminance(rgb: RGB) -> float:
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(rgb[0]) + 0.7152 * channel(rgb[1]) + 0.0722 * channel(rgb[2])


def contrast(a: RGB, b: RGB) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@lru_cache(maxsize=32)
def red_on(background: RGB, target: float, saturation: float) -> QColor:
    """The red, of ``saturation`` in HLS, closest to the contrast ``target`` against
    ``background``: lighter than a dark background, darker than a mid or light one."""
    lighter = _luminance(background) < 0.1
    low, high = 0.0, 1.0
    for _ in range(30):
        middle = (low + high) / 2
        rgb = tuple(round(v * 255) for v in colorsys.hls_to_rgb(0.0, middle, saturation))
        if (contrast(rgb, background) < target) == lighter:
            low = middle
        else:
            high = middle
    return QColor(*(round(v * 255) for v in colorsys.hls_to_rgb(0.0, (low + high) / 2, saturation)))


def _rgb(colour: QColor) -> RGB:
    return colour.red(), colour.green(), colour.blue()


@lru_cache(maxsize=8)
def _drawn_box(style_class: str, width: int, height: int, style) -> QRect:
    """The part of a ``width`` x ``height`` indicator rectangle that the style's own checkbox
    covers. Fusion fills the rectangle; the Windows style draws its box at a size of its own,
    smaller on a high-DPI screen."""
    image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, width, height)
    option.state = QStyle.State_Enabled | QStyle.State_Off
    painter = QPainter(image)
    style.drawPrimitive(QStyle.PE_IndicatorItemViewItemCheck, option, painter, None)
    painter.end()
    left, top, right, bottom = width, height, -1, -1
    for y in range(height):
        for x in range(width):
            if image.pixelColor(x, y).alpha():
                left, top = min(left, x), min(top, y)
                right, bottom = max(right, x), max(bottom, y)
    if right < 0:
        return QRect(0, 0, width, height)
    return QRect(left, top, right - left + 1, bottom - top + 1)


def box_rect(style, option: QStyleOptionViewItem, widget) -> QRectF:
    """Where the style draws the checkbox of the cell ``option`` describes."""
    check = QStyleOptionViewItem(option)
    check.features |= QStyleOptionViewItem.HasCheckIndicator
    indicator = style.subElementRect(QStyle.SE_ItemViewItemCheckIndicator, check, widget)
    drawn = _drawn_box(style.metaObject().className(), indicator.width(), indicator.height(), style)
    return QRectF(drawn.translated(indicator.topLeft()))


def _selection_drawn_from_palette(style) -> bool:
    # The Windows style paints a pale selection of its own rather than the palette's Highlight,
    # so a cross that reads on the row reads on it too.
    return style.metaObject().className() != "QWindowsVistaStyle"


def draw_cross(painter: QPainter, box: QRectF, colour: QColor) -> None:
    scale = box.width() / 13
    pen = QPen(colour, 1.5 * scale)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    inset = 2.5 * scale
    r = box.adjusted(inset, inset, -inset, -inset)
    painter.drawLine(r.topLeft(), r.bottomRight())
    painter.drawLine(r.topRight(), r.bottomLeft())


def draw_box(painter: QPainter, box: QRectF, colour: QColor, fill: QColor, checked: bool) -> None:
    # Filled with the row's background even on a selected row, so one red reads in both.
    scale = box.width() / 13
    border = max(1.0, float(round(scale)))
    painter.setPen(QPen(colour, border))
    painter.setBrush(fill)
    half = border / 2
    painter.drawRect(box.adjusted(half, half, -half, -half))
    if checked:
        pen = QPen(colour, 2 * scale)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        path = QPainterPath(QPointF(box.left() + box.width() * 0.24, box.top() + box.height() * 0.52))
        path.lineTo(QPointF(box.left() + box.width() * 0.43, box.top() + box.height() * 0.71))
        path.lineTo(QPointF(box.left() + box.width() * 0.77, box.top() + box.height() * 0.3))
        painter.drawPath(path)


class MarkColumnDelegate(QStyledItemDelegate):
    """Paints the cells as usual, except, in the column ``column_name``, those of files outside
    the filter, whose state ``role`` gives: a cross, which a click turns into a red checkbox."""

    def __init__(self, model, column_name: str, role: int) -> None:
        super().__init__(model.view)
        self._model = model
        self._column_name = column_name
        self._state_role = role

    def _state(self, index) -> Optional[str]:
        if self._model.model._columns.column_by_index(index.column()).name != self._column_name:
            return None
        return index.data(self._state_role)

    def paint(self, painter, option, index) -> None:
        state = self._state(index)
        if state is None:
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        widget = option.widget
        style = widget.style() if widget is not None else None
        # The background, selection and focus of the cell, without the style's checkbox.
        opt.features &= ~QStyleOptionViewItem.HasCheckIndicator
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, widget)
        box = box_rect(style, option, widget)
        base = option.palette.color(QPalette.Base)
        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHint(QPainter.Antialiasing)
        if state == BLOCKED:
            background, target = base, CROSS_CONTRAST
            if option.state & QStyle.State_Selected and _selection_drawn_from_palette(style):
                background, target = option.palette.color(QPalette.Highlight), CROSS_SELECTED_CONTRAST
            draw_cross(painter, box, red_on(_rgb(background), target, CROSS_SATURATION))
        else:
            colour = red_on(_rgb(base), BOX_CONTRAST, BOX_SATURATION)
            draw_box(painter, box, colour, base, index.data(Qt.CheckStateRole) == Qt.Checked)
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:
        if self._state(index) == BLOCKED and event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            if event.button() != Qt.LeftButton:
                return False
            box = box_rect(option.widget.style(), option, option.widget)
            if not box.contains(QPointF(event.pos())):
                return False
            if event.type() == QEvent.MouseButtonRelease:
                self._model.allow_marking(index)
            # The press too, so that it doesn't start a selection drag from the cross.
            return True
        return super().editorEvent(event, model, option, index)
