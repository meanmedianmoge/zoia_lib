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
MAX_DOWNLOAD = 2 * 1024 * 1024  # The pinned ZIP is just under 1 MB.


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
    <p>Choose <b>Download and prepare</b> and pick a folder on your computer.
    Librarian verifies the ZIP. The <b>sdcard</b> folder contains the firmware,
    bootloader and six required Live Editor packages. <b>Show Extras</b> opens the
    separate <b>optional</b> folder. The original ZIP stays alongside both folders.
    MIDI installs read that ZIP directly and verify it again before use.</p>
    <p><a href="{release.PROJECT}/releases/tag/{release.VERSION}">Release notes and ZIP</a>
    &nbsp; · &nbsp; <a href="{DOCS}/README.md">ZoiB manual</a>
    &nbsp; · &nbsp; <a href="{LIBRARIAN}">Librarian setup</a></p>
    """


SD_CARD = f"""
<h2>Install from a FAT32 SD card</h2>
<p><b>Already running the matching ZoiB firmware?</b> Keep the firmware image off the card.
Try <b>Install Required…</b> over MIDI in step 3. For a manual update, follow the <a href="{DOCS}/packages/zbase.md#update-an-existing-zoib-installation">package update instructions</a>,
check the <a href="{DOCS}/packages/patchmid.md">patch services</a> in step 2 below and reboot.</p>
<p><b>1. Copy two items.</b> Click <b>Show SD files</b> or open the <b>sdcard</b> folder in the extracted ZIP.
Copy <b>{release.FIRMWARE}</b> and the entire <b>zoib</b> folder directly to the top
level of the card. Leave the ZIP and enclosing folder on your computer. Remove any
other firmware images from the card root first.</p>
<p><b>2. Check the files.</b> Inside <b>zoib/</b> you should see
<b>boot.zbx</b>, <b>zbase.zpk</b>, <b>monitor.zpk</b>,
<b>patch.zpk</b>, <b>patchmid.zpk</b>, <b>panel.zpk</b> and <b>sdmidi.zpk</b>.
The guide includes all six packages. If you unzipped the original release manually,
copy the last four packages from <b>extras/</b> into <b>zoib/</b>.</p>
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
package checksums. A different build may still work. <b>Active slot</b> shows a number
when the patch service responds.</p>
<p><b>Missing or different packages?</b> Click <b>Install Required…</b>.
<b>Install on SD</b> uses the verified release to repair the six required packages.
Librarian loads SdMidi if needed, backs up changed files on your computer and checks each write.
Keep the card inserted from boot, stay on the patch grid and leave power and MIDI connected.</p>
<p>Missing packages can start immediately. <b>Load Until Reboot</b> lets you try them
without writing to the card. For updates to active packages, save your edits, reboot
after verification and click <b>Check Again</b>.</p>
<p><b>Want more modules?</b> Choose <b>Install Extras…</b>. Check only the modules
you want. You can try inactive packages until reboot or save them to the card.
For Sync LFO, add Transport to drive it. NAM and IR Room require a ZOIA pedal
and separate model or impulse response files. After loading modules, reopen the active patch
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
To try a ZoiB module, double-click it under <b>Custom Modules</b>.
Edits stay on your computer until you send them.</p>
<p><b>Send.</b> Click <b>Send to ZOIA</b>. Librarian backs up the current patch in
<b>Editor/MIDI Backups</b>. Check the slot and backup path before clicking
<b>Replace Live Patch</b>. This replaces unsaved edits and resets Undo and DSP state.
Stay on the grid until the transfer finishes.</p>
<p><b>Listen and save.</b> Check the result on the device. Use <b>Save</b> on the device
and confirm the slot to keep the patch. If a send fails, check the device and keep
the backup before trying again.</p>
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
        self.back = QPushButton("Back", clicked=lambda: self.steps.setCurrentIndex(self.steps.currentIndex() - 1))
        self.next = QPushButton("Next", clicked=lambda: self.steps.setCurrentIndex(self.steps.currentIndex() + 1))
        close = QPushButton("Go to Live Editor", clicked=self.accept)
        buttons.addWidget(self.download)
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
        for button in (self.reveal, self.reveal_extras, self.reveal_download):
            button.setVisible(index < 2 and self.card_folder is not None and self.reply is None)
        self.back.setVisible(index > 0)
        self.next.setVisible(index < self.steps.count() - 1)
        self.status.setVisible(bool(self.status.text()) and (index < 2 or self.reply is not None))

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
            try:
                self.card_folder = release.prepare_release(bytes(reply.readAll()), self.destination)
            except (OSError, ValueError, BadZipFile, KeyError) as error:
                self.status.setText(f"Could not prepare the SD files. {error}")
            else:
                self.status.setText(
                    f"Verified {release.ARCHIVE}.zip in {self.card_folder.parent}\n"
                    "Copy the contents of sdcard to your card. Extra modules are in optional."
                )
                self.steps.setCurrentIndex(1)
        self._update_buttons(self.steps.currentIndex())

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
