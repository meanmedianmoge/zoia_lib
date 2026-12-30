from dataclasses import dataclass
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from zoia_lib.backend import zoib_packages
from zoia_lib.backend.midi import BYPASS_CC, CONTINUE, START, STOP, IncomingClock, MidiConnection
from zoia_lib.backend.patch_binary import PatchBinary, custom_function_ids
from zoia_lib.backend.zoib import (
    DeviceBusy, PatchSendError, ZoibMeter, read_active_status, read_device_info, read_editor_patch, read_metrics,
    send_patch,
)
from zoia_lib.backend.zoib_release import (
    REQUIRED_PACKAGES, RUNTIME_CHECKSUM, VERSION as ZOIB_VERSION, module_conflicts, package_detail,
)
from zoia_lib.interface.ZOIALibrarian_guide import LiveEditorGuide
from zoia_lib.interface.ZOIALibrarian_packages import ExtrasDialog


class MetricsDialog(QDialog):
    def __init__(self, parent, rows):
        super().__init__(parent)
        self.setWindowTitle("ZoiB package metrics")
        self.setAttribute(Qt.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        table = QTreeWidget()
        table.setRootIsDecorated(False)
        table.setAlternatingRowColors(True)
        table.setHeaderLabels(["Package", "Metric", "Value", "Module", "Page", "Cell"])
        for row in rows:
            value = row.value
            if row.name == "state":
                value = {"0": "Loading", "1": "Preparing", "2": "Ready"}.get(value, f"Error {value}")
            elif row.package == "CONV" and row.name == "peak":
                value = ("≥ " if value == "524288" else "") + value + " cycles"
            elif row.package == "SRAM" and row.name.startswith(("usable", "live", "largest")):
                value += " bytes"
            position = [str(n) for n in row.location] if row.location else []
            QTreeWidgetItem(table, [row.package, row.name, value, *position])
        for col in range(table.columnCount()):
            table.resizeColumnToContents(col)
        layout.addWidget(table)
        layout.addWidget(QLabel("One-time reading. Module, page and cell numbers start at zero."))
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(540, 400)


@dataclass(frozen=True)
class PatchUpload:
    name: str
    image: bytes
    backup_directory: Path
    expected_catalog: dict | None = None


class PatchTransferWorker(QThread):
    backup_ready = Signal(str, int)
    progress = Signal(str)

    def __init__(self, connection, parent, upload=None, *, slot_check=False, setup_check=False, install=None):
        super().__init__(parent)
        self.connection = connection
        self.upload = upload
        self.live_request = None
        self.live_result = None
        self.slot_check = slot_check
        self.setup_check = setup_check
        self.install = install
        self.install_result = None
        self.device_info = None
        self.cancelled = Event()
        self.decision = Event()
        self.approved = False
        self.patch = None
        self.backup = None
        self.slot = None
        self.observation = None
        self.device_busy = False
        self.fast_meter = False
        self.sent = False
        self.error = None

    def run(self):
        try:
            if self.live_request is not None:
                self.live_result = self.live_request(self.connection, self.cancelled)
                return
            if self.install:
                self.install_result = zoib_packages.install_packages(
                    self.connection, self.cancelled, self.install, self.progress.emit
                )
                return
            if self.setup_check:
                self.device_info = read_device_info(self.connection, self.cancelled)
                if self.cancelled.is_set() or self.device_info.missing:
                    return
            if self.slot_check or self.setup_check:
                self.observation = read_active_status(self.connection, self.cancelled,
                                                      probe=self.setup_check, fast=self.fast_meter)
                self.slot = self.observation.slot
            elif self.upload is None:
                self.patch = read_editor_patch(self.connection, self.cancelled)
            else:
                backup = send_patch(
                    self.connection, self.cancelled, self.upload.image,
                    self.upload.backup_directory, self._confirm_backup,
                    expected_catalog=self.upload.expected_catalog,
                )
                if backup is not None:
                    self.backup = backup
                    self.sent = True
        except DeviceBusy as error:
            self.device_busy = True
            self.error = str(error)
        except PatchSendError as error:
            self.backup = error.backup
            self.error = str(error)
        except KeyError as error:
            self.error = f"The downloaded patch uses module data the editor does not recognize ({error})."
        except Exception as error:
            self.error = str(error)

    def _confirm_backup(self, backup, slot):
        self.backup = backup
        self.slot = slot
        self.backup_ready.emit(str(backup), slot)
        self.decision.wait()
        return self.approved

    def confirm(self, approved):
        self.approved = approved
        self.decision.set()

    def cancel(self):
        self.cancelled.set()
        self.decision.set()


class LiveEditorTab(QWidget):
    """Own the MIDI connection shared by the library and patch editors."""

    # QVariantMap sorts nested block names, corrupting file-order knob mappings.
    patch_read = Signal(object)
    disconnected = Signal()
    guide_finished = Signal()

    def __init__(self, parent, *, package_backups=None):
        super().__init__(parent)
        self.package_backups = package_backups or Path.home() / "ZoiB Backups"
        self.connection = MidiConnection()
        self.connection_id = 0
        self.incoming_clock = IncomingClock()
        self.transfer = None
        self.pending_upload = None
        self.confirmation = None
        self.transfer_origin = None
        self.ports_loaded = False
        self.guide = None
        self.device_info = None
        self.awaiting_reboot = False
        self.recheck_on_reply = False
        # Incoming MIDI drains locally. Only the slot timer polls the pedal.
        self.fast_meter = None
        self.timer = QTimer(self, interval=25)
        self.timer.timeout.connect(self._poll)
        self.slot_timer = QTimer(self, interval=2500)
        self.slot_timer.timeout.connect(self.refresh_active_slot)

        layout = QVBoxLayout(self)
        connection_group = QGroupBox("MIDI Connection")
        connection_group.setMaximumWidth(620)
        ports = QFormLayout(connection_group)
        self.input_port = QComboBox()
        self.output_port = QComboBox()
        ports.addRow("Input from ZOIA", self.input_port)
        ports.addRow("Output to ZOIA", self.output_port)
        port_buttons = QHBoxLayout()
        self.refresh = QPushButton("Refresh Ports", clicked=self.refresh_ports)
        self.connect_button = QPushButton("Connect", clicked=self._toggle_connection)
        port_buttons.addWidget(self.refresh)
        port_buttons.addWidget(self.connect_button)
        ports.addRow(port_buttons)
        self.connection_status = QLabel("Disconnected")
        ports.addRow("Connection", self.connection_status)
        self.active_slot = QLabel("—")
        self.active_slot.setTextFormat(Qt.PlainText)
        self.dsp = QLabel("DSP —")
        self.dsp.setToolTip("Last reading from ZOIA. Short spikes between checks can be missed.")
        readings = QHBoxLayout()
        readings.addWidget(self.active_slot)
        readings.addSpacing(12)
        readings.addWidget(self.dsp)
        readings.addStretch()
        ports.addRow("Last slot", readings)
        self.read_status = QPushButton("Read Slot and DSP", clicked=self.refresh_active_slot)
        self.auto_refresh = QCheckBox()
        self._set_meter_mode(None)
        refresh_controls = QHBoxLayout()
        refresh_controls.addWidget(self.read_status)
        refresh_controls.addWidget(self.auto_refresh)
        self.metrics_button = QPushButton("Metrics…", clicked=self._read_metrics)
        self.metrics_button.setToolTip("Read POWF, SRAM, NAM and IR Room once. May scan the patch.")
        refresh_controls.addWidget(self.metrics_button)
        refresh_controls.addStretch()
        ports.addRow("", refresh_controls)
        connection_row = QHBoxLayout()
        connection_row.addWidget(connection_group, 1)
        self.setup_group = QGroupBox("ZoiB setup")
        setup = QFormLayout(self.setup_group)
        self.firmware = QLabel()
        self.packages = QLabel()
        self.active_extras = QLabel()
        self.setup_status = QLabel()
        for label in (self.firmware, self.packages, self.active_extras, self.setup_status):
            label.setTextFormat(Qt.PlainText)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setWordWrap(True)
        setup.addRow("Firmware", self.firmware)
        setup.addRow("Required", self.packages)
        setup.addRow("Extras", self.active_extras)
        setup.addRow("Live editing", self.setup_status)
        self.recheck = QPushButton("Check Again", clicked=self.check_device)
        self.install_button = QPushButton("Install Required…", clicked=self._offer_install)
        self.extras_button = QPushButton("Install Extras…", clicked=self._offer_extras)
        setup_buttons = QHBoxLayout()
        setup_buttons.addWidget(self.recheck)
        setup_buttons.addWidget(self.install_button)
        setup_buttons.addWidget(self.extras_button)
        setup.addRow(setup_buttons)
        connection_row.addWidget(self.setup_group, 1)
        layout.addLayout(connection_row)

        actions = QHBoxLayout()
        self.read_button = QPushButton("Open in Editor", clicked=self.read_from_zoia)
        self.send_button = QPushButton("Send to ZOIA", clicked=lambda: self._start_upload())
        self.midi_test_button = QPushButton("MIDI Test", checkable=True)
        actions.addWidget(self.read_button)
        actions.addWidget(self.send_button)
        actions.addWidget(self.midi_test_button)
        actions.addWidget(QPushButton("Getting Started…", clicked=self.show_guide))
        actions.addStretch()
        layout.addLayout(actions)
        self.status = QLabel("Connect both MIDI ports to open the active patch.")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)

        self.diagnostics = QWidget()
        diagnostic_layout = QVBoxLayout(self.diagnostics)
        diagnostic_layout.setContentsMargins(0, 0, 0, 0)

        self.send_controls = QGroupBox("MIDI Controls")
        send = QFormLayout(self.send_controls)
        self.star_channel = self._spin(1, 16, 1)
        self.star_channel.setToolTip("Match Starred CC ch in the ZOIA Config Menu.")
        self.device_channel = self._spin(1, 16, 1)
        self.device_channel.setToolTip("Match Midi Ch in the ZOIA Config Menu.")
        send.addRow("Starred CC channel", self.star_channel)
        self.starred = QComboBox()
        self.starred.currentIndexChanged.connect(self._select_starred)
        send.addRow("Starred parameter", self.starred)
        self.cc = self._spin(0, 127, 1)
        self.value = self._spin(0, 127, 64)
        cc_row = QHBoxLayout()
        cc_row.addWidget(self.cc)
        cc_row.addWidget(QLabel("Value"))
        cc_row.addWidget(self.value)
        cc_row.addWidget(QPushButton("Send CC", clicked=self._send_starred))
        send.addRow("CC number", cc_row)
        send.addRow("Device MIDI channel", self.device_channel)
        bypass = QHBoxLayout()
        for label, value in (("Bypass", 0), ("Toggle", 64), ("Engage", 127)):
            bypass.addWidget(QPushButton(label, clicked=lambda checked=False, cc=value: self._send_bypass(cc)))
        send.addRow("Bypass (CC 60)", bypass)
        self.bpm = QDoubleSpinBox()
        self.bpm.setRange(20, 300)
        self.bpm.setDecimals(1)
        self.bpm.setValue(120)
        self.bpm.setSuffix(" BPM")
        clock = QHBoxLayout()
        clock.addWidget(self.bpm)
        self.start = QPushButton("Start Clock", clicked=self._start_clock)
        self.stop = QPushButton("Stop Clock", clicked=self._stop_clock)
        clock.addWidget(self.start)
        clock.addWidget(self.stop)
        send.addRow("Tempo", clock)
        diagnostic_layout.addWidget(self.send_controls)

        patch_row = QHBoxLayout()
        self.patch_name = QLabel()
        self.patch_name.setTextFormat(Qt.PlainText)
        self.patch_name.setWordWrap(True)
        patch_row.addWidget(self.patch_name, 1)
        patch_row.addWidget(QPushButton("Load Patch File…", clicked=self._load_patch))
        diagnostic_layout.insertLayout(0, patch_row)

        monitor = QGroupBox("MIDI Monitor")
        monitor_layout = QVBoxLayout(monitor)
        self.received_tempo = QLabel("Incoming clock: —")
        monitor_layout.addWidget(self.received_tempo)
        self.log = QPlainTextEdit(readOnly=True, maximumBlockCount=200)
        monitor_layout.addWidget(self.log)
        diagnostic_layout.addWidget(monitor, 1)
        layout.addWidget(self.diagnostics, 1)
        layout.addStretch()
        self.diagnostics.hide()
        self.midi_test_button.toggled.connect(self.diagnostics.setVisible)
        self.midi_test_button.toggled.connect(self._update_slot_timer)
        self.auto_refresh.toggled.connect(self._update_slot_timer)
        self.set_patch(None)
        self._update_controls()

    @property
    def has_patch_connection(self):
        return self.connection.input is not None and self.connection.output is not None

    @property
    def installing_packages(self):
        return self.transfer is not None and self.transfer.install is not None

    def showEvent(self, event):
        super().showEvent(event)
        if not self.ports_loaded:
            self.refresh_ports()
        self._update_slot_timer()

    def _set_meter_mode(self, fast):
        # Preserve the user's choice across a successful Check Again.
        if fast is None or fast != self.fast_meter:
            self.auto_refresh.setChecked(bool(fast))
        self.fast_meter = fast
        self.auto_refresh.setText("Quick refresh (2.5 s)" if fast else "Auto-refresh (2.5 s)")
        self.auto_refresh.setToolTip(
            "Reads slot and DSP directly without scanning the patch." if fast else
            "Each refresh scans the active patch over MIDI. Leave off if you hear clicks while playing."
        )

    def _update_slot_timer(self):
        if (self.auto_refresh.isChecked() and self.isVisible() and self.has_patch_connection
                and not self.midi_test_button.isChecked()):
            self.slot_timer.start()
        else:
            self.slot_timer.stop()

    def hideEvent(self, event):
        self.slot_timer.stop()
        super().hideEvent(event)

    def set_app_font(self, font):
        # Qt stylesheets can prevent child controls from inheriting the font.
        self.ensurePolished()
        self.setFont(font)
        for widget in self.findChildren(QWidget):
            widget.ensurePolished()
            widget.setFont(font)

    def show_guide(self):
        if self.guide is None:
            self.guide = LiveEditorGuide(self)
            self.guide.accepted.connect(self.guide_finished)
            self.set_app_font(self.font())
        self.guide.show()
        self.guide.raise_()
        self.guide.activateWindow()

    def show_midi_test(self, patch):
        self.set_patch(patch)
        self.midi_test_button.setChecked(True)

    @staticmethod
    def _spin(minimum, maximum, value):
        return QSpinBox(minimum=minimum, maximum=maximum, value=value)

    def set_patch(self, patch):
        self.starred.clear()
        self.starred.addItem("Manual CC", None)
        self.patch_name.setText("No patch selected" if patch is None else f"Patch: {patch['name']}")
        if patch is None:
            return
        for star in patch["starred"]:
            controller = star["midi_cc"]
            if not isinstance(controller, int) or not 0 <= controller <= 127:
                continue
            index = star["module"]
            module = patch["modules"][index]
            name = module.get("name") or module["type"]
            block = PatchBinary._get_block_name(module["blocks"], star["block"])
            block = block or f"Block {star['block']}"
            self.starred.addItem(f"{index + 1}. {name} / {block} (CC {controller})", controller)

    def _select_starred(self):
        controller = self.starred.currentData()
        self.cc.setEnabled(controller is None)
        if controller is not None:
            self.cc.setValue(controller)

    def _load_patch(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load ZOIA Patch", "", "ZOIA patches (*.bin)")
        if path:
            try:
                patch = PatchBinary().parse_data(Path(path).read_bytes())
                self.set_patch(patch)
            except Exception as error:
                self.status.setText(f"Could not read patch: {error}")

    def refresh_ports(self):
        if self.connection.input is not None or self.connection.output is not None:
            self.status.setText("Disconnect before refreshing ports.")
            return
        for combo in (self.input_port, self.output_port):
            combo.clear()
            combo.addItem("None", None)
        try:
            inputs, outputs = self.connection.ports()
        except Exception as error:
            self.status.setText(f"MIDI unavailable: {error}")
            return
        for combo, names in ((self.input_port, inputs), (self.output_port, outputs)):
            for index, name in enumerate(names):
                combo.addItem(name, (index, name))
        self.ports_loaded = True
        self.status.setText("Select input and/or output ports." if inputs or outputs else "No MIDI ports found.")

    def _toggle_connection(self):
        if self.connection.input is not None or self.connection.output is not None:
            self._disconnect()
            return
        input_port = self.input_port.currentData()
        output_port = self.output_port.currentData()
        if input_port is None and output_port is None:
            self.status.setText("Select at least one MIDI port.")
            return
        try:
            self.connection.connect(input_port, output_port)
        except Exception as error:
            self.status.setText(f"Could not connect: {error}")
            return
        if self.pending_upload is not None and self.connection.input is not None and self.connection.output is not None:
            self.status.setText(f"MIDI connected. Click Send to ZOIA to send {self.pending_upload.name}.")
        else:
            self.status.setText("MIDI connected.")
        self.timer.start()
        self._update_controls()
        if self.has_patch_connection:
            self._update_slot_timer()
            self.check_device()
        else:
            self.status.setText("MIDI Test is available. Connect both ports to check ZoiB.")

    def _disconnect(self, message="MIDI disconnected."):
        if self.installing_packages:
            return
        self.timer.stop()
        self.slot_timer.stop()
        self._set_meter_mode(None)
        self.connection_id += 1
        if self.transfer is not None:
            worker = self._cancel_transfer()
            if worker.approved:
                message = f"{message} Check the pedal before sending again. Backup: {worker.backup}"
        if self.confirmation is not None:
            self.confirmation.reject()
        try:
            self.connection.close()
        except Exception as error:
            message = f"{message} MIDI shutdown: {error}"
        self.incoming_clock = IncomingClock()
        self.received_tempo.setText("Incoming clock: —")
        self.active_slot.setText("—")
        self.dsp.setText("DSP —")
        self.active_slot.setToolTip("")
        self.awaiting_reboot = False
        self._clear_device_info()
        self._set_transfer_status(message)
        self.transfer_origin = None
        self.disconnected.emit()
        self._update_controls()

    def _cancel_transfer(self):
        worker, self.transfer = self.transfer, None
        worker.cancel()
        worker.wait()
        worker.deleteLater()
        return worker

    def _update_controls(self, clock_running=False):
        output_open = self.connection.output is not None
        connected = output_open or self.connection.input is not None
        transfer_busy = self.transfer is not None and not self.transfer.slot_check
        can_transfer = not transfer_busy and self.has_patch_connection
        connection_status = "Disconnected"
        if connected:
            connection_status = "Connected" if self.has_patch_connection else "Connected (one port)"
        self.connection_status.setText(connection_status)
        self.setup_group.setVisible(self.has_patch_connection)
        self.recheck.setEnabled(can_transfer)
        can_observe = self.has_patch_connection and not (self.device_info and self.device_info.missing)
        self.read_status.setEnabled(can_observe and self.transfer is None)
        self.metrics_button.setVisible(bool(self.device_info and self.device_info.metrics_available))
        self.metrics_button.setEnabled(can_transfer and not clock_running)
        self.auto_refresh.setEnabled(can_observe)
        reason = zoib_packages.unavailable_reason(self.device_info)
        self.install_button.setEnabled(can_transfer and not clock_running and not reason)
        self.install_button.setToolTip("Stop MIDI clock first." if clock_running else reason)
        extras_reason = zoib_packages.extras_unavailable_reason(self.device_info)
        self.extras_button.setEnabled(can_transfer and not clock_running and not extras_reason)
        self.extras_button.setToolTip("Stop MIDI clock first." if clock_running else extras_reason)
        self.connect_button.setEnabled(not self.installing_packages)
        self.connect_button.setText("Disconnect" if connected else "Connect")
        self.input_port.setEnabled(not connected)
        self.output_port.setEnabled(not connected)
        self.refresh.setEnabled(not connected)
        self.send_controls.setEnabled(output_open and self.transfer is None)
        self.read_button.setEnabled(can_transfer)
        self.send_button.setVisible(self.pending_upload is not None)
        self.send_button.setEnabled(can_transfer)
        self.start.setEnabled(not clock_running)
        self.bpm.setEnabled(not clock_running)
        self.stop.setEnabled(clock_running)

    def _clear_device_info(self):
        self.device_info = None
        self.recheck_on_reply = False
        for label in (self.firmware, self.packages, self.active_extras, self.setup_status):
            label.setText("—")
            label.setToolTip("")

    def check_device(self):
        if not self.has_patch_connection or not self._ready_for_patch_transfer():
            return
        self._clear_device_info()
        self.active_slot.setText("—")
        self.dsp.setText("DSP —")
        self.active_slot.setToolTip("")
        self.setup_status.setText("Checking firmware and packages…")
        self._start_transfer(setup_check=True)

    def package_source(self):
        if self.guide and self.guide.archive:
            return f"Librarian will verify the ZoiB {ZOIB_VERSION} ZIP saved by Getting Started."
        return f"Librarian will download and verify ZoiB {ZOIB_VERSION} from GitHub."

    def _offer_install(self):
        info = self.device_info
        if zoib_packages.unavailable_reason(info) or self.connection.clock_running:
            return
        prompt = QMessageBox(self)
        prompt.setWindowTitle("Required Live Editor packages")
        prompt.setText(self.package_source())
        details = []
        if info.missing:
            details.append(f"Missing or inactive: {', '.join(info.missing)}.")
        if info.different:
            details.append(f"Reboot after updating: {', '.join(info.different)}.")
        if "ZBASE" in info.missing or "ZBASE" in info.different:
            details.append("If you use NAM or IR Room on the card, also check their versions "
                           "against this release. This installer leaves optional files alone.")
        details.append(
            f"Install on SD checks {', '.join(REQUIRED_PACKAGES)} in /ZOIB/. "
            "It adds missing files, backs up different files on this computer before replacing them, "
            "and verifies each write. Optional files stay untouched."
        )
        details.append(
            "Keep the card inserted, stay on the patch grid and leave power and MIDI connected. "
            "An interrupted write can leave an incomplete file."
        )
        save = prompt.addButton("Install on SD", QMessageBox.AcceptRole)
        temporary = None
        if info.missing and not info.different:
            temporary = prompt.addButton("Load Until Reboot", QMessageBox.ActionRole)
            details.append("Load Until Reboot activates missing packages in memory only.")
        prompt.setInformativeText("\n\n".join(details))
        prompt.setDefaultButton(prompt.addButton(QMessageBox.Cancel))
        prompt.exec()
        choice = prompt.clickedButton()
        if choice is None or choice not in (save, temporary):
            return
        self._start_install(info, choice is save)

    def _offer_extras(self):
        info = self.device_info
        if zoib_packages.extras_unavailable_reason(info) or self.connection.clock_running:
            return
        dialog = ExtrasDialog(self, info)
        if dialog.exec():
            self._start_install(info, dialog.persistent, dialog.selected, dialog.pedal.isChecked())
        dialog.deleteLater()

    def _start_install(self, info, persistent, extras=None, pedal_confirmed=False):
        if (self.device_info != info or not self.has_patch_connection or self.connection.clock_running
                or not self._ready_for_patch_transfer()):
            return
        archive = self.guide.archive if self.guide else None
        request = zoib_packages.PackageInstall(
            info, self.package_backups if persistent else None, archive, extras, pedal_confirmed
        )
        self._start_transfer("Preparing ZoiB packages…", install=request)

    def _show_device_info(self, info):
        self.device_info = info
        if info is None:
            return
        if not info.different:
            self.awaiting_reboot = False
        matches = info.known_build and info.runtime_checksum == RUNTIME_CHECKSUM
        build = f"matches {ZOIB_VERSION}" if matches else "unverified"
        self.firmware.setText(f"ZOIA {info.firmware} · ZoiB build {info.build_id[:8]} ({build})")
        self.firmware.setToolTip(f"Build ID: {info.build_id}\nRuntime checksum: {info.runtime_checksum:08x}")
        required = [name for name in REQUIRED_PACKAGES if name in info.packages]
        extras = sorted(info.packages.keys() - REQUIRED_PACKAGES.keys())
        for label, names in ((self.packages, required), (self.active_extras, extras)):
            active = "Active · " + ", ".join(names) if names else "None active"
            label.setText("Unavailable" if info.inventory_error else active)
            label.setToolTip("\n".join(package_detail(name, info.packages[name]) for name in names))

    def _show_setup_status(self, error):
        info = self.device_info
        messages = []
        if info is not None:
            if info.inventory_error:
                messages.append(info.inventory_error)
            if info.missing:
                files = ", ".join(name.lower() + ".zpk" for name in info.missing)
                messages.append(f"Missing or inactive: {files}.")
            if info.different:
                messages.append(f"Different from ZoiB {ZOIB_VERSION}: {', '.join(info.different)}.")
            if self.awaiting_reboot and info.different:
                messages.append("Updates verified on SD. Save your edits, reboot and click Check Again.")
            elif info.missing or info.different:
                messages.append(zoib_packages.unavailable_reason(info) or "Use Install Required to repair over MIDI.")
            elif info.known_build and not info.inventory_error and zoib_packages.unavailable_reason(info):
                messages.append(zoib_packages.unavailable_reason(info))
        if error:
            messages.append(error)
        elif info is not None and not info.missing:
            if info.known_build and not messages:
                messages.append(f"Ready. Required packages match ZoiB {ZOIB_VERSION}.")
            else:
                messages.append("Patch service responds. Full compatibility is unverified.")
        self.setup_status.setText(" ".join(messages))

    def refresh_active_slot(self):
        if (self.transfer is not None or not self.has_patch_connection
                or (self.device_info is not None and self.device_info.missing)):
            return
        self._start_transfer(slot_check=True)

    def _read_metrics(self):
        if self.has_patch_connection and not self.connection.clock_running and self._ready_for_patch_transfer():
            self._start_transfer("Reading package metrics…", live_request=read_metrics)

    def _ready_for_patch_transfer(self):
        if self.transfer is not None and self.transfer.slot_check:
            self._cancel_transfer()
        return self.transfer is None

    def read_from_zoia(self, *, origin=None):
        if not self._ready_for_patch_transfer():
            return
        if not self.has_patch_connection:
            self.status.setText("Connect both MIDI ports, then click Open in Editor.")
            return

        self._start_transfer("Reading the active patch and module catalog from ZOIA…", origin=origin)

    def send_to_zoia(self, upload, *, origin=None):
        if not self._ready_for_patch_transfer():
            return
        self.pending_upload = upload
        if not self.has_patch_connection:
            self.status.setText(f"Connect both MIDI ports, then click Send to ZOIA to send {upload.name}.")
            self._update_controls()
            return
        self._start_upload(origin=origin)

    def _start_upload(self, *, origin=None):
        if self.pending_upload is None or not self.has_patch_connection or not self._ready_for_patch_transfer():
            return
        upload, self.pending_upload = self.pending_upload, None
        self._start_transfer("Backing up the active patch from ZOIA…", upload, origin=origin)

    def edit_live(self, request, origin):
        if not self.has_patch_connection or not self._ready_for_patch_transfer():
            return False
        self._start_transfer("Checking ZOIA…", live_request=request, origin=origin)
        return True

    def _start_transfer(self, message=None, upload=None, *, slot_check=False, setup_check=False, origin=None,
                        install=None, live_request=None):
        # The worker owns the input until it finishes or disconnect joins it.
        self.timer.stop()
        self.transfer = PatchTransferWorker(
            self.connection, self, upload, slot_check=slot_check, setup_check=setup_check, install=install
        )
        self.transfer.live_request = live_request
        self.transfer.fast_meter = bool(slot_check and self.fast_meter)
        self.transfer.progress.connect(self._set_transfer_status)
        self.transfer.backup_ready.connect(self._confirm_upload)
        self.transfer.finished.connect(self._finish_transfer)
        self.transfer_origin = origin
        if message is not None:
            self._set_transfer_status(message)
        self._update_controls(clock_running=self.connection.clock_running)
        self.transfer.start()

    def _set_transfer_status(self, message):
        self.status.setText(message)
        origin = self.transfer_origin
        if origin is not None and isValid(origin) and origin.isVisible():
            origin.statusBar().showMessage(message.split("\n", 1)[0])

    def _confirm_upload(self, backup, slot):
        worker = self.sender()
        if worker is None or worker is not self.transfer:
            return
        self._set_transfer_status("The active patch is backed up. Waiting for confirmation.")
        prompt = QMessageBox(self.window())
        self.confirmation = prompt
        prompt.setWindowTitle("Send to ZOIA")
        prompt.setWindowModality(Qt.ApplicationModal)
        prompt.setIcon(QMessageBox.Warning)
        prompt.setTextFormat(Qt.PlainText)
        prompt.setText(f"Replace the live patch in slot {slot:03d} with “{worker.upload.name}”?")
        conflicts = module_conflicts(
            custom_function_ids(worker.upload.image), worker.upload.expected_catalog or {}
        )
        details = (
            f"Backup: {backup}\n\nThis replaces unsaved edits on ZOIA and resets Undo and DSP state. "
            "Use Save on the pedal to keep the sent patch. Stay on the patch grid until the send completes."
        )
        prompt.setInformativeText(f"{conflicts}\n\n{details}" if conflicts else details)
        replace = prompt.addButton("Replace Live Patch", QMessageBox.AcceptRole)
        cancel = prompt.addButton(QMessageBox.Cancel)
        prompt.setDefaultButton(cancel)
        prompt.setEscapeButton(cancel)
        prompt.finished.connect(
            lambda _result: self._finish_confirmation(prompt, worker, prompt.clickedButton() is replace)
        )
        prompt.show()

    def _finish_confirmation(self, prompt, worker, approved):
        self.confirmation = None
        prompt.deleteLater()
        if self.transfer is worker:
            if approved:
                self._set_transfer_status("Checking the active patch and sending to ZOIA…")
            worker.confirm(approved)

    def _finish_transfer(self):
        worker = self.sender()
        if worker is None or worker is not self.transfer:
            return
        self.transfer = None
        try:
            self.incoming_clock = IncomingClock()
            self.received_tempo.setText("Incoming clock: —")
            self.timer.start()
            self._update_controls(clock_running=self.connection.clock_running)
            self._show_transfer_result(worker)
            origin = self.transfer_origin
            if origin is not None and isValid(origin) and hasattr(origin, "editor_transfer_finished"):
                origin.editor_transfer_finished(worker)
        finally:
            self.transfer_origin = None
            worker.deleteLater()

    def _show_transfer_result(self, worker):
        if worker.live_request is read_metrics:
            if worker.error or not worker.live_result:
                self._set_transfer_status(worker.error or "No active packages or modules reported metrics.")
            else:
                self._set_transfer_status("Package metrics received.")
                MetricsDialog(self, worker.live_result).open()
            return
        if worker.live_request is not None:
            self._set_transfer_status(worker.error or "Live edit ready. Use Save on ZOIA to keep changes.")
            return
        if worker.install:
            if worker.install.extras is None:
                self.awaiting_reboot = not worker.error and bool(worker.install.device.different)
            message = f"Package installation stopped. {worker.error}" if worker.error else worker.install_result
            self._set_transfer_status(message)
            self.check_device()
            return
        if worker.setup_check or worker.slot_check:
            if worker.setup_check:
                self._show_device_info(worker.device_info)
                self._update_controls(clock_running=self.connection.clock_running)
            elif worker.slot is not None and self.recheck_on_reply:
                # The pedal may have rebooted or been replaced on the same ports.
                self.check_device()
                return
            # A busy reply while changing slots doesn't warrant another inventory.
            if not worker.device_busy:
                self.recheck_on_reply = worker.slot is None
            self.active_slot.setText("Unavailable" if worker.slot is None else f"{worker.slot:03d}")
            obs = worker.observation
            if worker.setup_check:
                self._set_meter_mode(isinstance(obs, ZoibMeter) if obs is not None else None)
            source = {1: "grid meter", 2: "last block"}.get(obs.dsp_source) if obs else None
            self.dsp.setText(f"DSP {obs.dsp_tenths / 10:.1f}% ({source})" if source else "DSP —")
            self._show_setup_status(worker.error)
            self.active_slot.setToolTip(self.setup_status.text() if worker.slot is None else "")
            return
        if worker.upload is not None:
            if worker.error is not None:
                backup = f"\nBackup: {worker.backup}" if worker.backup else ""
                self._set_transfer_status(f"Could not send to ZOIA. {worker.error}{backup}")
            elif worker.sent:
                self.active_slot.setText(f"{worker.slot:03d}")
                self.dsp.setText("DSP —")
                self.active_slot.setToolTip("")
                self._set_transfer_status(
                    f"Sent {worker.upload.name} to live slot {worker.slot:03d}. "
                    f"The patch is unsaved. Use Save on the pedal and confirm slot {worker.slot:03d} to keep it.\n"
                    f"Backup: {worker.backup}"
                )
            else:
                self._set_transfer_status(f"Send cancelled.\nBackup: {worker.backup}")
            return
        if worker.error is not None:
            self._set_transfer_status(f"Could not read from ZOIA. {worker.error}")
            return
        message = "Opened the active patch in the editor."
        if worker.patch.get("zoib_warning"):
            message += " " + worker.patch["zoib_warning"]
        elif "zoib_catalog" in worker.patch:
            message += f" Loaded custom modules: {len(worker.patch['zoib_catalog'])}."
        self._set_transfer_status(message)
        worker.patch["zoib_connection_id"] = self.connection_id
        self.patch_read.emit(worker.patch)

    def _send_starred(self):
        self._send_cc(self.star_channel.value(), self.cc.value(), self.value.value())

    def _send_bypass(self, value):
        self._send_cc(self.device_channel.value(), BYPASS_CC, value)

    def _send_cc(self, channel, controller, value):
        try:
            self.connection.send_cc(channel, controller, value)
        except Exception as error:
            self._disconnect(f"MIDI output failed: {error}")
            return
        self.log.appendPlainText(f"Sent  •  Ch {channel}  CC {controller}  =  {value}")

    def _start_clock(self):
        try:
            self.connection.start_clock(self.bpm.value())
        except Exception as error:
            self._disconnect(f"Could not start MIDI clock: {error}")
            return
        self._update_controls(clock_running=True)
        self.log.appendPlainText(f"Sent  •  Clock started at {self.bpm.value():g} BPM")

    def _stop_clock(self):
        try:
            self.connection.stop_clock()
        except Exception as error:
            self._disconnect(f"Could not stop MIDI clock: {error}")
            return
        self._update_controls()
        self.log.appendPlainText("Sent  •  Clock stopped")

    def _poll(self):
        if self.connection.clock_error is not None:
            self._disconnect(f"MIDI clock failed: {self.connection.clock_error}")
            return
        transport = {START: "Start", CONTINUE: "Continue", STOP: "Stop"}
        entries = []
        try:
            for message, delta in self.connection.receive():
                status = message[0]
                self.incoming_clock.feed(status, delta)
                if status & 0xF0 == 0xB0 and len(message) == 3:
                    channel = (status & 0x0F) + 1
                    entries.append(f"Received  •  Ch {channel}  CC {message[1]}  =  {message[2]}")
                elif status in transport:
                    entries.append(f"Received  •  Clock {transport[status]}")
        except Exception as error:
            self._disconnect(f"MIDI input failed: {error}")
            return
        if entries:
            self.log.appendPlainText("\n".join(entries))
        bpm = self.incoming_clock.bpm
        self.received_tempo.setText("Incoming clock: —" if bpm is None else f"Incoming clock: {bpm:.1f} BPM")

    def shutdown(self):
        self.pending_upload = None
        self._disconnect()
