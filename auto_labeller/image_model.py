from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt


class ImageListModel(QAbstractListModel):
    """Keep view delegates and scroll positions alive across selection and edits."""

    ImageRole = Qt.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []

    def roleNames(self):
        return {self.ImageRole: b"imageData"}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if role == self.ImageRole and index.isValid() and 0 <= index.row() < len(self.items):
            return self.items[index.row()]
        return None

    def update(self, items):
        wanted = {item["id"] for item in items}
        for row in range(len(self.items) - 1, -1, -1):
            if self.items[row]["id"] not in wanted:
                self.beginRemoveRows(QModelIndex(), row, row)
                self.items.pop(row)
                self.endRemoveRows()
        for row, item in enumerate(items):
            if row >= len(self.items) or self.items[row]["id"] != item["id"]:
                previous = next((n for n in range(row, len(self.items)) if self.items[n]["id"] == item["id"]), None)
                if previous is None:
                    self.beginInsertRows(QModelIndex(), row, row)
                    self.items.insert(row, item)
                    self.endInsertRows()
                else:
                    self.beginMoveRows(QModelIndex(), previous, previous, QModelIndex(), row)
                    self.items.insert(row, self.items.pop(previous))
                    self.endMoveRows()
                    self.items[row] = item
                    self.dataChanged.emit(self.index(row), self.index(row), [self.ImageRole])
            elif self.items[row] != item:
                self.items[row] = item
                self.dataChanged.emit(self.index(row), self.index(row), [self.ImageRole])
