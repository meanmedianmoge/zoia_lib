from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QFileDialog

from zoia_lib.backend import zoib, zoib_packages, zoib_release as release
from zoia_lib.interface.ZOIALibrarian_midi import LiveEditorTab
from zoia_lib.tests.zoib_fixtures import module_package


def sample_package(name):
    for fid, package in release.MODULE_PACKAGES.items():
        if name == package:
            return bytes(module_package(name.encode(), fid))
    return (name.lower() + ".zpk").encode()


def sample_zip():
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name in release.SD_FILES:
            archive.writestr(f"{release.ARCHIVE}/sdcard/{name}", name)
        for name in release.PACKAGES:
            archive.writestr(release.package_path(name), sample_package(name))
        archive.writestr(f"{release.ARCHIVE}/extras/other.zpk", b"unknown")
    return buffer.getvalue()


class TestRelease(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = sample_zip()
        checksum = patch.object(release, "RELEASE_SHA256", sha256(self.data).hexdigest())
        checksum.start()
        self.addCleanup(checksum.stop)

    def test_two_preparations_leave_existing_files_alone(self):
        first = release.prepare_release(self.data, self.root)
        (first / release.FIRMWARE).write_bytes(b"existing")
        second = release.prepare_release(self.data, self.root)
        self.assertEqual((first / release.FIRMWARE).read_bytes(), b"existing")
        self.assertEqual((second.parent / f"{release.ARCHIVE}.zip").read_bytes(), self.data)
        self.assertEqual(
            {p.relative_to(second).as_posix() for p in second.rglob("*") if p.is_file()},
            {*release.SD_FILES, "zoib/monitor.zpk", "zoib/zbase.zpk", "zoib/patchmid.zpk",
             "zoib/panel.zpk", "zoib/sdmidi.zpk"},
        )
        optional = second.parent / "optional"
        self.assertEqual(
            {p.relative_to(optional).as_posix() for p in optional.rglob("*.zpk")},
            {"modules/repitch.zpk", "modules/sync_lfo.zpk", "modules/transprt.zpk", "modules/slope.zpk",
             "modules/iq.zpk", "modules/syncgate.zpk", "modules/pitchcv.zpk",
             "modules/buffer.zpk", "modules/head.zpk",
             "pedal-only/nam.zpk", "pedal-only/conv.zpk"},
        )
        self.assertEqual((second / "zoib/patchmid.zpk").read_bytes(), b"patchmid.zpk")

    def test_swapped_fids_block_preparation_and_midi_install(self):
        archive = self.root / "test.zip"
        archive.write_bytes(self.data)
        with patch.dict(release.MODULE_PACKAGES, {192: "PITCHCV", 193: "SLOPE"}):
            with self.assertRaisesRegex(ValueError, "expected function ID"):
                release.prepare_release(self.data, self.root)
            with self.assertRaisesRegex(ValueError, "expected function ID"):
                zoib_packages._release_files(archive, ["SLOPE"])
        self.assertEqual(list(self.root.iterdir()), [archive])

    def test_duplicate_package_assignment_is_rejected(self):
        with patch.dict(release.MODULE_PACKAGES, {194: "SLOPE"}):
            with self.assertRaisesRegex(ValueError, "duplicate"):
                release.prepare_release(self.data, self.root)

    def test_corrupt_release_writes_nothing(self):
        with self.assertRaisesRegex(ValueError, "checksum"):
            release.prepare_release(self.data + b"changed", self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_disk_error_removes_partial_folder(self):
        with patch.object(Path, "write_bytes", side_effect=[1, OSError("disk full")]):
            with self.assertRaisesRegex(OSError, "disk full"):
                release.prepare_release(self.data, self.root)
        self.assertEqual(list(self.root.iterdir()), [])


class TestLiveGuide(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
        self.tab = LiveEditorTab(None)
        with patch.object(zoib, "load_sdk", side_effect=RuntimeError("Missing <SDK>")):
            self.tab.show_guide()
        self.guide = self.tab.guide
        self.addCleanup(self.tab.close)
        self.addCleanup(self.guide.close)

    def test_guide_filenames_and_controls_follow_app_font(self):
        self.guide.steps.setCurrentIndex(1)
        for family, size in (("Verdana", 10), ("Arial", 13)):
            self.tab.set_app_font(QFont(family, size))
            filename = self.guide.page.document().find("patchmid.zpk")
            self.assertFalse(filename.isNull())
            for font in (self.tab.input_port.font(), self.guide.steps.font(),
                         self.guide.page.font(), filename.charFormat().font()):
                self.assertEqual((font.family(), font.pointSize()), (family, size))

    def test_missing_library_and_navigation_without_midi(self):
        self.assertIn("Missing <SDK>", self.guide.page.toPlainText())
        self.assertIn("build_libzoib.py", self.guide.page.toPlainText())
        self.guide.next.click()
        self.assertIn("patchmid.zpk", self.guide.page.toPlainText())
        self.guide.next.click()
        self.assertIn("Output to ZOIA", self.guide.page.toPlainText())
        finished = QSignalSpy(self.tab.guide_finished)
        self.guide.accept()
        self.assertEqual(finished.count(), 1)
        self.tab.show_guide()
        self.assertEqual(self.guide.steps.currentIndex(), 2)
        self.guide.next.click()
        self.assertIn("Replace Live Patch", self.guide.page.toPlainText())
        self.assertFalse(self.tab.has_patch_connection)

    def test_closing_cancels_download_without_writing(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "test.zip"
            source.write_bytes(sample_zip())
            with (
                patch.object(QFileDialog, "getExistingDirectory", return_value=directory),
                patch.object(release, "DOWNLOAD_URL", QUrl.fromLocalFile(str(source)).toString()),
            ):
                self.guide.download.click()
                self.guide.reject()
                self.app.processEvents()
                self.assertIsNone(self.guide.reply)
                self.assertIn("cancelled", self.guide.status.text())
                self.assertEqual(list(Path(directory).iterdir()), [source])

    def test_open_zip_checks_local_release_and_makes_it_available_for_midi(self):
        data = sample_zip()
        with TemporaryDirectory() as directory:
            source = Path(directory) / f"{release.ARCHIVE}.zip"
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")),
                patch.object(QFileDialog, "getExistingDirectory", return_value=directory),
                patch.object(release, "RELEASE_SHA256", sha256(data).hexdigest()),
                patch.object(zoib_packages.requests, "get", side_effect=AssertionError("network access")),
            ):
                source.write_bytes(b"wrong release")
                self.guide.open_zip.click()
                self.assertIn("checksum", self.guide.status.text())
                self.assertIsNone(self.guide.archive)
                source.write_bytes(data)
                self.guide.open_zip.click()
                self.assertEqual(self.guide.steps.currentIndex(), 1)
                self.assertFalse(self.guide.open_zip.isVisible())
                self.assertIn("Getting Started", self.tab.package_source())
                _, packages = zoib_packages._release_files(self.guide.archive, ["ZBASE", "PATCHMID", "SYNCGATE"])
                self.assertEqual(packages, {"ZBASE": b"zbase.zpk", "PATCHMID": b"patchmid.zpk", "SYNCGATE": sample_package("SYNCGATE")})

    def test_download_with_local_reply_verifies_before_advancing(self):
        data = sample_zip()
        with TemporaryDirectory() as directory:
            source = Path(directory) / "test.zip"
            url = QUrl.fromLocalFile(str(source)).toString()
            with (
                patch.object(QFileDialog, "getExistingDirectory", return_value=directory),
                patch.object(release, "DOWNLOAD_URL", url),
                patch.object(release, "RELEASE_SHA256", sha256(data).hexdigest()),
            ):
                source.write_bytes(b"wrong release")
                self.guide.download.click()
                self.assertTrue(QSignalSpy(self.guide.reply.finished).wait(2000))
                self.assertIn("checksum", self.guide.status.text())
                self.assertIsNone(self.guide.card_folder)
                self.assertEqual(self.guide.steps.currentIndex(), 0)
                source.write_bytes(data)
                self.guide.download.click()
                self.assertTrue(QSignalSpy(self.guide.reply.finished).wait(2000))
                self.assertTrue((self.guide.card_folder / release.FIRMWARE).is_file())
                self.assertTrue(self.guide.reveal.isVisible())
                self.assertEqual(self.guide.steps.currentIndex(), 1)

                self.assertTrue(self.guide.reveal_extras.isVisible())
                self.assertTrue(self.guide.reveal_download.isVisible())
                root = self.guide.card_folder.parent
                with patch.object(QDesktopServices, "openUrl", return_value=True) as opened:
                    for button, target in ((self.guide.reveal, root / "sdcard"),
                                           (self.guide.reveal_extras, root / "optional"),
                                           (self.guide.reveal_download, root)):
                        button.click()
                        self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), target)

    def test_both_installers_use_verified_zip_even_if_loose_files_change(self):
        data = sample_zip()
        with TemporaryDirectory() as folder, patch.object(release, "RELEASE_SHA256", sha256(data).hexdigest()):
            self.guide.card_folder = release.prepare_release(data, Path(folder))
            (self.guide.card_folder / "zoib/panel.zpk").write_bytes(b"modified")
            (self.guide.card_folder.parent / "optional/modules/slope.zpk").unlink()
            self.assertIn("Getting Started", self.tab.package_source())
            with patch.object(zoib_packages.requests, "get") as get:
                for names in (release.REQUIRED_PACKAGES, release.EXTRAS):
                    _, files = zoib_packages._release_files(self.guide.archive, names)
                    self.assertEqual(files, {name: sample_package(name) for name in names})
                get.assert_not_called()
            self.guide.archive.unlink()
            self.assertIsNone(self.guide.archive)
            self.assertIn("GitHub", self.tab.package_source())
