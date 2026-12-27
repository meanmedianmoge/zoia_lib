import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from zoia_lib.backend import zoib


class TestBundledSDK(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        name = {"darwin": "libzoib.dylib", "win32": "libzoib.dll"}.get(sys.platform, "libzoib.so")
        self.library = root / "lib" / name
        self.library.parent.mkdir()
        self.override = root / name
        self.sdk = Mock()
        self.sdk.zoib_abi_version.return_value = zoib.ABI_VERSION
        self.loader = Mock(return_value=self.sdk)
        for context in (
            patch.object(zoib, "__file__", str(root / "zoib.py")),
            patch.object(sys, "frozen", True, create=True),
            patch.dict(os.environ, ZOIB_LIBRARY=str(self.override)),
            patch.object(zoib.c, "CDLL", self.loader),
        ):
            context.start()
            self.addCleanup(context.stop)

    def test_packaged_app_uses_its_own_library(self):
        self.library.touch()
        self.assertIs(zoib.load_sdk(), self.sdk)
        self.loader.assert_called_once_with(str(self.library))

    def test_missing_bundle_does_not_load_external_library(self):
        with self.assertRaisesRegex(RuntimeError, "Bundled .* missing"):
            zoib.load_sdk()
        self.loader.assert_not_called()

    def test_source_build_can_override_local_library(self):
        self.library.touch()
        with patch.object(sys, "frozen", False):
            zoib.load_sdk()
        self.loader.assert_called_once_with(str(self.override.resolve()))

    def test_host_abi_mismatch_stops_before_midi(self):
        self.library.touch()
        self.sdk.zoib_abi_version.return_value = zoib.ABI_VERSION + 1
        with self.assertRaisesRegex(RuntimeError, "require ABI"):
            zoib.read_active_slot(Mock(), Event())
        self.sdk.zoib_create.assert_not_called()

    def test_wire_mismatch_points_to_packages(self):
        self.library.touch()
        self.sdk.zoib_create.return_value = zoib.OK
        self.sdk.zoib_ping.return_value = zoib.BAD_VERSION
        with self.assertRaisesRegex(RuntimeError, "MIDI protocol.*PatchMid"):
            zoib.read_active_slot(Mock(), Event())
        self.sdk.zoib_patch_create.assert_not_called()
        self.sdk.zoib_destroy.assert_called_once()
