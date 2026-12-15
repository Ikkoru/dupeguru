# This software is licensed under the "GPLv3" License as described in the "LICENSE" file,
# which should be included with this package. The terms are also available at
# http://www.gnu.org/licenses/gpl-3.0.html

"""The Compare Folders window: the files that the folders of a group's files don't have in
common, one row per relative path, one size column per folder."""

from PyQt5.QtCore import Qt, QRect, QSize
from PyQt5.QtGui import QStandardItem, QStandardItemModel
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QStyle,
    QTableView,
    QVBoxLayout,
)

from hscommon import desktop
from hscommon.trans import trget
from hscommon.util import format_size

tr = trget("ui")

# The value a column sorts by: the path column by the row's index in the comparison, whose order
# keeps a folder's files together; the size columns by bytes, an absent file first. The path
# column's value is also how a cell finds its row, whatever the sorting.
SORT_ROLE = Qt.UserRole + 1


class ContentSizedTable(QTableView):
    """A table whose size hint is its whole content, so that the dialog's layout works out the
    window's size, the wrapped summary under it included."""

    content_size = QSize(400, 100)

    def sizeHint(self) -> QSize:
        return self.content_size


class FolderCompareDialog(QDialog):
    def __init__(self, parent, app) -> None:
        flags = Qt.CustomizeWindowHint | Qt.WindowTitleHint | Qt.WindowSystemMenuHint | Qt.WindowCloseButtonHint
        super().__init__(parent, flags)
        self.app = app
        self.comparison = None
        self.setWindowTitle(tr("Folder Differences"))
        self.upButton = QPushButton(tr("Up a Level"))
        self.downButton = QPushButton(tr("Down a Level"))
        self.upButton.setToolTip(tr("Compare the folders that hold these folders"))
        self.downButton.setToolTip(tr("Compare the folders one level down, toward the files"))
        self.upButton.clicked.connect(self._go_up)
        self.downButton.clicked.connect(self._go_down)
        self.summaryLabel = QLabel()
        self.summaryLabel.setWordWrap(True)
        self.model = QStandardItemModel(self)
        self.model.setSortRole(SORT_ROLE)
        self.view = ContentSizedTable()
        self.view.setModel(self.model)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.view.setSortingEnabled(True)
        self.view.verticalHeader().hide()
        self.view.setWordWrap(False)
        self.view.doubleClicked.connect(self._reveal)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._show_context_menu)
        buttons = QHBoxLayout()
        buttons.addWidget(self.upButton)
        buttons.addWidget(self.downButton)
        buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(self.view)
        layout.addWidget(self.summaryLabel)

    def load(self, comparison) -> None:
        self.comparison = comparison
        names = comparison.column_names()
        roots = comparison.roots
        # Only when a row has something to say there: which folders lack a file, the empty
        # cells show.
        with_status = any(row.status for row in comparison.rows)
        self.model.clear()
        self.model.setHorizontalHeaderLabels([tr("Path"), *names] + ([tr("Status")] if with_status else []))
        for i, root in enumerate(roots, start=1):
            self.model.horizontalHeaderItem(i).setToolTip(str(root))
        for order, row in enumerate(comparison.rows):
            path_item = QStandardItem(row.relative_path)
            path_item.setData(order, SORT_ROLE)
            items = [path_item]
            for entry in row.entries:
                item = QStandardItem("" if entry is None else format_size(entry.size, 2))
                item.setData(-1 if entry is None else entry.size, SORT_ROLE)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if entry is not None:
                    # The exact size too: two sizes can differ by less than they're rounded to.
                    item.setToolTip(tr("{}\n{:,} bytes").format(entry.path, entry.size))
                items.append(item)
            if with_status:
                status_item = QStandardItem(row.status or "")
                status_item.setData(row.status or "", SORT_ROLE)
                items.append(status_item)
            self.model.appendRow(items)
        self.view.sortByColumn(0, Qt.AscendingOrder)
        self.summaryLabel.setText(self._summary(names))
        self.upButton.setEnabled(comparison.can_go_up())
        self.downButton.setEnabled(comparison.can_go_down())
        self._fit_to_content()

    def _summary(self, names) -> str:
        comparison = self.comparison
        listed = [0] * len(names)
        for row in comparison.rows:
            for i, entry in enumerate(row.entries):
                if entry is not None:
                    listed[i] += 1
        parts = []
        for name, count, shown in zip(names, comparison.file_counts, listed):
            if count is None:
                parts.append(tr("{}: can't be read").format(name))
            else:
                parts.append(tr("{}: {} files, {} listed").format(name, count, shown))
        text = ". ".join(parts) + "."
        if not comparison.rows:
            text = tr("These folders have the same files.") + " " + text
        if comparison.same_content_count:
            text += " " + tr(
                "{} files are the same in every folder without the results grouping them, and aren't listed."
            ).format(comparison.same_content_count)
        return text

    def _fit_to_content(self) -> None:
        view = self.view
        view.resizeColumnsToContents()
        header = view.horizontalHeader()
        width = sum(header.sectionSize(i) for i in range(header.count()))
        width += 2 * view.frameWidth() + view.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        rows = max(1, self.model.rowCount())
        height = header.height() + rows * view.verticalHeader().defaultSectionSize() + 2 * view.frameWidth()
        view.content_size = QSize(width, height)
        view.updateGeometry()
        layout = self.layout()
        layout.activate()
        margins = layout.contentsMargins()
        width = max(width + margins.left() + margins.right(), 400)
        # The summary wraps, so the height depends on the width. Measured any other way, the
        # layout grows the window after it is placed, and it is no longer centred.
        self._set_size(width, layout.totalHeightForWidth(width))

    def _set_size(self, width: int, height: int) -> None:
        """Resize within the screen, around the window's centre, or the results window's before
        it is first shown."""
        # The results window is a tab of the main window unless tabs are turned off: its window.
        anchor = self if self.isVisible() else (self.parentWidget() or self).window()
        # Before the first show the window's frame (title bar, borders) isn't known yet; the
        # results window's is the same kind. Placing the window once it shows instead is too
        # late: Windows has put it on a screen by then, and rescales it if that one's scaling
        # differs.
        frame, inner = anchor.frameGeometry(), anchor.geometry()
        centre = frame.center()
        available = (QApplication.screenAt(centre) or QApplication.primaryScreen()).availableGeometry()
        left, top = inner.left() - frame.left(), inner.top() - frame.top()
        right, bottom = frame.right() - inner.right(), frame.bottom() - inner.bottom()
        width = min(width, available.width() * 9 // 10)
        height = min(height, available.height() * 9 // 10)
        target = QRect(0, 0, width + left + right, height + top + bottom)
        target.moveCenter(centre)
        target.moveLeft(max(available.left(), min(target.left(), available.right() - target.width() + 1)))
        target.moveTop(max(available.top(), min(target.top(), available.bottom() - target.height() + 1)))
        self.setGeometry(target.adjusted(left, top, -right, -bottom))

    def _entries_at(self, index):
        row = self.comparison.rows[index.sibling(index.row(), 0).data(SORT_ROLE)]
        return row.entries

    def _file_at(self, index):
        """The file a cell stands for: a size cell's, or the only one in its row; else None."""
        entries = self._entries_at(index)
        if 1 <= index.column() <= len(entries) and entries[index.column() - 1] is not None:
            return entries[index.column() - 1]
        present = [entry for entry in entries if entry is not None]
        return present[0] if len(present) == 1 else None

    def _show_context_menu(self, pos) -> None:
        index = self.view.indexAt(pos)
        if not index.isValid():
            return
        entry = self._file_at(index)
        if entry is None:
            return
        menu = QMenu(self)
        menu.addAction(tr("Open with Default Application"), lambda: desktop.open_path(entry.path))
        menu.addAction(tr("Open Containing Folder"), lambda: desktop.reveal_path(entry.path))
        menu.exec_(self.view.viewport().mapToGlobal(pos))

    def _go_up(self) -> None:
        self.comparison.go_up()
        self.app.model.compare_folders(self.comparison)

    def _go_down(self) -> None:
        self.comparison.go_down()
        self.app.model.compare_folders(self.comparison)

    def _reveal(self, index) -> None:
        # Where the cell stands for no one file, the row's first.
        entry = self._file_at(index) or next(e for e in self._entries_at(index) if e is not None)
        desktop.reveal_path(entry.path)
