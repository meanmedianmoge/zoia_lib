"""Getting started with the Live Editor on ZOIA and Euroburo."""

from html import escape
from pathlib import Path
import sys
from zipfile import BadZipFile

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QTabBar, QTextBrowser, QVBoxLayout,
)

from zoia_lib.backend import zoib, zoib_release as release


DOCS = f"{release.PROJECT}/blob/{release.VERSION}/doc"
LIBRARIAN = "https://github.com/meanmedianmoge/zoia_lib#live-editor-and-midi-test"
DOWNLOAD_LABEL = f"Download and prepare ZoiB {release.VERSION}…"
MAX_DOWNLOAD = 2 * 1024 * 1024


def computer_check():
    try:
        zoib.load_sdk()
    except (RuntimeError, OSError) as error:
        if getattr(sys, "frozen", False):
            return f"""
            <p><b>Computer setup needed.</b> {escape(str(error))}</p>
            <p>Install a fresh copy of Librarian for your computer.
            The Live Editor library comes with the app.</p>
            """
        return f"""
        <p><b>Source build.</b> {escape(str(error))}</p>
        <p>Build the included SDK with <b>python tools/build_libzoib.py</b> or set
        <b>ZOIB_LIBRARY</b> to a compatible library (ABI {zoib.ABI_VERSION}).</p>
        """
    return "<p><b>Computer ready.</b> Librarian loaded libzoib. No extra installation is needed.</p>"


def firmware_page():
    return f"""
    <h2>Get ZoiB {release.VERSION} for ZOIA or Euroburo</h2>
    <p>To read and send patches, install ZoiB on the device. Librarian includes the computer library.
    Already set up? Jump to <b>3. MIDI</b>. You can also use <b>MIDI Test</b> on stock firmware.</p>
    <p><b>Before installing</b> &nbsp; Back up your patches and SD card. ZoiB is unofficial
    firmware. Empress Effects does not support it. A failed installation may require paid repair.
    Read the <a href="{release.PROJECT}/tree/{release.VERSION}#disclaimer">risk notice</a>.</p>
    <p><b>What you’ll need</b> &nbsp; A FAT32 SD card, a card reader and a MIDI interface
    with both input and output.</p>
    {computer_check()}
    <p>Choose <b>Download and prepare</b> or <b>Open ZIP…</b> if you already have
    <b>{release.ARCHIVE}.zip</b>. Pick a folder on your computer.
    Librarian verifies the ZIP. The <b>sdcard</b> folder contains the firmware,
    bootloader and five required Live Editor packages. <b>Show Extras</b> opens the
    separate <b>optional</b> folder. The original ZIP stays alongside both folders.
    MIDI installs read that ZIP directly and verify it again before use.</p>
    <p><a href="{DOCS}/packages/plan.md">PLAN</a>, <a href="{DOCS}/packages/unity.md">UNITY</a>, <a href="{DOCS}/packages/powf.md">POWF</a> and <a href="{DOCS}/packages/sram.md">SRAM</a>
    are experimental. PLAN needs ZBase 2.6.2. Test PLAN and UNITY separately. For manual installation, choose <b>Show Download Folder</b> and open
    <b>extras/</b> in the original ZIP. Read the precautions before testing.</p>
    <p><a href="{release.PROJECT}/releases/tag/{release.VERSION}">Release notes and ZIP</a>
    &nbsp; · &nbsp; <a href="{DOCS}/README.md">ZoiB manual</a>
    &nbsp; · &nbsp; <a href="{LIBRARIAN}">Librarian setup</a></p>
    """


