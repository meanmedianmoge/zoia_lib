import json
import os
from pathlib import Path
import shutil
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from zoia_lib.backend.patch_binary import PatchBinary
from zoia_lib.backend.patch_encode import PatchEncoder
from zoia_lib.backend.patch_save import PatchSave
from zoia_lib.backend.patch_export import PatchExport
from zoia_lib.interface.ZOIALibrarian_editor import PatchBuilderEditor, QInputDialog, QMessageBox

test_path = os.path.join(os.getcwd(), "zoia_lib", "tests")


class TestExporting(unittest.TestCase):
    """This class is responsible for testing the various patch
    exporting methods that are to be used by the application.

    Currently, the tests cover
    """

    def setUp(self):
        self.save = PatchSave()
        self.save.back_path = test_path
        self.export = PatchExport()
        self.export.back_path = test_path
        # Create a patch to export.
        sample_bytes = b"test"
        with open(os.path.join(test_path, "sample_files", "sampleJSON.json")) as f:
            sample_json = json.loads(f.read())
        self.save.save_to_backend((sample_bytes, sample_json))

    def tearDown(self):
        try:
            shutil.rmtree(os.path.join(test_path, "122661"))
        except FileNotFoundError:
            pass
        try:
            os.remove(os.path.join(test_path, "007_zoia_dream_mender.bin"))
        except FileNotFoundError:
            pass

    def test_export_to_sd_bin(self):
        """Attempts to export a patch that has been saved to
        the backend ZoiaLibraryApp directory to an SD card that has
        been inserted into the system.
        """

        # TODO Make this a lot more robust.
        self.export.export_patch_bin("122661", test_path, 7)

        self.assertTrue(
            "007_zoia_dream_mender.bin" in os.listdir(test_path),
            "Did not find a properly exported patch when it should"
            "have been created correctly.",
        )


