"""Explicit selection of optional ZoiB packages for Live Editor."""

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QGroupBox, QLabel, QVBoxLayout, QWidget,
)

from zoia_lib.backend import zoib_release as release


class ExtrasDialog(QDialog):
    def __init__(self, parent, info):
        super().__init__(parent)
        self.setWindowTitle(f"Optional packages · ZoiB {release.VERSION}")
        self.info = info
        self.choices = {}
        self.persistent = False
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"{parent.package_source()} Required files and unchecked modules stay untouched. "
            "Status reflects active packages in memory. The SD card may differ.", wordWrap=True
        ))
        self.pedal = QCheckBox("My device is a ZOIA pedal. Euroburo is unsupported here.")
        for group, heading in ((release.MODULE, "Modules"), (release.PEDAL, "Pedal only")):
            box = QGroupBox(heading)
            grid = QGridLayout(box)
            grid.setHorizontalSpacing(18)
            grid.setColumnStretch(1, 1)
            if group == release.PEDAL:
                grid.addWidget(self.pedal, 0, 0, 1, 3)
            for name, pkg in release.EXTRAS.items():
                if pkg.group != group:
                    continue
                row = grid.rowCount()
                choice = QCheckBox(pkg.title)
                choice.setToolTip(f"/ZOIB/{name}.ZPK")
                self.choices[name] = choice
                if group == release.PEDAL:
                    choice.setEnabled(False)
                choice.toggled.connect(self._refresh)
                active = info.packages.get(name)
                status = "Inactive" if active is None else "Active" if active == pkg.crc else "Version differs"
                grid.addWidget(choice, row, 0)
                grid.addWidget(QLabel(pkg.description), row, 1)
                grid.addWidget(QLabel(status), row, 2)
            layout.addWidget(box)
        self.pedal.toggled.connect(self._toggle_pedal)
        layout.addWidget(QLabel(
            "Install on SD backs up replaced files and verifies each write. SdMidi may load temporarily. "
            "Keep power, MIDI and the card connected and stay on the patch grid. "
            "An interrupted write can leave an incomplete file.", wordWrap=True
        ))
        self.summary = QLabel(wordWrap=True)
        layout.addWidget(self.summary)
        buttons = QDialogButtonBox()
        self.temporary = buttons.addButton("Load Until Reboot", QDialogButtonBox.ActionRole)
        self.save = buttons.addButton("Install on SD", QDialogButtonBox.ActionRole)
        self.temporary.clicked.connect(self.accept)
        self.save.clicked.connect(self._save)
        cancel = buttons.addButton(QDialogButtonBox.Cancel)
        cancel.clicked.connect(self.reject)
        cancel.setDefault(True)
        layout.addWidget(buttons)
        for widget in self.findChildren(QWidget):
            widget.setFont(parent.font())
        self._refresh()

    def _toggle_pedal(self, enabled):
        for name, choice in self.choices.items():
            if release.EXTRAS[name].group == release.PEDAL:
                if not enabled:
                    choice.setChecked(False)
                choice.setEnabled(enabled)

    @property
    def selected(self):
        return tuple(name for name, choice in self.choices.items() if choice.isChecked())

    def _refresh(self):
        names = self.selected
        active = self.info.packages
        differing = any(n in active and active[n] != release.EXTRAS[n].crc for n in names)
        inactive = any(n not in active for n in names)
        self.save.setEnabled(bool(names))
        self.temporary.setEnabled(inactive and not differing)
        if not names:
            message = "Select at least one package."
        elif differing:
            message = "Save your patch and reboot after installation to activate the selected versions."
        elif inactive:
            message = "Load Until Reboot starts inactive packages in memory without writing to the card."
        else:
            message = "Already active. Install on SD checks the saved files for the next boot."
        self.summary.setText(message)

    def _save(self):
        self.persistent = True
        self.accept()
