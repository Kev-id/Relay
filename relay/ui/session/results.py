"""结果对照使用运行的只读快照，后台更新时不打断阅读。"""

from random import SystemRandom

from PySide6.QtCore import QCoreApplication, QIODevice, QSaveFile, QSignalBlocker, Qt
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...core.results import Output, blind_candidates, outputs, report_markdown
from ...core.retrospective import retrospective
from ...core.sessions.models import Run
from .. import theme
from ..widgets.markdown import Markdown
from ..widgets.motion import ActionButton


class OutputPane(QWidget):
    def __init__(self, entries: list[Output], index: int):
        super().__init__()
        self.blind = False
        self.picker = QComboBox()
        self.picker.setMinimumContentsLength(10)
        self.picker.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.meta = QLabel()
        self.meta.setTextFormat(Qt.TextFormat.PlainText)
        self.meta.setObjectName("Muted")
        self.meta.setWordWrap(True)
        self.output = Markdown()
        self.output.setObjectName("ResultText")
        self.copy = ActionButton(self.tr("Copy"))
        self.copy.setObjectName("Tool")
        theme.set_icon(self.copy, "copy", theme.TEXT2, 15)
        self.copy.clicked.connect(self.copy_text)
        self.quote = ActionButton(self.tr("Quote"))
        self.quote.setToolTip(
            self.tr(
                "Add the selected passage or the whole reply to the input box; edit before sending"
            )
        )
        self.quote.setObjectName("Tool")
        self.quote.setAutoDefault(False)
        tools = QHBoxLayout()
        tools.addWidget(self.picker, 1)
        tools.addWidget(self.quote)
        tools.addWidget(self.copy)
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 0, 6, 0)
        box.addLayout(tools)
        box.addWidget(self.meta)
        box.addWidget(self.output, 1)
        self.picker.currentIndexChanged.connect(self.render)
        self.populate(entries, index)

    def populate(self, entries: list[Output], index: int, blind=False):
        previous = self.entry() if self.picker.count() else None
        self.entries = entries
        self.blind = blind
        with QSignalBlocker(self.picker):
            self.picker.clear()
            for i, item in enumerate(entries, 1):
                self.picker.addItem(self.tr("Candidate {}").format(i) if blind else item.name)
            self.picker.setCurrentIndex(index)
        self.render(keep_position=self.entry() is previous)

    def entry(self):
        return self.entries[self.picker.currentIndex()]

    def copy_text(self):
        QApplication.clipboard().setText(self.entry().text)
        self.copy.setText(self.tr("Copied"))

    def render(self, *, keep_position=False):
        item = self.entry()
        step = item.step
        self.copy.setText(self.tr("Copy"))
        usage = f" · {step.tokens:,} tokens" if step.tokens else ""
        if self.blind:
            self.meta.setText(self.tr("Source hidden · text unchanged"))
        else:
            state = QCoreApplication.translate("labels", theme.STATE_LABELS[step.state])
            self.meta.setText(f"{step.source} · {state}{usage}")
        if keep_position:
            return
        self.output.show_text(item.text)
        self.output.moveCursor(QTextCursor.MoveOperation.Start)