SD_CARD = f"""
<h2>Install from a FAT32 SD card</h2>
<p><b>Upgrading from 2.5.x?</b> ZPK v4 requires a new loader and matching packages.
Save edits, switch to a patch without custom modules, power off and back up the card.
Move old .zpk files out of /ZOIB/. Copy <b>boot.zbx and all five packages</b> from
the prepared sdcard/zoib/ folder together. Replace optional packages with v4 builds.
Keep patches, settings and assets. The 2.5.1 resident image is unchanged, so skip
the firmware file. Reboot and click <b>Check Again</b>.</p>
<p>Remove any standalone <b>patch.zpk</b> before rebooting. PatchMid includes live editing.</p>
<p><b>Already running a ZoiB 2.6.x loader?</b> Use <b>Install Required…</b>
over MIDI to update ZBase and PatchMid. Reboot and check the device before installing extras. See the <a href="{DOCS}/packages/zbase.md#update-an-existing-zoib-installation">package update instructions</a>.</p>
<p><b>1. First installation only. Copy two items.</b> Click <b>Show SD files</b> or open the <b>sdcard</b> folder in the extracted ZIP.
Copy <b>{release.FIRMWARE}</b> and the entire <b>zoib</b> folder directly to the top
level of the card. Leave the ZIP and enclosing folder on your computer. Remove any
other firmware images from the card root first.</p>
<p><b>2. Check the files.</b> Inside <b>zoib/</b> you should see
<b>boot.zbx</b>, <b>zbase.zpk</b>, <b>monitor.zpk</b>,
<b>patchmid.zpk</b>, <b>panel.zpk</b> and <b>sdmidi.zpk</b>.
The guide includes all five packages. If you unzipped the original release manually,
copy the last three packages from <b>extras/</b> into <b>zoib/</b>.</p>
<p><b>Optional modules.</b> Click <b>Show Extras</b> to see the separate module files.
Copy only selected .zpk files into <b>zoib/</b> or add them later over MIDI.
The <b>pedal-only</b> folder is for ZOIA pedals, excluding Euroburo.</p>
<p><b>3. Boot once.</b> Eject the card, insert it with the device off and power on.
Keep power connected and the card in place until the update finishes.</p>
<p><b>4. Check ZoiB.</b> Hold <b>Shift</b> and press an empty key in the middle of the
grid. The ZoiB picker should open. Press <b>Back</b>. Hide or remove only
<b>{release.FIRMWARE}</b> to avoid flashing again. Keep the card with
<b>zoib/</b> inserted for startup.</p>
"""

MIDI = """
<h2>Connect MIDI in both directions</h2>
<p>Connect a MIDI interface to your computer. Use the supplied Type A TRS adapters
if needed. The interface must pass SysEx messages for patch transfers.</p>
<table cellspacing="0" cellpadding="5">
<tr><td><b>Output to ZOIA</b></td><td>Interface OUT</td><td> → </td><td>ZOIA MIDI IN</td></tr>
<tr><td><b>Input from ZOIA</b></td><td>ZOIA MIDI OUT</td><td> → </td><td>Interface IN</td></tr>
</table>
<p><b>In Live Editor</b> select the interface’s input under <b>Input from ZOIA</b>
and its output under <b>Output to ZOIA</b>. Click <b>Connect</b>.
If a port is missing, close other MIDI apps, disconnect and click <b>Refresh Ports</b>.</p>
<p><b>Check ZoiB setup.</b> Leave ZOIA on the patch grid. Librarian checks the firmware
build and active packages when both ports connect. A match is based on the build ID and
package checksums. A different build may still work.</p>
<p><b>Read Slot and DSP</b> checks the pedal once. With compatible PatchMid,
<b>Quick refresh</b> reads the counters directly every 2.5 seconds while this tab
is visible and MIDI Test is closed. Older versions scan the patch for each reading,
so <b>Auto-refresh</b> starts off. Turn off polling if you hear clicks.
The DSP reading comes from the grid meter or the latest audio block and can
miss brief spikes. Librarian checks the current slot again before sending.</p>
<p><b>Missing or different packages?</b> Click <b>Install Required…</b>
to restore the release packages.
<b>Install on SD</b> uses the verified release to repair the five required packages.
Librarian loads SdMidi if needed, backs up changed files on your computer and checks each write.
Keep the card inserted from boot, stay on the patch grid and leave power and MIDI connected.</p>
<p>Missing packages can start immediately. <b>Load Until Reboot</b> lets you try them
without writing to the card. For updates to active packages, save your edits, reboot
after verification and click <b>Check Again</b>.</p>
<p><b>Want more modules?</b> Choose <b>Install Extras…</b>. Check only the modules
you want. You can try inactive packages until reboot or save them to the card.
Sync LFO and Sync Gate follow Transport. Enable Transport’s <b>outputs</b> option
to patch running, start, stop and reset to other modules.
On supported Sync LFO packages, enable <b>phase input</b> to shift timing or
<b>swing control</b> to reshape the wave. Both inputs start at center.
Swing leaves trigger timing unchanged.
After updating ZBase and rebooting, pair <b>Buffer</b> and <b>Head</b>
by choosing the same buffer ID. Sync mode follows Transport tempo. Choose
two or more heads to enable spread and gain shape.
Experimental <b>Poly Pitch</b> provides up to six pitch CVs with optional gates.</p>
<p>NAM and IR Room require a ZOIA pedal
and separate .ZNA or .ZIR files. Before updating IR Room, run
<code>zoib ir compile hall.wav HALL.ZIR</code> for each response and copy
the results to /ZOIB/ using the original filename stems.
After loading modules, reopen the active patch
to refresh <b>Custom Modules</b>.</p>
<p>If there’s no reply, check both cables and SysEx support. For missing Monitor,
a different bootloader or unavailable SD access, follow step 2.</p>
<p><b>Testing stock firmware?</b> Either port works alone in <b>MIDI Test</b>.
Match <b>Device MIDI channel</b> to <b>Midi Ch</b> and try <b>Bypass</b> or <b>Engage</b>.
Use <b>MIDI Monitor</b> to check incoming CC or clock messages.</p>
"""

