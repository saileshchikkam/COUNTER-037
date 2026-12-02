from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .document import HEIGHT, WIDTH, Paper


def label(value, role=None):
    widget = QLabel(value)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty('role', role)
    return widget


def button(value, callback, *, kind=None, tip=None):
    widget = QPushButton(value)
    if kind:
        widget.setProperty('kind', kind)
    if tip:
        widget.setAccessibleName(tip)
        widget.setToolTip(tip)
    widget.clicked.connect(callback)
    return widget


def field(name, widget):
    container = QWidget()
    layout = QVBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    title = label(name, 'field')
    title.setBuddy(widget)
    widget.setAccessibleName(name)
    layout.addWidget(title)
    layout.addWidget(widget)
    return container


def editable(maximum=100, hint=''):
    widget = QLineEdit()
    widget.setMaxLength(maximum)
    widget.setPlaceholderText(hint)
    return widget


def select(values):
    widget = QComboBox()
    widget.setMinimumWidth(80)
    widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    widget.setMinimumContentsLength(6)
    for key, value in values:
        widget.addItem(value, key)
    return widget


def set_choice(widget, key):
    widget.setCurrentIndex(max(0, widget.findData(key)))


def title_row(title, *actions):
    layout = QHBoxLayout()
    layout.addWidget(label(title, 'section'))
    layout.addStretch(1)
    for action in actions:
        layout.addWidget(action)
    return layout


def pick(parent, title, rows, *, placeholder='Search', modes=None):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(560, 440)
    layout = QVBoxLayout(dialog)
    layout.addWidget(label(title, 'section'))
    mode = select(modes) if modes else None
    if mode:
        mode.setAccessibleName('Record source')
        layout.addWidget(mode)
    search = editable(120, placeholder)
    search.setAccessibleName(placeholder)
    layout.addWidget(search)
    listing = QListWidget()
    listing.setAccessibleName(title)
    layout.addWidget(listing, 1)
    empty = label('', 'muted')
    layout.addWidget(empty)
    actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
    layout.addWidget(actions)
    open_button = actions.button(QDialogButtonBox.StandardButton.Open)

    def refresh():
        query = search.text().casefold().strip()
        listing.clear()
        for name, value in rows(mode.currentData() if mode else None):
            if query in name.casefold():
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, value)
                listing.addItem(item)
        if listing.count():
            listing.setCurrentRow(0)
        open_button.setEnabled(bool(listing.count()))
        empty.setText('No matching records.' if not listing.count() else '')

    if mode:
        mode.currentIndexChanged.connect(refresh)
    search.textChanged.connect(refresh)
    search.returnPressed.connect(lambda: listing.setFocus() if listing.count() else None)
    listing.itemDoubleClicked.connect(dialog.accept)
    actions.accepted.connect(dialog.accept)
    actions.rejected.connect(dialog.reject)
    refresh()
    search.setFocus()
    if dialog.exec() and listing.currentItem():
        return listing.currentItem().data(Qt.ItemDataRole.UserRole)
    return None


class Preview(QFrame):
    def __init__(self, expand):
        super().__init__()
        self.setObjectName('preview')
        self.zoom = None
        self.fit = 'width'
        self.canvas = Paper()
        self.scale_timer = QTimer(self, singleShot=True)
        self.scale_timer.timeout.connect(self.scale)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QFrame(objectName='previewbar')
        tools = QHBoxLayout(bar)
        tools.setContentsMargins(12, 8, 12, 8)
        tools.setSpacing(3)
        tools.addWidget(label('Invoice preview', 'docTitle'))
        tools.addStretch(1)
        self.fit_control = select([('width', 'Fit width'), ('page', 'Fit page')])
        self.fit_control.setAccessibleName('Preview fit')
        self.fit_control.setMaximumWidth(128)
        self.fit_control.currentIndexChanged.connect(self.change_fit)
        tools.addWidget(self.fit_control)
        tools.addWidget(button('−', lambda: self.zoom_by(-0.1), kind='plain', tip='Zoom out'))
        tools.addWidget(button('+', lambda: self.zoom_by(0.1), kind='plain', tip='Zoom in'))
        self.expand = button('↗', expand, kind='plain', tip='Expand invoice preview (F8)')
        tools.addWidget(self.expand)
        layout.addWidget(bar)
        self.scroll = QScrollArea()
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.scroll.setViewportMargins(16, 16, 16, 10)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.canvas)
        layout.addWidget(self.scroll, 1)
        navigation = QHBoxLayout()
        navigation.setContentsMargins(12, 2, 12, 7)
        self.back = button('‹', lambda: self.turn(-1), kind='plain', tip='Previous invoice page')
        self.forward = button('›', lambda: self.turn(1), kind='plain', tip='Next invoice page')
        self.status = label('', 'muted')
        navigation.addStretch(1)
        navigation.addWidget(self.back)
        navigation.addWidget(self.status)
        navigation.addWidget(self.forward)
        navigation.addStretch(1)
        layout.addLayout(navigation)

    def change_fit(self):
        self.zoom = None
        self.fit = self.fit_control.currentData()
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scale()

    def factor(self):
        if self.zoom is not None:
            return self.zoom
        width = max(1, self.scroll.viewport().width() - 13) / WIDTH
        height = max(1, self.scroll.viewport().height() - 2) / HEIGHT
        return max(0.20, min(width, height) if self.fit == 'page' else min(1.5, width))

    def zoom_by(self, change):
        self.zoom = min(2, max(0.20, self.factor() + change))
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scale()

    def turn(self, step):
        self.canvas.page += step
        self.scroll.verticalScrollBar().setValue(0)
        self.scale()

    def show_document(self, document, *, reset=False):
        self.canvas.document = document
        if reset:
            self.canvas.page = 0
            self.scroll.verticalScrollBar().setValue(0)
        self.scale()

    def scale(self):
        if not self.canvas.document:
            return
        count = len(self.canvas.document.pages)
        self.canvas.page = min(max(0, self.canvas.page), count - 1)
        self.canvas.set_scale(self.factor())
        self.status.setText(f'{self.canvas.page + 1} / {count}  ·  {round(self.factor() * 100)}%')
        self.back.setEnabled(self.canvas.page > 0)
        self.forward.setEnabled(self.canvas.page + 1 < count)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scale_timer.start(0)