class TestStockStateExport(unittest.TestCase):
    def setUp(self):
        schema = Path(__file__).parents[1] / "common" / "schemas" / "ModuleIndex.json"
        self.editor = SimpleNamespace(module_index=json.loads(schema.read_text()))

    def encode_module(self, module_id, config):
        module = PatchBuilderEditor._module_to_patch_format(self.editor, str(module_id), 0, 0, config)
        patch_data = {
            "name": "Stock module",
            "size": 0,
            "modules": [module],
            "connections": [],
            "pages": ["Page 1"],
            "starred": [],
            "meta": {"n_modules": 1, "n_connections": 0, "n_pages": 1, "n_starred": 0},
        }
        return PatchEncoder().encode(patch_data, terminate_names=True)

    def test_new_modules_encode_their_native_state_widths(self):
        module_ids_by_size = {
            1: (14, 15, 16, 21, 28, 44, 45, 58, 73, 97, 98),
            4: (10, 13, 59, 77, 86, 88, 89, 90, 91),
            8: (5, 29, 41, 43, 49, 69, 70, 71, 75, 84, 85, 107),
            12: (83, 106),
            28: (6,),
            32: (104,),
            64: (76,),
            168: (37,),
            524: (102,),
            572: (4,),
        }
        for size, module_ids in module_ids_by_size.items():
            for module_id in module_ids:
                with self.subTest(module_id=module_id):
                    image = self.encode_module(module_id, {"params": 0, "params_auto": False})
                    record_size, encoded_id, _, _, _, _, params, state_size = struct.unpack_from("<8I", image, 24)
                    self.assertEqual((encoded_id, params, state_size), (module_id, 0, size))
                    self.assertEqual(record_size, 14 + (size + 3) // 4)

    def test_sequencer_extension_uses_pages_and_tracks_and_sets_current_layout(self):
        for options, size in (({}, 572), ({"number_of_steps": 16, "number_of_pages": 1, "num_of_tracks": 2}, 584)):
            with self.subTest(options=options):
                image = self.encode_module(4, {
                    "options_binary": options,
                    "params": 0,
                    "params_auto": False,
                })
                self.assertEqual(struct.unpack_from("<I", image, 52)[0], size)
                state = image[64:64 + size]
                self.assertEqual(state[513], 1)
                self.assertEqual(struct.unpack_from("<8I", state, 516), tuple(range(1, 9)))
                self.assertEqual(state[556:564], b"\x01" * 8)
                self.assertEqual(state[572:], bytes(size - 572))

    def test_nonzero_defaults(self):
        for module_id, options, expected in (
            (13, {}, b"\xff" * 4),
            (86, {}, struct.pack("<I", 8192)),
            (6, {"str": 1, "initial_delay": 1}, struct.pack("<7I", 1, 1, 0, 1, 0, 0, 0)),
            (76, {"channels": 1, "panning": 1}, struct.pack("<8I", 1, 1, 1, 0, 0, 0, 0, 0) * 2),
            (102, {}, bytes(256) + struct.pack("<3I", 3, 3, 3) + bytes(256)),
            (104, {"num_channels": 2}, struct.pack("<8I", 1, 1, 1, 0, 0, 0, 0, 0)),
            (106, {}, struct.pack("<3I", 49500, 1, 1)),
        ):
            with self.subTest(module_id=module_id):
                image = self.encode_module(module_id, {
                    "options_binary": options,
                    "params": 0,
                    "params_auto": False,
                })
                self.assertEqual(image[64:64 + len(expected)], expected)

    def test_imported_state_keeps_original_width_and_padding(self):
        for module_id, declared_size, state in ((14, 1, b"\x01\0\0\0"), (106, 8, b"abcdefgh")):
            with self.subTest(imported_module=module_id):
                image = self.encode_module(module_id, {
                    "saved_data": list(state),
                    "size_of_saveable_data": declared_size,
                    "params": 0,
                    "params_auto": False,
                })
                self.assertEqual(struct.unpack_from("<I", image, 52)[0], declared_size)
                self.assertEqual(image[64:64 + len(state)], state)

    def test_tap_to_cv_serializes_the_tap_input_before_the_range_controls(self):
        options = {"range": "on", "output": "linear"}
        blocks = PatchBinary()._calc_blocks({"mod_idx": 85, "version": 0, "options": options})
        image = self.encode_module(85, {
            "options": options,
            "options_binary": {"range": 1},
            "blocks": blocks,
            "parameters": {"tap_input": 0, "min_time": 0.5, "max_time": 1},
            "params_auto": True,
        })
        self.assertEqual(struct.unpack_from("<I", image, 48)[0], 3)
        self.assertEqual(struct.unpack_from("<3I", image, 64), (0, 32768, 65535))

    def test_adsr_omits_sustain_hold_when_sustain_and_release_are_off(self):
        schema = self.editor.module_index["6"]
        options = {name: values[0] for name, values in schema["options"].items()}
        options.update(str="off", hold_sustain_release="on")
        blocks = PatchBinary()._calc_blocks({"mod_idx": 6, "version": 1, "options": options})
        self.assertEqual(list(blocks), ["gate_input", "attack", "decay", "cv_output"])

    def test_tap_lfo_initializes_missing_state_and_preserves_existing_state(self):
        existing_state = [1, 0, 0, 0, 232, 18, 206, 63]
        for saved_data, declared_size, expected in (
            ([], 0, [0] * 8),
            (existing_state, 8, existing_state),
            (existing_state, 0, existing_state),
        ):
            with self.subTest(saved_data=saved_data, declared_size=declared_size):
                config = {
                    "options": {"input": "tap"},
                    "options_binary": {"input": 1},
                    "parameters": {"tap_control": 0.0},
                    "params": 1,
                    "params_auto": False,
                    "saved_data": saved_data,
                    "size_of_saveable_data": declared_size,
                }
                encoded = self.encode_module(5, config)
                decoded = PatchBinary().parse_data(encoded)
                lfo = decoded["modules"][0]
                self.assertEqual(decoded["connections"], [])
                self.assertEqual(lfo["options"]["input"], "tap")
                self.assertEqual(lfo["size"], 17)
                self.assertEqual(lfo["size_of_saveable_data"], 8)
                self.assertEqual(lfo["saved_data"], expected)


class TestCustomModuleExport(unittest.TestCase):
    def test_custom_modules_round_trip_through_editor(self):
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
        image = bytearray(struct.pack("<I16sI", 0, b"Custom test", 3))
        for index, function_id in enumerate((0, 255, 0)):
            image.extend(struct.pack(
                "<8I8B2I16s", 16, 250, 0, 0, 1, index * 5, 2, 0,
                1, 2, 3, 4, 5, 6, index, function_id, 12345, 65535,
                b"My FX" if index == 1 else b"",
            ))
        image.extend(struct.pack("<6I", 1, 0, 7, 1, 3, 9876))
        image.extend(struct.pack("<I16sIHH3I", 1, b"Page 1", 1, 1, 3 + 128 * 11, 1, 2, 3))
        struct.pack_into("<I", image, 0, len(image) // 4)
        image = image.ljust(32768, b"\x00")

        patch_data = PatchBinary().parse_data(image)
        editor = PatchBuilderEditor(patch_dict=patch_data, from_device=True)
        self.addCleanup(editor.close)
        self.assertEqual(editor.selected_list.count(), 3)
        self.assertEqual(editor.selected_list.item(1).text(), "My FX [ZoiB Custom #255]")
        self.assertEqual(editor.selected_list.item(2).text(), "ZoiB Custom #0")
        editor.selected_list.setCurrentRow(1)
        self.assertFalse(editor.param_controls)
        self.assertEqual(patch_data["modules"][0]["blocks"]["out_7"]["position"], 7)
        rebuilt = editor._build_patch_dict()
        self.assertEqual(PatchEncoder().encode(rebuilt, terminate_names=True), image)
        editor._init_new_patch_defaults()
        editor._on_modules_about_to_move(None, 3, 3, None, 0)
        editor._on_modules_moved(None, 3, 3, None, 0)
        mixed = PatchEncoder().encode(editor._build_patch_dict(), terminate_names=True)
        parsed = PatchBinary().parse_data(mixed)
        self.assertEqual([m["mod_idx"] for m in parsed["modules"]], [1, 250, 250, 250, 2])
        self.assertEqual(parsed["connections"][0]["source"], "1.7")
        self.assertEqual(parsed["connections"][0]["destination"], "2.3")
        self.assertEqual(parsed["starred"], [{"module": 2, "block": 3, "midi_cc": 10}])
        self.assertEqual(parsed["modules"][2]["parameters_raw"], [12345, 65535])


class TestDevicePatchExport(unittest.TestCase):
    def test_device_patch_exports_as_new_library_entry(self):
        sample = Path(__file__).with_name("sample_files") / "input_test.bin"
        patch_dict = PatchBinary().parse_data(sample.read_bytes())
        device_name = patch_dict["name"]
        patch_dict["meta"]["cpu"] = 0
        editor = SimpleNamespace(
            from_device=True,
            patch_dict=patch_dict,
            patch_id=None,
            patch_save=Mock(),
            _build_patch_dict=Mock(return_value=patch_dict),
            _find_backend_patch_by_title=Mock(),
            _notify_close_refresh=Mock(),
            close=Mock(),
        )
        editor.patch_save._generate_patch_id.return_value = "new-patch"

        with (
            patch.object(QInputDialog, "getText", return_value=("Device copy", True)) as title,
            patch.object(QMessageBox, "information"),
        ):
            PatchBuilderEditor.export_patch(editor)

        self.assertEqual(title.call_args.kwargs["text"], device_name)
        editor._find_backend_patch_by_title.assert_not_called()
        editor.patch_save.save_to_backend.assert_called_once()
        image, metadata = editor.patch_save.save_to_backend.call_args.args[0]
        self.assertEqual(len(image), 32768)
        self.assertEqual(metadata["id"], "new-patch")
        self.assertEqual(metadata["title"], "Device copy")