FIRST_EDIT = f"""
<h2>Try your first live edit</h2>
<p><b>Read.</b> Load a familiar patch and stay on the patch grid.
Click <b>Open in Editor</b> in Live Editor. The new window holds a snapshot,
including unsaved changes. <b>Export Patch</b> saves a local copy.</p>
<p><b>Edit.</b> Select a module in <b>Patch Modules</b> and change a parameter.
To try a ZoiB module, look in <b>Available Modules</b> and double-click it under <b>Custom Modules</b>.
Edits stay on your computer until you send them.</p>
<p><b>Patch Editor.</b> Start in <b>Classic</b>. Select a module to edit its
<b>Parameters</b>, <b>Connections</b> or <b>Options</b>. These sections share a single scrolling pane. Open <b>Block</b> to trace audio and modulation.
Click an arrow to adjust or disconnect a cable. Use <b>Connections</b> to choose an output
and input, then click <b>Connect</b>. Switch to <b>Rack</b>
or <b>Pads</b> to patch visually. Pads shows a grid for each page.
Right-click a Rack title or occupied pad to copy a module. Right-click empty space to paste it. Drag a cell in Pads or a title in Rack to move a module between pages.
Hold the pointer near the top or bottom edge to scroll. Right-click an empty pad to choose the exact starting cell, or empty Rack space to use the first free position on that page. Click <b>Add Module…</b> on any Pads or Rack page to add a module with your saved defaults or choose a supermodule. In live mode, the final empty row creates a new page. In Async mode you can also manage page names and add or remove pages. Open <b>Routing</b> for <b>Matrix</b> and
<b>Tracker</b>. The <b>Modules</b> menu lets you add a module, edit options
or remove the selected module from any tab.
In Async mode, Undo brings back its cables too. With <b>Live edits (ZoiB)</b>
enabled, module changes go straight to the pedal and clear both undo histories.
Start on the grid. With the ZoiB 2.6.2 PatchMid service you can browse
patch and page lists while editing. Return to the grid to refresh module
defaults automatically and re-enable export. If you disconnect first,
use <b>Read From ZOIA</b> to get a complete copy.</p>
<p><b>Send.</b> Click <b>Send to ZOIA</b>. Librarian backs up the current patch in
<b>Editor/MIDI Backups</b>. Check the slot and backup path before clicking
<b>Replace Live Patch</b>. This replaces unsaved edits and resets Undo and DSP state.
Stay on the grid until the transfer finishes.</p>
<p><b>Listen and save.</b> Check the result on the device. Use <b>Save</b> on the device
and confirm the slot to keep the patch. If a send fails, check the device and keep
the backup before trying again.</p>
<p><b>Switching patches without the SD card.</b> Once loaded, Slope Filter stays in memory
across patch changes. Insert the card with <b>zoib/slope.zpk</b> before the next boot.
As on stock firmware, keep the card inserted when using <b>Sampler</b> so it can access
its samples. NAM and IR Room also need the card to load their files.</p>
<p><b>Seeing “unknown fn”?</b> Don’t save the patch. Restore the missing module file in
<b>zoib/</b>, then reboot with the card inserted or choose <b>Load modules from SD</b>
in the ZoiB picker. Reload the original patch on ZOIA and read it again in Librarian.</p>
<p><b>Seeing a different module? Mute monitoring.</b> {escape(release.MODULE_SIGNAL_WARNING)}
ZOIA can also retain audio-to-CV connections or drop a connection if an output is missing. Keep only the
intended package for that ID in <b>zoib/</b>, reboot and reload the original patch.
Check the wiring before turning monitoring back up.</p>
<p><a href="{DOCS}/packages/README.md">ZoiB module reference</a>
&nbsp; · &nbsp; <a href="{LIBRARIAN}">Live Editor and MIDI Test manual</a></p>
"""


