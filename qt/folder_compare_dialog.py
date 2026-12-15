# This software is licensed under the "GPLv3" License as described in the "LICENSE" file,
# which should be included with this package. The terms are also available at
# http://www.gnu.org/licenses/gpl-3.0.html

"""The Compare Folders window: the files that the folders of a group's files don't have in
common, one row per relative path, one size column per folder."""

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QStandardItem, QStandardItemModel
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStyle,
    QTableView,
    QVBoxLayout,
)

from hscommon import desktop
from hscommon.trans import trget
from hscommon.util import format_size

tr = trget("ui")

# The value a column sorts by: the path column by the comparison's own order, which keeps a
# folder's files together; the size columns by bytes, an absent file first.
SORT_ROLE = Qt.UserRole + 1
# The file a cell stands for, which a double-click shows in its folder.
PATH_ROLE = Qt.UserRole + 2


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
        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSortingEnabled(True)
        self.view.verticalHeader().hide()
        self.view.setWordWrap(False)
        self.view.doubleClicked.connect(self._reveal)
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
        self.model.clear()
        self.model.setHorizontalHeaderLabels([tr("Path"), *names, tr("Status")])
        for i, root in enumerate(roots, start=1):
            self.model.horizontalHeaderItem(i).setToolTip(str(root))
        for order, row in enumerate(comparison.rows):
            first = next(entry for entry in row.entries if entry is not None)
            path_item = QStandardItem(row.relative_path)
            path_item.setData(order, SORT_ROLE)
            path_item.setData(str(first.path), PATH_ROLE)
            items = [path_item]
            for entry in row.entries:
                item = QStandardItem("" if entry is None else format_size(entry.size, 2))
                item.setData(-1 if entry is None else entry.size, SORT_ROLE)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if entry is not None:
                    item.setData(str(entry.path), PATH_ROLE)
                    item.setToolTip(str(entry.path))
                items.append(item)
            status_item = QStandardItem(row.status)
            status_item.setData(row.status, SORT_ROLE)
            status_item.setData(str(first.path), PATH_ROLE)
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
        margins = self.layout().contentsMargins()
        width += margins.left() + margins.right()
        extra = self.sizeHint().height() - view.sizeHint().height()
        screen = (self.parentWidget() or self).screen() if hasattr(self, "screen") else None
        available = (screen or QApplication.primaryScreen()).availableGeometry()
        self.resize(
            min(max(width, 400), available.width() * 9 // 10),
            min(height + extra, available.height() * 9 // 10),
        )

    def _go_up(self) -> None:
        self.comparison.go_up()
        self.app.model.compare_folders(self.comparison)

    def _go_down(self) -> None:
        self.comparison.go_down()
        self.app.model.compare_folders(self.comparison)

    def _reveal(self, index) -> None:
        path = index.data(PATH_ROLE)
        if path is None:
            path = index.sibling(index.row(), 0).data(PATH_ROLE)
        if path:
            desktop.reveal_path(path)
