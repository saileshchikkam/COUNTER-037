from copy import deepcopy
from pathlib import Path
import sqlite3
import sys

from PySide6.QtCore import QDate, QProcess, QSignalBlocker, QThread, Qt, QTimer
from PySide6.QtGui import QAction, QFontMetrics, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressBar, QScrollArea, QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from .document import Document, export_archived_pdf, export_pdf, write_pdf
from .domain import (ITEM_FIELDS, PARTY_FIELDS, PROFILE_FIELDS, RATES, STATES, UTGST, BillingError, calculate,
                     final_values, item_data, money, new_draft)
from .printing import CANCELLED, NO_PRINTER, PRINTED, PRINT_ERROR
from .storage import Store
from .theme import apply_theme
from .widgets import Preview, button, editable, field, label, pick, select, set_choice, title_row


ERRORS = (BillingError, OSError, sqlite3.Error, RuntimeError, ValueError)
STATE_OPTIONS = tuple((code, name) for code, name in STATES.items())


def rule():
    return QFrame(objectName='rule')


def multiline(limit, height=68):
    widget = QPlainTextEdit()
    widget.setTabChangesFocus(True)
    widget.setFixedHeight(height)

    def limit_text():
        value = widget.toPlainText()
        if len(value) > limit:
            position = widget.textCursor().position()
            with QSignalBlocker(widget):
                widget.setPlainText(value[:limit])
                cursor = widget.textCursor()
                cursor.setPosition(min(position, limit))
                widget.setTextCursor(cursor)

    widget.textChanged.connect(limit_text)
    return widget


class BackupTask(QThread):
    def __init__(self, root, operation, parent):
        super().__init__(parent)
        self.root = root
        self.operation = operation
        self.result = self.error = None

    def run(self):
        try:
            store = Store(self.root)
            try:
                self.result = self.operation(store)
            finally:
                store.close()
        except ERRORS as error:
            self.error = error


class BackupProgress(QDialog):
    def reject(self):
        pass