class ResultsDialog(QDialog):
    def __init__(self, run: Run, parent=None, *, draft_size=0):
        super().__init__(parent)
        self.run = run
        self.setWindowTitle(self.tr("Compare results"))
        self.resize(1040, 700)
        self.reference = ""
        self.draft_size = draft_size
        self.entries = entries = outputs(run)
        self.candidates = blind_candidates(run, entries)
        self.panes = [OutputPane(entries, i) for i in range(min(2, len(entries)))]
        self.split = split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        for pane in self.panes:
            split.addWidget(pane)
        self.sync = QCheckBox(self.tr("Sync scrolling"))
        self.sync.setVisible(len(self.panes) == 2)
        self.blind = QCheckBox(self.tr("Blind comparison"))
        self.blind.setVisible(bool(self.candidates))
        self.blind.setToolTip(
            self.tr(
                "Shuffles the first batch of finished parallel replies and hides titles, models "
                "and usage. Uncheck to reveal sources."
            )
        )
        self.blind.toggled.connect(self.toggle_blind)
        if len(self.panes) == 2:
            left, right = [p.output.verticalScrollBar() for p in self.panes]
            left.valueChanged.connect(lambda: self.follow(left, right))
            right.valueChanged.connect(lambda: self.follow(right, left))
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(self.tr("Search both panes; Enter for the next match"))
        self.search.returnPressed.connect(self.find)
        self.search.textChanged.connect(self.reset_status)
        self.recap = Markdown()
        self.recap.hide()
        self.recap_button = ActionButton(self.tr("Recap"))
        self.recap_button.setCheckable(True)
        self.recap_button.setAutoDefault(False)
        self.recap_button.setVisible(bool(run.job.flow))
        self.recap_button.setToolTip(
            self.tr("See key trade-offs, verification notes and usage; no model calls")
        )
        self.recap_button.toggled.connect(self.toggle_recap)
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self.focus_search)
        QShortcut(QKeySequence("F3"), self, activated=self.find)
        QShortcut(QKeySequence("Shift+F3"), self, activated=lambda: self.find(True))
        self.status = QLabel()
        self.status.setObjectName("Muted")
        self.reset_status()
        self.export_button = save = ActionButton(self.tr("Export report"))
        save.setAutoDefault(False)
        save.setToolTip(
            self.tr(
                "Exports the recap, current node outputs and verification notes; no requests "
                "or superseded text"
            )
        )
        save.clicked.connect(self.save)
        tools = QHBoxLayout()
        tools.addWidget(self.search, 1)
        tools.addWidget(self.blind)
        tools.addWidget(self.sync)
        tools.addWidget(self.status)
        tools.addWidget(self.recap_button)
        tools.addWidget(save)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 18, 18, 16)
        box.setSpacing(18)
        box.addLayout(tools)
        box.addWidget(split, 1)
        box.addWidget(self.recap, 1)
        for pane in self.panes:
            pane.copy.setAutoDefault(False)
            pane.quote.setVisible(bool(run.job.flow and run.job.controller))
            pane.quote.clicked.connect(lambda _=False, p=pane: self.quote(p))
            pane.picker.currentIndexChanged.connect(self.reset_status)

    def reset_status(self):
        if self.blind.isChecked():
            self.status.setText(
                self.tr("{} candidates · uncheck to reveal sources").format(
                    len(self.candidates)
                )
            )
        else:
            self.status.setText(
                self.tr("{} records · {} tokens reported").format(
                    len(self.entries), f"{self.run.tokens:,}"
                )
            )

    def toggle_recap(self, checked):
        if checked and not self.recap.toPlainText():
            self.recap.show_text(retrospective(self.run))
        self.recap_button.setText(self.tr("Back to compare") if checked else self.tr("Recap"))
        self.split.setVisible(not checked)
        self.recap.setVisible(checked)
        self.blind.setEnabled(not checked)
        self.sync.setEnabled(not checked)
        self.search.setPlaceholderText(
            self.tr("Search the recap")
            if checked
            else self.tr("Search both panes; Enter for the next match")
        )
        self.reset_status()

    def toggle_blind(self, checked):
        if checked:
            entries = self.candidates.copy()
            SystemRandom().shuffle(entries)
            for index, pane in enumerate(self.panes):
                pane.populate(entries, index, blind=True)
        else:
            for pane in self.panes:
                pane.populate(self.entries, self.entries.index(pane.entry()))
        self.export_button.setEnabled(not checked)
        self.recap_button.setEnabled(not checked)
        self.reset_status()

    def quote(self, pane):
        cursor = pane.output.textCursor()
        text = cursor.selection().toPlainText() if cursor.hasSelection() else pane.entry().text
        title = pane.picker.currentText()
        lines = "\n".join(f"> {line}" for line in text.strip().splitlines())
        reference = self.tr('Quoted "{}"\n').format(title) + lines + "\n\n"
        if self.draft_size + len(reference) > 8000:
            self.status.setText(
                self.tr("Input limit exceeded; select a shorter passage to quote")
            )
            return
        self.reference = reference
        self.accept()

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def follow(self, source, other):
        if self.sync.isChecked() and source.maximum():
            with QSignalBlocker(other):
                other.setValue(round(source.value() * other.maximum() / source.maximum()))

    def find(self, backward=False):
        query = self.search.text().strip()
        if not query:
            return
        found = 0
        flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
        restart = QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start
        targets = (
            [self.recap] if self.recap_button.isChecked() else [p.output for p in self.panes]
        )
        for output in targets:
            if not output.find(query, flags):
                output.moveCursor(restart)
                if not output.find(query, flags):
                    continue
            found += 1
        self.status.setText(
            self.tr("{} outputs contain the query").format(found)
            if found
            else self.tr("No matches")
        )

    def save(self):
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Export report"), "Relay-report.md", "Markdown (*.md)"
        )
        if not path:
            return
        dest = QSaveFile(path)
        data = report_markdown(self.run).encode("utf-8")
        if (
            not dest.open(QIODevice.OpenModeFlag.WriteOnly)
            or dest.write(data) != len(data)
            or not dest.commit()
        ):
            QMessageBox.warning(self, self.tr("Could not save"), dest.errorString())
            return
        self.status.setText(self.tr("Report saved"))
