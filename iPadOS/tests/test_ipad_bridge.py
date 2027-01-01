import json
from pathlib import Path
import struct
import unittest

from iPadOS.bridge.ipad_bridge import decode_patch


class IPadBridgeTests(unittest.TestCase):
    def test_sample_summary(self):
        original = (Path(__file__).resolve().parents[2] / "zoia_lib/tests" / 'sample_files/input_test.bin').read_bytes()
        details = json.loads(decode_patch(original))
        self.assertEqual(details['name'], 'UserPatch')
        self.assertEqual(len(details['modules']), 2)
        self.assertEqual(len(details['pages']), 2)
        self.assertEqual(details['connectionCount'], 1)
        self.assertIsInstance(details['modules'][0]['positions'], list)
        self.assertEqual(details['modules'][0]['number'], 0)
        self.assertIsInstance(details['modules'][0]['color'], str)
        self.assertIsInstance(details['modules'][0]['parameters'], dict)

    def test_wrong_file_sizes_are_rejected(self):
        for data in (b'', b'not a patch', bytes(32767), bytes(32769)):
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                decode_patch(data)

    def test_invalid_headers_are_rejected(self):
        for size in (0, 8, 8193, 0xFFFFFFFF):
            with self.subTest(size=size), self.assertRaises(ValueError):
                decode_patch(struct.pack('<I', size) + bytes(32764))

    def test_corrupt_structure_returns_readable_error(self):
        data = bytearray((Path(__file__).resolve().parents[2] / "zoia_lib/tests" / 'sample_files/input_test.bin').read_bytes())
        struct.pack_into('<I', data, 28, 0xFFFFFFFF)
        with self.assertRaisesRegex(ValueError, 'could not be decoded'):
            decode_patch(data)

    def test_negative_module_count_is_rejected(self):
        data = bytearray((Path(__file__).resolve().parents[2] / "zoia_lib/tests" / 'sample_files/input_test.bin').read_bytes())
        struct.pack_into('<i', data, 20, -1)
        with self.assertRaisesRegex(ValueError, 'invalid module count'):
            decode_patch(data)

    def test_demo_routing_and_roundtrip(self):
        from zoia_lib.backend.patch_binary import PatchBinary
        from zoia_lib.backend.patch_encode import PatchEncoder
        from iPadOS.tools.make_sample import demo
        original = (Path(__file__).resolve().parents[2] / "iPadOS/Resources/StereoPulse.bin").read_bytes()
        self.assertEqual(original, demo())
        details = json.loads(decode_patch(original))
        self.assertEqual(details["pages"], ["Audio", "Modulation"])
        routing = details["routing"]
        self.assertEqual(len(routing["cables"]), 5)
        self.assertEqual(routing["cables"][-1], {
            "source": {"module": 3, "jack": 3, "label": "output"},
            "target": {"module": 1, "jack": 2, "label": "level control"},
            "strengthRaw": 3725,
        })
        self.assertEqual([s["cc"] for s in routing["stars"]], [21, None])
        decoded = PatchBinary(initialize_library=False).parse_data(original)
        self.assertEqual(PatchEncoder(initialize_library=False).encode(decoded), original)

    def custom(self, options, knobs, cable=None):
        def words(*items):
            return struct.pack(f"<{len(items)}i", *items)
        body = bytes(16) + words(1, 14 + len(knobs), 250, 0, 0, 1, 4, len(knobs), 0)
        body += bytes(options) + words(*knobs) + bytes(16)
        body += (words(1, *cable) if cable else words(0)) + words(0, 0, 1)
        image = (words(1 + len(body) // 4) + body).ljust(32768, b"\0")
        return json.loads(decode_patch(image))["modules"][0]

    def test_transport_switch_and_poly_pitch_auto(self):
        for enabled, count in [(0, 3), (1, 7)]:
            module = self.custom([3, 1, 0, 0, enabled, 0, 0, 3], [13093, 65535, 0])
            self.assertEqual(module["type"], "Transport")
            self.assertEqual(module["positions"], list(range(4, 4 + count)))
        pitch = self.custom([0, 3, 0, 0, 0, 3, 0, 193], [])
        self.assertEqual(pitch["options"]["detection"], "Auto")

    def test_unmatched_custom_layout_stays_generic(self):
        for fid in (3, 255):
            module = self.custom([0] * 7 + [fid], [])
            self.assertEqual(module["type"], f"ZoiB Custom #{fid}")
            self.assertEqual(module["options"], {})

    def test_reject_unbounded_counts(self):
        from iPadOS.tools.make_sample import demo
        for offset in (12, 6 + 14 + 15 + 14 + 15 + 1 + 25):
            data = bytearray(demo())
            struct.pack_into("<i", data, offset * 4, 2147483647)
            with self.assertRaises(ValueError):
                decode_patch(data)

    def test_patchwork_juniper_demo(self):
        import zipfile
        from zoia_lib.backend.patch_binary import PatchBinary
        from zoia_lib.backend.patch_encode import PatchEncoder

        with zipfile.ZipFile(Path(__file__).resolve().parents[2] / "zoia_lib/tests" / "sample_files/sampleZIPBytes.bin") as archive:
            original = archive.read("000_zoia_Juniper.bin")
        details = json.loads(decode_patch(original))
        self.assertEqual(details["name"], "Juniper")
        self.assertEqual(len(details["modules"]), 75)
        self.assertEqual(len(details["pages"]), 11)
        self.assertEqual(len(details["routing"]["cables"]), 157)
        self.assertEqual(PatchEncoder(initialize_library=False).encode(PatchBinary(initialize_library=False).parse_data(original)), original)

    def test_reused_buffer_id_requires_evidence(self):
        options = [0] * 7 + [17]
        ambiguous = self.custom(options, [])
        self.assertEqual(ambiguous["type"], "ZoiB #17 · Buffer or I/Q")
        self.assertEqual(ambiguous["options"], {})
        self.assertEqual(self.custom(options, [], (0, 1, 0, 0, 9175))["type"], "I/Q")
        self.assertEqual(self.custom([0, 1, 0, 0, 0, 0, 0, 17], [])["type"], "Buffer")

    def test_optional_head_and_sync_lfo_controls(self):
        head = self.custom([0, 0, 7, 0, 0, 0, 0, 18], [12345, 23456, 34567])
        self.assertEqual(head["type"], "Head")
        self.assertEqual(list(head["parameters"].values()), [v / 65535 for v in (12345, 23456, 34567)])
        for phase, swing in ((0, 0), (0, 1), (1, 0), (1, 1)):
            lfo = self.custom([0] * 5 + [phase, swing, 4], [7919] * (phase + swing))
            self.assertEqual(lfo["type"], "Sync LFO")
            self.assertEqual(len(lfo["positions"]), 1 + phase + swing)