class LiveEditorGuide(QDialog):
    """A reusable, non-modal guide that keeps its place while the user connects."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Getting Started with Live Editor")
        self.resize(680, 560)
        self.network = QNetworkAccessManager(self)
        self.reply = None
        self.card_folder = None

        layout = QVBoxLayout(self)
        self.steps = QTabBar()
        # Override the main window's wide fixed tab style.
        self.steps.setStyleSheet("QTabBar::tab { width: 110px; padding: 8px; }")
        for title in ("1. Firmware", "2. SD card", "3. MIDI", "4. First edit"):
            self.steps.addTab(title)
        layout.addWidget(self.steps)
        self.page = QTextBrowser(openExternalLinks=True)
        self.page.document().setDocumentMargin(20)
        layout.addWidget(self.page)
        self.status = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.status.hide()
        layout.addWidget(self.status)

        outputs = QHBoxLayout()
        layout.addLayout(outputs)
        self.reveal = QPushButton("Show SD files", clicked=lambda: self._reveal(self.card_folder))
        self.reveal_extras = QPushButton("Show Extras", clicked=lambda: self._reveal(self.card_folder.parent / "optional"))
        self.reveal_download = QPushButton("Show Download Folder", clicked=lambda: self._reveal(self.card_folder.parent))
        for button in (self.reveal, self.reveal_extras, self.reveal_download):
            outputs.addWidget(button)

        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.download = QPushButton(DOWNLOAD_LABEL, clicked=self._download)
        self.open_zip = QPushButton("Open ZIP…", clicked=self._open_zip)
        self.back = QPushButton("Back", clicked=lambda: self.steps.setCurrentIndex(self.steps.currentIndex() - 1))
        self.next = QPushButton("Next", clicked=lambda: self.steps.setCurrentIndex(self.steps.currentIndex() + 1))
        close = QPushButton("Go to Live Editor", clicked=self.accept)
        buttons.addWidget(self.download)
        buttons.addWidget(self.open_zip)
        buttons.addStretch()
        for button in (self.back, self.next, close):
            buttons.addWidget(button)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setMinimumWidth(button.sizeHint().width() + 16)
            button.setMinimumHeight(28)
        self.steps.currentChanged.connect(self._show_step)

    def showEvent(self, event):
        super().showEvent(event)
        self._show_step(self.steps.currentIndex())

    def _show_step(self, index):
        self.page.ensurePolished()
        link = "#92d4ff" if self.page.palette().base().color().lightness() < 128 else "#005caa"
        self.page.document().setDefaultStyleSheet(
            f"a {{ color: {link}; }} p {{ margin-bottom: 16px; }}"
        )
        self.page.setHtml(firmware_page() if index == 0 else (SD_CARD, MIDI, FIRST_EDIT)[index - 1])
        self._update_buttons(index)

    def _update_buttons(self, index):
        self.download.setVisible(index == 0 or self.reply is not None)
        self.open_zip.setVisible(index == 0 and self.reply is None)
        for button in (self.reveal, self.reveal_extras, self.reveal_download):
            button.setVisible(index < 2 and self.card_folder is not None and self.reply is None)
        self.back.setVisible(index > 0)
        self.next.setVisible(index < self.steps.count() - 1)
        self.status.setVisible(bool(self.status.text()) and (index < 2 or self.reply is not None))

    def _open_zip(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, f"Open {release.ARCHIVE}.zip", "", "ZIP files (*.zip)"
        )
        if not filename:
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder on your computer for ZoiB")
        if not folder:
            return
        try:
            with Path(filename).open("rb") as stream:
                data = stream.read(MAX_DOWNLOAD + 1)
        except OSError as error:
            self.status.setText(f"Could not open the ZIP. {error}")
        else:
            self._prepare(data, Path(folder))
        self._update_buttons(self.steps.currentIndex())

    def _download(self):
        if self.reply is not None:
            self._cancel_download()
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder on your computer for ZoiB")
        if not folder:
            return
        self.destination = Path(folder)
        self.status.setText("Downloading the ZoiB release from GitHub…")
        self.status.show()
        self.download.setText("Cancel download")
        request = QNetworkRequest(QUrl(release.DOWNLOAD_URL))
        request.setTransferTimeout(30000)
        self.reply = self.network.get(request)
        self._update_buttons(self.steps.currentIndex())
        self.reply.setReadBufferSize(MAX_DOWNLOAD + 1)
        self.reply.readyRead.connect(self._check_download_size)
        self.reply.finished.connect(self._download_finished)

    def _check_download_size(self):
        if self.reply.bytesAvailable() > MAX_DOWNLOAD:
            self._cancel_download("The download is larger than expected. Check the release link.")

    def _cancel_download(self, message="Download cancelled."):
        # A finished notification can already be queued when the user cancels.
        reply, self.reply = self.reply, None
        reply.readyRead.disconnect(self._check_download_size)
        reply.finished.disconnect(self._download_finished)
        reply.abort()
        reply.deleteLater()
        self.download.setText(DOWNLOAD_LABEL)
        self.status.setText(message)
        self._update_buttons(self.steps.currentIndex())

    def _download_finished(self):
        reply, self.reply = self.reply, None
        reply.deleteLater()
        self.download.setText(DOWNLOAD_LABEL)
        if reply.error() != QNetworkReply.NoError:
            self.status.setText(f"Download failed. {reply.errorString()} Try again or use the release link.")
        else:
            self._prepare(bytes(reply.readAll()), self.destination)
        self._update_buttons(self.steps.currentIndex())

    def _prepare(self, data, destination):
        try:
            self.card_folder = release.prepare_release(data, destination)
        except (OSError, ValueError, BadZipFile, KeyError) as error:
            self.status.setText(f"Could not prepare the SD files. {error}")
        else:
            self.status.setText(
                f"Verified {release.ARCHIVE}.zip in {self.card_folder.parent}\n"
                "Follow the SD card instructions below or use Install Required over MIDI."
            )
            self.steps.setCurrentIndex(1)

    @property
    def archive(self):
        if self.card_folder is None:
            return None
        path = self.card_folder.parent / f"{release.ARCHIVE}.zip"
        return path if path.is_file() else None

    def _reveal(self, folder):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.status.setText(f"Open this folder manually: {folder}")

    def done(self, result):
        if self.reply is not None:
            self._cancel_download()
        super().done(result)