class Studio(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.profile = store.profile()
        self.draft = store.initial_draft()
        self.issued = None
        self.document = None
        self.loading = True
        self.dirty = False
        self.full_preview = False
        self.preview_preference = True
        self.narrow = None
        self.compact_billing = None
        self.print_job = None
        self.product_key = None
        self.customer_key = None
        self.dark = bool(store.setting('dark', False))
        self.setWindowTitle('COUNTER-037 · Billing Studio')
        self.setMinimumSize(780, 450)
        self.resize(1440, 900)
        self.autosave = QTimer(self, singleShot=True, interval=350)
        self.autosave.timeout.connect(self.save_draft)
        self.preview_timer = QTimer(self, singleShot=True, interval=30)
        self.preview_timer.timeout.connect(self.refresh_document)
        self.build()
        apply_theme(QApplication.instance(), self.dark, store.setting('brand_color'))
        active_invoice = store.setting('active_invoice')
        recovered = store.invoice(active_invoice) if active_invoice and not store.get_draft(self.draft['id']) else None
        if recovered:
            self.load_invoice(recovered)
        else:
            self.load_draft(self.draft, saved=bool(store.get_draft(self.draft['id'])))
        self.shortcuts()
        self.adapt_layout()

    def build(self):
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(root)
        bar = QFrame(objectName='topbar')
        top = QHBoxLayout(bar)
        top.setContentsMargins(23, 9, 22, 9)
        top.setSpacing(10)
        mark = label('▤')
        mark.setObjectName('brandMark')
        mark.setFixedSize(36, 36)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(mark)
        top.addWidget(label('COUNTER-037', 'brand'))
        top.addStretch(1)
        self.new_button = button('New invoice', self.start_new, tip='New invoice (Ctrl+N)')
        top.addWidget(self.new_button)
        top.addWidget(button('Open records', self.open_records))
        self.theme_button = button('Light mode' if self.dark else 'Dark mode', self.toggle_theme, kind='plain')
        top.addWidget(self.theme_button)
        self.menu_button = button('Tools ▾', lambda: None, kind='plain')
        menu = QMenu(self.menu_button)
        for title, action in [('Business setup', self.setup), ('Create backup', self.backup),
                              ('Validate backup', self.verify_backup), ('Restore backup', self.restore),
                              ('Keyboard shortcuts', self.shortcut_help)]:
            menu.addAction(QAction(title, menu, triggered=action))
        self.menu_button.setMenu(menu)
        top.addWidget(self.menu_button)
        layout.addWidget(bar)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(5)
        self.splitter.setChildrenCollapsible(False)
        self.editor_scroll = QScrollArea()
        self.editor_scroll.setWidgetResizable(True)
        self.editor_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.editor = QWidget(objectName='editor')
        self.editor.setMinimumWidth(610)
        self.editor_scroll.setWidget(self.editor)
        self.splitter.addWidget(self.editor_scroll)
        self.preview = Preview(self.toggle_expanded)
        self.preview.setMinimumWidth(350)
        self.splitter.addWidget(self.preview)
        self.splitter.setStretchFactor(0, 58)
        self.splitter.setStretchFactor(1, 42)
        self.splitter.setSizes([835, 605])
        layout.addWidget(self.splitter, 1)
        self.build_editor()
        self.build_billing(layout)

    def build_editor(self):
        layout = QVBoxLayout(self.editor)
        layout.setContentsMargins(24, 18, 24, 22)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        heading.addWidget(label('Billing Studio', 'title'))
        heading.addStretch(1)
        self.preview_button = button('Hide preview', self.toggle_preview, kind='plain')
        heading.addWidget(self.preview_button)
        layout.addLayout(heading)
        self.notice = label('', 'muted')
        self.notice.setWordWrap(True)
        self.notice.hide()
        layout.addWidget(self.notice)
        self.edit_controls = QWidget()
        content = QVBoxLayout(self.edit_controls)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(11)
        content.addLayout(title_row('Invoice details'))
        grid = QGridLayout()
        grid.setVerticalSpacing(8)
        grid.setHorizontalSpacing(10)
        self.invoice_number = editable()
        self.invoice_number.setReadOnly(True)
        self.invoice_date = QDateEdit(calendarPopup=True, displayFormat='dd MMM yyyy')
        self.invoice_date.setDateRange(QDate(2000, 1, 1), QDate(2099, 12, 31))
        self.supply = select(STATE_OPTIONS)
        self.reverse = select(((False, 'No'), (True, 'Yes')))
        for index, (name, widget) in enumerate([('Invoice number', self.invoice_number), ('Invoice date', self.invoice_date),
                                                 ('Place of supply', self.supply), ('Reverse charge', self.reverse)]):
            grid.addWidget(field(name, widget), 0, index)
            grid.setColumnStretch(index, 2 if index in (0, 2) else 1)
        content.addLayout(grid)
        content.addWidget(rule())
        self.customer_find = button('Find customer', self.find_customer, kind='plain', tip='Find customer (F2)')
        self.customer_save = button('Save customer', self.save_customer, kind='plain')
        content.addLayout(title_row('Party details', self.customer_find, self.customer_save))
        self.party = {key: editable(limit) for key, limit, _ in PARTY_FIELDS}
        for key, hint in {'name': 'Name on the invoice', 'mobile': 'Optional', 'gstin': 'If registered',
                          'address': 'Street, city, state and PIN'}.items():
            self.party[key].setPlaceholderText(hint)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.addWidget(field('Party name', self.party['name']), 0, 0)
        grid.addWidget(field('Mobile number', self.party['mobile']), 0, 1)
        grid.addWidget(field('GSTIN / UIN', self.party['gstin']), 0, 2)
        self.party['gstin'].setToolTip('Format checked locally. Government registration is not checked offline.')
        grid.addWidget(field('Address', self.party['address']), 1, 0, 1, 3)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        content.addLayout(grid)
        content.addWidget(rule())
        self.product_find = button('Find product', self.find_product, kind='plain', tip='Find product (F3)')
        content.addLayout(title_row('Product entry', self.product_find))
        self.build_entry(content)
        layout.addWidget(self.edit_controls)
        self.build_table(layout)
        layout.addStretch(1)
        for control in self.party.values():
            control.textChanged.connect(self.changed)
        self.invoice_date.dateChanged.connect(self.changed)
        self.supply.currentIndexChanged.connect(self.changed)
        self.reverse.currentIndexChanged.connect(self.changed)

    def build_entry(self, content):
        entry = QFrame(objectName='productEntry')
        panel = QVBoxLayout(entry)
        panel.setContentsMargins(13, 12, 13, 11)
        panel.setSpacing(9)
        self.product = {key: editable(limit) for key, limit, _ in ITEM_FIELDS}
        self.product['description'].setPlaceholderText('Enter a product name')
        self.product['hsn'].setPlaceholderText('Code')
        self.product['quantity'].setPlaceholderText('0')
        self.product['unit'].setPlaceholderText('e.g. PCS')
        self.product['list_price'].setPlaceholderText('Optional')
        self.product['price'].setPlaceholderText('GST included')
        self.rate = select([(None, 'Select')] + [(rate, f'{rate}%') for rate in RATES])
        grid = QGridLayout()
        grid.setHorizontalSpacing(9)
        grid.setVerticalSpacing(8)
        grid.addWidget(field('Description of goods', self.product['description']), 0, 0, 1, 2)
        grid.addWidget(field('HSN / SAC', self.product['hsn']), 0, 2)
        grid.addWidget(field('GST rate', self.rate), 0, 3)
        for i, (name, key) in enumerate((('Quantity', 'quantity'), ('Unit', 'unit'), ('List price (₹)', 'list_price'),
                                        ('Selling price (₹)', 'price'))):
            grid.addWidget(field(name, self.product[key]), 1, i)
            grid.setColumnStretch(i, 1)
        panel.addLayout(grid)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.copy_price = button('Use list price', self.use_list_price, kind='plain')
        actions.addWidget(self.copy_price)
        actions.addWidget(button('Save product', self.save_product, kind='plain'))
        self.clear_product = button('Clear', self.reset_entry, kind='plain')
        actions.addWidget(self.clear_product)
        actions.addStretch(1)
        self.line_amount = label('', 'money')
        actions.addWidget(self.line_amount)
        self.add_product_button = button('Add product', self.add_product, kind='primary', tip='Add or focus product (F4)')
        actions.addWidget(self.add_product_button)
        panel.addLayout(actions)
        content.addWidget(entry)
        for control in self.product.values():
            control.textChanged.connect(self.entry_changed)
        self.product['price'].returnPressed.connect(self.add_product)
        self.rate.currentIndexChanged.connect(self.entry_changed)

    def build_table(self, layout):
        self.list_title = label('Added products', 'section')
        controls = QHBoxLayout()
        controls.addWidget(self.list_title)
        controls.addStretch(1)
        self.product_actions = []
        for title, action, tip in [('Edit', self.edit_product, 'Edit selected product'),
                                   ('Duplicate', self.duplicate_product, 'Duplicate selected product'),
                                   ('Qty +1', self.increase_qty, 'Increase selected quantity by one'),
                                   ('↑', lambda: self.move_product(-1), 'Move selected product up'),
                                   ('↓', lambda: self.move_product(1), 'Move selected product down'),
                                   ('Remove', self.remove_product, 'Remove selected product')]:
            control = button(title, action, kind='plain', tip=tip)
            self.product_actions.append(control)
            controls.addWidget(control)
        layout.addLayout(controls)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(('Description', 'HSN', 'GST', 'Qty', 'Price (₹)', 'Amount (₹)'))
        self.table.setAccessibleName('Added products')
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(35)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((72, 50, 55, 99, 111), 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(column, width)
        self.table.itemSelectionChanged.connect(self.selection_changed)
        self.table.cellDoubleClicked.connect(self.edit_product)
        layout.addWidget(self.table)
        self.empty = label('Added products will appear here.', 'muted')
        layout.addWidget(self.empty)

        self.tax = QTableWidget(3, 6)
        self.tax.setHorizontalHeaderLabels(('Rate', 'Taxable (₹)', 'CGST (₹)', 'SGST (₹)', 'IGST (₹)', 'Total GST (₹)'))
        self.tax.setAccessibleName('Tax distribution by rate')
        self.tax.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tax.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.tax.verticalHeader().hide()
        self.tax.verticalHeader().setDefaultSectionSize(29)
        self.tax.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tax.setFixedHeight(130)
        self.tax.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addLayout(title_row('Tax summary'))
        layout.addWidget(self.tax)

    def build_billing(self, layout):
        line = QFrame(objectName='billing')
        self.billing_layout = QGridLayout(line)
        self.billing_layout.setContentsMargins(23, 8, 22, 8)
        self.billing_layout.setSpacing(9)
        self.billing_metrics = QWidget()
        self.billing_actions = QWidget()
        metrics = QHBoxLayout(self.billing_metrics)
        actions = QHBoxLayout(self.billing_actions)
        for row in (metrics, actions):
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(13)
        self.totals = {}
        for key, title in [('gross', 'Grand total'), ('taxable', 'Taxable value'), ('tax', 'GST included'), ('mode', 'Tax distribution')]:
            column = QVBoxLayout()
            column.setSpacing(1)
            column.addWidget(label(title, 'muted'))
            value = label('', 'money')
            if key == 'gross':
                value.setObjectName('total')
                value.setMinimumWidth(158)
            self.totals[key] = value
            column.addWidget(value)
            metrics.addLayout(column)
        metrics.addStretch(1)
        actions.addStretch(1)
        self.save_status = label('', 'muted')
        actions.addWidget(self.save_status)
        self.save_button = button('Save draft', self.save_draft, tip='Save draft (Ctrl+S)')
        actions.addWidget(self.save_button)
        self.export_button = button('Export PDF', self.export_current)
        actions.addWidget(self.export_button)
        self.issue_button = button('Finalize and print', self.issue_or_print, kind='primary', tip='Finalize and print (Ctrl+P)')
        actions.addWidget(self.issue_button)
        self.billing_layout.addWidget(self.billing_metrics, 0, 0)
        self.billing_layout.addWidget(self.billing_actions, 0, 1)
        self.billing_layout.setColumnStretch(0, 1)
        layout.addWidget(line)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'billing_layout'):
            self.adapt_layout()

    def adapt_layout(self):
        narrow = self.width() < 1015
        if self.narrow != narrow:
            self.narrow = narrow
            self.sync_preview()
        compact = self.width() < max(1080, self.billing_metrics.minimumSizeHint().width() +
                                     self.billing_actions.minimumSizeHint().width() + 55)
        if compact != self.compact_billing:
            self.compact_billing = compact
            self.billing_layout.removeWidget(self.billing_metrics)
            self.billing_layout.removeWidget(self.billing_actions)
            self.billing_layout.addWidget(self.billing_metrics, 0, 0, 1, 2 if compact else 1)
            self.billing_layout.addWidget(self.billing_actions, int(compact), 0 if compact else 1, 1, 2 if compact else 1)

    def read_party(self):
        return {key: widget.text() for key, widget in self.party.items()}

    def read_entry(self):
        return {**{key: widget.text() for key, widget in self.product.items()}, 'rate': self.rate.currentData()}

    def changed(self):
        if self.loading or self.issued:
            return
        self.draft.update(date=self.invoice_date.date().toString(Qt.DateFormat.ISODate), supply=self.supply.currentData(),
                          reverse=self.reverse.currentData(), party=self.read_party(), entry=self.read_entry(),
                          revision=self.draft['revision'] + 1)
        self.dirty = True
        self.save_status.setText('Unsaved changes')
        if not self.autosave.isActive():
            self.autosave.start()
        self.preview_timer.start()

    def entry_changed(self):
        if self.loading or self.issued:
            return
        self.refresh_entry_amount()
        self.changed()

    def refresh_entry_amount(self):
        try:
            value = calculate([self.read_entry()])['totals']['gross']
        except BillingError:
            self.line_amount.setText('')
        else:
            self.line_amount.setText('₹' + money(value))
        self.copy_price.setEnabled(bool(self.product['list_price'].text()))

    def message(self, text=None, *, error=False):
        self.notice.setText(text or '')
        self.notice.setProperty('role', 'error' if error else 'muted')
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)
        self.notice.setVisible(bool(text))
        if error:
            self.editor_scroll.verticalScrollBar().setValue(0)
            if self.full_preview:
                self.toggle_expanded()

    def save_draft(self):
        self.autosave.stop()
        if self.issued:
            return True
        self.save_status.setText('Saving…')
        try:
            self.store.save_draft(self.draft)
        except ERRORS:
            self.save_status.setText('Save failed')
            self.message('The draft could not be saved. Check disk space and try Save draft again.', error=True)
            return False
        self.dirty = False
        self.save_status.setText('Draft saved')
        return True

    def set_entry(self, current):
        was_loading = self.loading
        self.loading = True
        for key, widget in self.product.items():
            widget.setText(current.get(key, ''))
        set_choice(self.rate, current.get('rate'))
        self.add_product_button.setText('Update product' if self.draft['edit_index'] >= 0 else 'Add product')
        self.loading = was_loading
        self.refresh_entry_amount()

    def load_draft(self, draft, *, saved=False):
        self.autosave.stop()
        self.loading = True
        self.issued = None
        self.draft = deepcopy(draft)
        self.customer_key = None
        self.product_key = None
        self.invoice_number.setText('Assigned when issued')
        self.invoice_date.setDate(QDate.fromString(draft['date'], Qt.DateFormat.ISODate))
        set_choice(self.supply, draft['supply'])
        set_choice(self.reverse, draft['reverse'])
        for key, widget in self.party.items():
            widget.setText(draft['party'][key])
        self.set_entry(draft.get('entry') or {})
        self.loading = False
        self.dirty = False
        self.edit_controls.show()
        self.save_button.setEnabled(True)
        self.issue_button.setText('Finalize and print')
        self.save_status.setText('Draft saved' if saved else 'New draft')
        self.message(None if self.profile['gstin'] else 'Set up the supplier in Tools before issuing your first invoice.')
        self.refresh_document(reset=True)

    def load_invoice(self, invoice):
        self.autosave.stop()
        self.issued = invoice
        self.dirty = False
        self.edit_controls.hide()
        self.save_button.setEnabled(False)
        self.issue_button.setText('Print invoice')
        self.save_status.setText('Issued · PDF archived' if invoice['document']['status'] == 'ready' else 'Issued · PDF pending')
        self.message(f"Invoice {invoice['number']}  ·  {invoice['date']}" +
                     (f"  ·  {invoice['party']['name']}" if invoice['party']['name'] else ''))
        self.refresh_document(reset=True)

    def refresh_document(self, *, reset=False):
        source = self.issued or self.draft
        self.document = Document.from_data(source, self.profile)
        self.preview.show_document(self.document, reset=reset)
        result = self.document.result
        self.refresh_table(source['items'], result)
        self.refresh_tax(result)
        for key, control in self.totals.items():
            if key == 'mode':
                local = source['supply'] == self.document.profile['state']
                value = 'Reverse charge' if source['reverse'] else (
                    'UTGST unsupported' if local and source['supply'] in UTGST else ('CGST + SGST' if local else 'IGST'))
                control.setText(value)
            else:
                value = '₹' + money(result['totals'][key])
                control.setText(value)
                normal = 36 if key == 'gross' else 18
                limit = 190 if key == 'gross' else 155
                font = control.font()
                font.setPixelSize(normal)
                while normal > 11 and QFontMetrics(font).horizontalAdvance(value) > limit:
                    normal -= 1
                    font.setPixelSize(normal)
                control.setStyleSheet(f'font-size: {normal}px;')
        self.issue_button.setEnabled(bool(source['items']))
        self.adapt_layout()

    def refresh_table(self, items, result):
        selection = self.table.currentRow()
        self.table.setRowCount(len(items))
        for i, item in enumerate(items):
            columns = (item['description'], item['hsn'], f"{item['rate']}%", item['quantity'], item['price'], money(result['lines'][i]))
            for column, value in enumerate(columns):
                old = self.table.item(i, column)
                if old is not None and old.text() == value:
                    continue
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                if column:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, column, cell)
        self.table.setVisible(bool(items))
        self.table.setFixedHeight(max(36, self.table.horizontalHeader().sizeHint().height()) + 35 * min(5, max(1, len(items))) + 4)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if len(items) > 5 else
                                              Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_title.setText(f'Added products ({len(items)})' if items else 'Added products')
        self.empty.setVisible(not items)
        if 0 <= selection < len(items):
            self.table.selectRow(selection)
        self.selection_changed()

    def refresh_tax(self, result):
        grouped = {line['rate']: line for line in result['groups']}
        rows = [(f'{rate}%', grouped[rate]) if rate in grouped else ('', {}) for rate in RATES]
        rows.append(('Total', result['totals'] if grouped else {}))
        for i, (label_text, group) in enumerate(rows):
            values = (label_text,) + tuple(money(group.get(key)) for key in ('taxable', 'cgst', 'sgst', 'igst', 'tax'))
            for j, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment((Qt.AlignmentFlag.AlignRight if j else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
                self.tax.setItem(i, j, item)

    def selection_changed(self):
        usable = self.table.currentRow() >= 0 and self.table.rowCount() and not self.issued
        for action in self.product_actions:
            action.setVisible(not bool(self.issued))
            action.setEnabled(bool(usable))

    def reset_entry(self):
        if self.issued:
            return
        self.product_key = None
        self.draft['edit_index'] = -1
        self.set_entry({})
        self.changed()
        self.product['description'].setFocus()

    def use_list_price(self):
        value = self.product['list_price'].text()
        if value:
            self.product['price'].setText(value)
            self.product['price'].setFocus()

    def add_product(self):
        if self.issued:
            return
        try:
            row = item_data(self.read_entry())
            index = self.draft['edit_index']
            if index < 0:
                if len(self.draft['items']) >= 250:
                    raise BillingError('An invoice can contain up to 250 products.')
                self.draft['items'].append(row)
            else:
                self.draft['items'][index] = row
        except BillingError as error:
            self.message(str(error), error=True)
            return
        self.message()
        self.reset_entry()
        self.save_draft()
        self.refresh_document()

    def edit_product(self):
        index = self.table.currentRow()
        if index >= 0 and not self.issued:
            self.draft['edit_index'] = index
            self.product_key = None
            self.set_entry(self.draft['items'][index])
            self.changed()
            self.product['description'].setFocus()

    def alter_product(self, action):
        index = self.table.currentRow()
        if index < 0 or self.issued:
            return
        if self.draft['edit_index'] != -1:
            self.message('Update or clear the product you are editing first.', error=True)
            return
        try:
            selection = action(self.draft['items'], index)
        except BillingError as error:
            self.message(str(error), error=True)
            return
        self.changed()
        self.save_draft()
        self.refresh_document()
        if self.table.rowCount():
            self.table.selectRow(min(selection, self.table.rowCount() - 1))

    def duplicate_product(self):
        def duplicate(items, i):
            if len(items) >= 250:
                raise BillingError('An invoice can contain up to 250 products.')
            items.insert(i + 1, dict(items[i]))
            return i + 1
        self.alter_product(duplicate)

    def increase_qty(self):
        from decimal import Decimal

        def increase(items, i):
            candidate = {**items[i], 'quantity': str(Decimal(items[i]['quantity']) + 1)}
            items[i] = item_data(candidate)
            return i
        self.alter_product(increase)

    def move_product(self, step):
        def move(items, i):
            dest = i + step
            if 0 <= dest < len(items):
                items[dest], items[i] = items[i], items[dest]
                return dest
            return i
        self.alter_product(move)

    def remove_product(self):
        def remove(items, i):
            items.pop(i)
            return i
        self.alter_product(remove)

    def find_customer(self):
        if self.issued:
            return
        choice = pick(self, 'Find customer', lambda _: [(f"{p['name']}  {p['mobile']}  {p['gstin']}", (key, p))
                      for key, p in self.store.customers()], placeholder='Search name, mobile or GSTIN')
        if choice:
            self.customer_key, record = choice
            for key, widget in self.party.items():
                widget.setText(record[key])

    def save_customer(self):
        try:
            self.customer_key = self.store.save_customer(self.read_party(), self.customer_key)
            self.message('Customer saved for future invoices.')
        except ERRORS as error:
            self.message(str(error), error=True)

    def find_product(self):
        if self.issued:
            return
        if self.draft['edit_index'] >= 0:
            self.message('Update or clear the product you are editing first.', error=True)
            return
        choice = pick(self, 'Find product', lambda recent: [(f"{p['description']}  ·  {p['hsn']}  ·  GST {p['rate']}%", (key, p))
                      for key, p in self.store.products(recent=recent)], placeholder='Search name or HSN',
                      modes=[(False, 'Saved products'), (True, 'Recently billed')])
        if choice:
            self.product_key, record = choice
            self.set_entry(record)
            self.changed()
            self.product['quantity'].setFocus()
            self.product['quantity'].selectAll()
            self.message('Check the suggested HSN, GST rate and selling price before adding.')

    def save_product(self):
        try:
            self.product_key = self.store.save_product(self.read_entry(), self.product_key)
            self.message('Product saved for future invoices.')
        except ERRORS as error:
            self.message(str(error), error=True)

    def confirm(self, title, callout, actions, detail=''):
        box = QMessageBox(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(title)
        box.setText(callout)
        if detail:
            box.setInformativeText(detail)
        buttons = {value: box.addButton(value, role) for value, role in actions}
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return next((value for value, widget in buttons.items() if box.clickedButton() == widget), None)

    def start_new(self):
        if not self.issued and (self.dirty or self.store.get_draft(self.draft['id'])):
            do = self.confirm('New invoice', 'What should happen to this draft?',
                              [('Keep draft', QMessageBox.ButtonRole.AcceptRole),
                               ('Discard draft', QMessageBox.ButtonRole.DestructiveRole)])
            if not do:
                return
            try:
                if do == 'Discard draft':
                    self.store.discard(self.draft['id'])
                elif not self.save_draft():
                    return
            except ERRORS as error:
                self.message(str(error), error=True)
                return
        self.load_draft(new_draft(self.profile['state']))
        self.save_draft()
        self.editor_scroll.verticalScrollBar().setValue(0)
        self.party['name'].setFocus()

    def open_records(self):
        if self.dirty and not self.save_draft():
            return

        def list_records(kind):
            if kind == 'draft':
                return [(f"{d['date']}  ·  {d['party']['name'] or 'Unnamed party'}  ·  {len(d['items'])} products", ('draft', d['id']))
                        for d in self.store.recent_drafts()]
            return [(f"{number}  ·  {dated}  ·  {party or 'Unnamed party'}", ('invoice', key))
                    for key, number, dated, party in self.store.recent_invoices()]

        result = pick(self, 'Open records', list_records, modes=[('draft', 'Drafts'), ('invoice', 'Issued invoices')])
        if not result:
            return
        kind, key = result
        try:
            if kind == 'draft':
                draft = self.store.get_draft(key)
                self.store.set_setting('active_draft', key)
                self.load_draft(draft, saved=True)
            else:
                invoice = self.store.invoice(key)
                with self.store.transaction():
                    self.store.set_setting('active_draft', None)
                    self.store.set_setting('active_invoice', key)
                self.load_invoice(invoice)
            self.editor_scroll.verticalScrollBar().setValue(0)
        except ERRORS as error:
            self.message(str(error), error=True)

    def setup(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Business setup')
        dialog.resize(665, 640)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label('Business setup', 'section'))
        form = QGridLayout()
        widgets = {}
        labels = {'phone': 'Cell number', 'gstin': 'Supplier GSTIN', 'state': 'Supplier state', 'bank': 'Bank details',
                  'terms': 'Terms and conditions', 'series': 'Invoice series', 'name': 'Business name', 'address': 'Business address'}
        positions = {'name': (0, 0, 2), 'address': (1, 0, 2), 'phone': (2, 0, 1), 'gstin': (2, 1, 1),
                     'state': (3, 0, 1), 'series': (3, 1, 1), 'bank': (4, 0, 2), 'terms': (5, 0, 2)}
        for key, limit, _ in PROFILE_FIELDS:
            if key == 'state':
                widget = select(STATE_OPTIONS)
                set_choice(widget, self.profile[key])
            elif key in ('address', 'bank', 'terms'):
                widget = multiline(limit, 75 if key == 'terms' else 56)
                widget.setPlainText(self.profile[key])
            else:
                widget = editable(limit)
                widget.setText(self.profile[key])
            widgets[key] = widget
        for key, (row, column, span) in positions.items():
            form.addWidget(field(labels[key], widgets[key]), row, column, 1, span)
        layout.addLayout(form)
        problem = label('', 'error')
        problem.setWordWrap(True)
        layout.addWidget(problem)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(actions)

        def save():
            data = {key: widget.toPlainText() if isinstance(widget, QPlainTextEdit) else
                    widget.currentData() if key == 'state' else widget.text() for key, widget in widgets.items()}
            try:
                self.profile = self.store.save_profile(data)
            except ERRORS as error:
                problem.setText(str(error))
                return
            dialog.accept()

        actions.accepted.connect(save)
        actions.rejected.connect(dialog.reject)
        if dialog.exec():
            self.message('Business setup saved locally.')
            self.refresh_document()

    def archive_invoice(self):
        document = Document.from_data(self.issued)
        path = self.store.archive(self.issued, lambda file: write_pdf(file, document))
        self.issued = self.store.invoice(self.issued['id'])
        self.save_status.setText('Issued · PDF archived')
        return document, path

    def issue_or_print(self):
        if self.issued:
            self.print_issued()
            return
        try:
            _, _, result = final_values(self.draft, self.profile)
        except ERRORS as error:
            self.message(str(error), error=True)
            return
        gross = money(result['totals']['gross'])
        tax = money(result['totals']['tax'])
        action = self.confirm('Review invoice', f'Issue this invoice for ₹{gross}?',
                              [('Issue and print', QMessageBox.ButtonRole.AcceptRole), ('Issue only', QMessageBox.ButtonRole.ActionRole)],
                              f"{len(self.draft['items'])} products · ₹{tax} GST included\n"
                              f"{self.draft['party']['name'] or 'No party name entered'} · {STATES[self.draft['supply']]}\n\n"
                              'Issuing assigns the official number and locks the invoice details.')
        if not action:
            return
        try:
            invoice = self.store.finalize(self.draft)
        except ERRORS as error:
            self.message(str(error), error=True)
            return
        self.load_invoice(invoice)
        if action == 'Issue and print':
            self.print_issued()
            return
        try:
            self.archive_invoice()
        except ERRORS:
            self.pdf_problem()

    def pdf_problem(self):
        self.save_status.setText('Issued · PDF failed')
        self.message(f"Invoice {self.issued['number']} is saved. Select Export PDF to retry archiving its PDF.", error=True)

    def export_current(self):
        self.refresh_document()
        name = self.issued['number'].replace('/', '_') if self.issued else 'COUNTER-037-DRAFT'
        destination, _ = QFileDialog.getSaveFileName(self, 'Export PDF', name + '.pdf', 'PDF files (*.pdf)')
        if not destination:
            return
        if not Path(destination).suffix:
            destination += '.pdf'
        if self.issued:
            try:
                _, archived = self.archive_invoice()
            except ERRORS:
                self.pdf_problem()
                return
        try:
            if self.issued:
                export_archived_pdf(destination, archived)
            else:
                export_pdf(destination, self.document)
        except ERRORS:
            self.message('Could not export to that location. Choose a writable folder and try again.', error=True)
            return
        self.message('Invoice PDF exported.' if self.issued else 'Draft PDF exported with a draft designation.')

    def print_issued(self):
        if self.print_job is not None:
            self.message('The system print dialog is already open.')
            return
        try:
            self.archive_invoice()
        except ERRORS:
            self.pdf_problem()
            return
        job = QProcess(self)
        self.print_job = job
        job.setStandardErrorFile(QProcess.nullDevice())
        job.setStandardOutputFile(QProcess.nullDevice())
        job.finished.connect(lambda code, status: self.print_finished(code if status == QProcess.ExitStatus.NormalExit else PRINT_ERROR))
        job.errorOccurred.connect(lambda error: self.print_finished(PRINT_ERROR) if error == QProcess.ProcessError.FailedToStart else None)
        job.start(sys.executable, ['-m', 'counter.printing', str(self.store.root), self.issued['id']])

    def print_finished(self, code):
        if self.print_job is not None:
            self.print_job.deleteLater()
            self.print_job = None
        if code == PRINTED:
            self.message('Invoice sent to the system print queue.')
        elif code == NO_PRINTER:
            self.message('No system printer is available. The invoice and PDF are saved. Connect a printer and try again.', error=True)
        elif code != CANCELLED:
            self.message('Printing failed. The issued invoice is saved and can be printed again.', error=True)

    def backup(self):
        directory = QFileDialog.getExistingDirectory(self, 'Choose backup destination', self.store.setting('backup_directory', ''))
        if not directory or (self.dirty and not self.save_draft()):
            return
        try:
            result = self.backup_task('Creating and verifying backup', lambda store: store.backup(directory))
            self.store.set_setting('backup_directory', directory)
            self.message(f'Backup verified and saved to {result}.')
        except ERRORS as error:
            self.message(f'Backup failed. {error}', error=True)

    def verify_backup(self):
        directory = QFileDialog.getExistingDirectory(self, 'Choose a COUNTER-037 backup')
        if directory:
            try:
                result = self.backup_task('Verifying backup', lambda store: store.validate_backup(directory))
                self.message(f"Backup verified · Schema {result['schema']} · {len(result['files'])} files.")
            except ERRORS as error:
                self.message(f'Backup validation failed. {error}', error=True)

    def restore(self):
        directory = QFileDialog.getExistingDirectory(self, 'Choose a COUNTER-037 backup')
        if not directory:
            return
        action = self.confirm('Restore backup', 'Replace current billing records with this backup?',
                              [('Create recovery copy and restore', QMessageBox.ButtonRole.DestructiveRole)],
                              'The app first creates a verified recovery backup of the current records.')
        if not action or (self.dirty and not self.save_draft()):
            return
        try:
            recovery = self.backup_task('Creating a recovery copy and restoring',
                                        lambda store: store.restore(directory, store.root.parent / 'COUNTER-037 Recovery'))
            self.profile = self.store.profile()
            self.dark = bool(self.store.setting('dark', False))
            apply_theme(QApplication.instance(), self.dark, self.store.setting('brand_color'))
            self.theme_button.setText('Light mode' if self.dark else 'Dark mode')
            draft = self.store.initial_draft()
            invoice = self.store.invoice(self.store.setting('active_invoice'))
            if invoice and not self.store.get_draft(draft['id']):
                self.load_invoice(invoice)
            else:
                self.load_draft(draft, saved=bool(self.store.get_draft(draft['id'])))
            self.message(f'Backup restored. Recovery copy saved to {recovery}.')
        except ERRORS as error:
            self.message(f'Restore failed. {error}', error=True)

    def backup_task(self, title, operation):
        dialog = BackupProgress(self, Qt.WindowType.Dialog | Qt.WindowType.CustomizeWindowHint | Qt.WindowType.WindowTitleHint)
        dialog.setWindowTitle('COUNTER-037 Backup')
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(title))
        progress = QProgressBar()
        progress.setRange(0, 0)
        progress.setAccessibleName(title)
        layout.addWidget(progress)
        task = BackupTask(self.store.root, operation, self)
        task.finished.connect(dialog.accept)
        task.start()
        dialog.exec()
        task.wait()
        task.deleteLater()
        if task.error:
            raise task.error
        return task.result

    def toggle_theme(self):
        value = not self.dark
        try:
            self.store.set_setting('dark', value)
        except ERRORS as error:
            self.message(str(error), error=True)
            return
        self.dark = value
        apply_theme(QApplication.instance(), value, self.store.setting('brand_color'))
        self.theme_button.setText('Light mode' if value else 'Dark mode')

    def toggle_preview(self):
        if self.narrow:
            self.toggle_expanded()
        else:
            self.preview_preference = not self.preview_preference
            self.sync_preview()

    def sync_preview(self):
        visible = self.full_preview or (self.preview_preference and not self.narrow)
        self.preview.setVisible(visible)
        self.editor_scroll.setVisible(not self.full_preview)
        self.preview_button.setText('Hide preview' if visible else 'Show preview')

    def toggle_expanded(self):
        if not self.full_preview:
            self.previous_sizes = self.splitter.sizes()
        self.full_preview = not self.full_preview
        self.sync_preview()
        self.preview.expand.setText('↙' if self.full_preview else '↗')
        self.preview.expand.setAccessibleName('Return to editor (F8)' if self.full_preview else 'Expand invoice preview (F8)')
        self.preview.expand.setToolTip(self.preview.expand.accessibleName())
        if not self.full_preview and self.previous_sizes[1] > 0:
            self.splitter.setSizes(self.previous_sizes)
        self.preview.scale()

    def add_or_focus(self):
        if self.issued:
            return
        if self.product['price'].text():
            self.add_product()
        else:
            self.product['description'].setFocus()

    def shortcuts(self):
        for key, handler in [('F2', self.find_customer), ('F3', self.find_product), ('F4', self.add_or_focus),
                             ('F8', self.toggle_expanded), ('Ctrl+N', self.start_new), ('Ctrl+S', self.save_draft),
                             ('Ctrl+P', self.issue_or_print), ('Escape', self.escape)]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(handler)

    def escape(self):
        if self.full_preview:
            self.toggle_expanded()

    def shortcut_help(self):
        QMessageBox.information(self, 'Keyboard shortcuts', 'F2  Find customer\nF3  Find product\nF4  Add or focus product\n'
                                'F8  Expand or restore preview\nCtrl+N  New invoice\nCtrl+S  Save draft\n'
                                'Ctrl+P  Review or print invoice\nEsc  Dismiss dialog or expanded preview')

    def closeEvent(self, event):
        if self.dirty and not self.save_draft():
            event.ignore()
            return
        event.accept()
