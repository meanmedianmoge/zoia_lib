from contextlib import nullcontext
import ctypes as c
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from zoia_lib.backend import zoib, zoib_live as live


class TestIncrementalEdits(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.sdk = Mock()
        self.sdk.zoib_patch_graph.side_effect = self.graph
        self.sdk.zoib_patch_features.side_effect = self.features
        self.sdk.zoib_patch_connect_at.side_effect = self.connect
        self.sdk.zoib_patch_edit.side_effect = self.disconnect
        self.sdk.zoib_patch_set_at.return_value = 0
        self.state = (14, 123, 42)
        self.source = (1, 15, 7)
        self.target = (127, 41, 3)
        self.wires = []
        self.image = bytes(zoib.PATCH_SIZE)
        self.check = Mock()
        for name, replacement in (
            ("_patch_session", Mock(return_value=nullcontext((self.sdk, object(), self.check)))),
            ("_get_patch", Mock(return_value=self.image)),
            ("_patch_state", Mock(side_effect=lambda *_: self.state)),
        ):
            helper = patch.object(zoib, name, replacement)
            helper.start()
            self.addCleanup(helper.stop)
        self.patch = live.begin(None, Event(), state=self.state, directory=self.temp.name)

    def test_partial_preset_removes_only_acknowledged_insertions(self):
        modules = [live.PresetModule((0, key), 45, [], 0, []) for key in (0, 2)]
        added = replace(self.patch, nodes={**self.patch.nodes, (0, 0): (70, 45, bytes(8))})
        results = [live.ModuleResult(added, None), RuntimeError("no room"),
                   live.ModuleResult(self.patch, None)]
        with patch.object(live, "_module_edit", side_effect=results) as edit:
            with self.assertRaisesRegex(RuntimeError, "no room"):
                live.insert_preset(None, Event(), live=self.patch, modules=modules, cables=[])
        self.assertEqual([(call.args[3], call.args[4].operation) for call in edit.call_args_list],
                         [((0, 0), live.INSERT), ((0, 2), live.INSERT), ((0, 0), live.DELETE)])
        self.assertIs(edit.call_args.args[2], added)

    def test_partial_preset_cleanup_stops_on_revision_conflict(self):
        modules = [live.PresetModule((0, key), 45, [], 0, []) for key in (0, 2, 4)]
        nodes = self.patch.nodes.copy()
        writes = []

        def insert(handle, ptr):
            edit = c.cast(ptr, c.POINTER(live.Edit)).contents
            location = edit.first.address()[:2]
            writes.append((edit.operation, location, edit.revision))
            self.state = (14, self.state[1] + 1, 42)
            if location == (0, 4):
                # The reply was lost and another edit took over the last confirmed pad.
                nodes[0, 2] = (99, 56, bytes(8))
                raise RuntimeError("insert timed out")
            nodes[location] = (70 + len(writes), edit.code, bytes(8))
            return 0

        self.sdk.zoib_patch_edit.side_effect = insert
        with patch.object(live, "_graph", side_effect=lambda *_: (nodes.copy(), {}, {})), \
             patch.object(live, "_module_edit", wraps=live._module_edit) as edit:
            with self.assertRaises(RuntimeError) as caught:
                live.insert_preset(None, Event(), live=self.patch, modules=modules, cables=[])
        self.assertIn("insert timed out", str(caught.exception))
        self.assertIn("partially added modules", str(caught.exception))
        self.assertIn("Read From ZOIA", str(caught.exception))
        self.assertEqual(edit.call_count, 4)
        _, _, confirmed, location, cleanup = edit.call_args.args
        self.assertEqual((confirmed.state, location, cleanup.operation), ((14, 125, 42), (0, 2), live.DELETE))
        self.assertEqual(writes, [(live.INSERT, (0, 0), 123), (live.INSERT, (0, 2), 124),
                                  (live.INSERT, (0, 4), 125)])
        self.sdk.zoib_patch_put.assert_not_called()

    def features(self, handle, flags):
        c.cast(flags, c.POINTER(c.c_uint32))[0] = live.CONNECT_STRENGTH
        return 0

    def graph(self, handle, visit, ctx):
        nodes = (zoib.ZoibNode * 2)(
            zoib.ZoibNode(b"Mod", 55, 5, 1, 15, 1),
            zoib.ZoibNode(b"Filter", 56, 6, 127, 41, 1),
        )
        jacks = (zoib.ZoibJack * 2)(
            zoib.ZoibJack(b"Out", *self.source, 0, 0),
            zoib.ZoibJack(b"In", *self.target, 1, 0),
        )
        wires = (live.Wire * len(self.wires))(*self.wires)
        graph = zoib.ZoibGraph(self.state[1], 2, 2, len(wires), nodes, jacks, c.cast(wires, c.c_void_p))
        return visit(ctx, c.pointer(graph))

    def connect(self, handle, ptr, revision):
        wire = c.cast(ptr, c.POINTER(live.Wire)).contents
        self.assertEqual(wire.source.address(), self.source)
        self.assertEqual(wire.target.address(), self.target)
        self.assertEqual(revision, self.state[1])
        self.wires.append(live.Wire.from_buffer_copy(wire))
        self.state = (14, 222, 43)
        return 0

    def disconnect(self, handle, ptr):
        edit = c.cast(ptr, c.POINTER(live.Edit)).contents
        self.assertEqual(edit.revision, 222)
        self.assertEqual(edit.operation, 5)
        self.assertEqual(edit.first.address(), self.source)
        self.assertEqual(edit.second.address(), self.target)
        self.wires.clear()
        self.state = (14, 555, 44)
        return 0

    def edit(self, old, new, knob=False):
        self.patch = live.apply(None, Event(), live=self.patch, target=self.target,
                                source=None if knob else self.source, old=old, new=new)

    def test_backup_connect_gain_and_disconnect(self):
        self.assertEqual(self.patch.backup.read_bytes(), self.image)
        self.edit(None, 7234)
        self.assertEqual(zoib._patch_session.call_args.kwargs.get("attempts"), 1)
        self.assertEqual(self.patch.wires[self.source, self.target], 7234)
        self.edit(7234, 0)
        _, ptr, value, expected, revision = self.sdk.zoib_patch_set_at.call_args.args
        addr = c.cast(ptr, c.POINTER(live.Parameter)).contents
        self.assertEqual((addr.first.address(), addr.second.address(), addr.cable),
                         (self.source, self.target, 1))
        self.assertEqual((value, expected, revision), (0, 7234, 222))
        self.edit(0, None)
        self.assertEqual(self.patch.wires, {})
        self.sdk.zoib_patch_put.assert_not_called()
        self.assertEqual(len(list(Path(self.temp.name).glob("*.bin"))), 1)

    def test_insert_delete_use_revision_and_verified_readback(self):
        location = (0, 17)
        code = zoib.CUSTOM_TYPE | 39
        nodes = self.patch.nodes.copy()
        wires = {}

        def apply(handle, ptr):
            edit = c.cast(ptr, c.POINTER(live.Edit)).contents
            self.assertEqual(edit.revision, self.state[1])
            self.assertEqual(edit.first.address(), (*location, 0))
            if edit.operation == live.INSERT:
                self.assertEqual(edit.code, code)
                nodes[location] = (57, code, bytes(8))
            else:
                self.assertEqual(edit.operation, live.DELETE)
                self.assertEqual(edit.code, 0)
                del nodes[location]
                wires.clear()
            self.state = (14, self.state[1] + 1, 44)
            return 0

        self.sdk.zoib_patch_edit.side_effect = apply
        with patch.object(live, "_graph", side_effect=lambda *_: (nodes.copy(), {}, wires.copy())), \
             patch.object(zoib, "_editor_snapshot", side_effect=lambda *_: {"zoib_state": self.state}):
            added = live.edit_module(None, Event(), live=self.patch, location=location, code=code, insert=True)
            self.assertEqual(added.live.nodes[location][1], code)
            self.assertEqual(added.document["zoib_state"], self.state)
            wires[(*location, 0), self.target] = 9234
            connected = replace(added.live, wires=wires.copy())
            removed = live.edit_module(None, Event(), live=connected, location=location, code=code, insert=False)
            self.assertEqual(removed.live.nodes, self.patch.nodes)
            self.assertFalse(removed.live.wires)
        self.sdk.zoib_patch_put.assert_not_called()

    def test_module_timeout_does_not_replay_or_start_readback(self):
        self.sdk.zoib_patch_edit.side_effect = None
        self.sdk.zoib_patch_edit.return_value = zoib.TIMEOUT
        self.check.side_effect = RuntimeError("timeout")
        with patch.object(zoib, "_editor_snapshot") as snapshot:
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                live.edit_module(None, Event(), live=self.patch, location=(0, 17), code=5, insert=True)
            snapshot.assert_not_called()
        self.sdk.zoib_patch_edit.assert_called_once()
        self.assertEqual(zoib._patch_session.call_args.kwargs.get("attempts"), 1)

    def test_busy_capture_defers_without_replaying_edit(self):
        self.sdk.zoib_patch_edit.side_effect = None
        active = replace(self.patch, features=live.COLOR)
        data = {"zoib_state": self.state, "modules": [dict(color="Red", page=1, position=[15])]}
        with patch.object(zoib, "_editor_snapshot", side_effect=[zoib.DeviceBusy(), zoib.DeviceBusy(), data]):
            result = live.configure_module(None, Event(), live=active, location=(1, 15),
                                           code=5, options=(), color=3)
            self.assertIsNone(result.document)
            self.assertTrue(result.live.pending_colors)
            retry = live.refresh_modules(None, Event(), live=result.live)
            self.assertIsNone(retry.document)
            done = live.refresh_modules(None, Event(), live=retry.live)
            self.assertIs(done.document, data)
            self.assertFalse(done.live.pending_colors)
            self.state = (15, 123, 42)
            with self.assertRaisesRegex(RuntimeError, "changed"):
                live.refresh_modules(None, Event(), live=result.live)
        self.sdk.zoib_patch_edit.assert_called_once()

    def test_move_validates_new_ports_and_preserves_cables(self):
        def move(handle, ptr):
            edit = c.cast(ptr, c.POINTER(live.Edit)).contents
            self.assertEqual(edit.operation, live.MOVE)
            self.assertEqual(edit.first.address(), (1, 15, 0))
            self.assertEqual(edit.second.address(), (2, 8, 0))
            self.state = (14, 125, 43)
            return 0

        self.sdk.zoib_patch_edit.side_effect = move
        old = replace(self.patch, wires={(self.source, self.target): 8800})
        nodes, ports = old.nodes.copy(), old.ports.copy()
        nodes[2, 8] = nodes.pop((1, 15))
        ports[2, 8, 7] = ports.pop(self.source)
        wires = {((2, 8, 7), self.target): 8800}
        with patch.object(live, "_graph", return_value=(nodes, ports, wires)), \
             patch.object(zoib, "_editor_snapshot", return_value={"zoib_state": (14, 125, 43)}):
            result = live.move_module(None, Event(), live=old, location=(1, 15), destination=(2, 8), code=5)
        self.assertEqual(result.live.wires, wires)
        self.sdk.zoib_patch_edit.assert_called_once()
        self.sdk.zoib_patch_put.assert_not_called()

    def test_guard_module_location_and_unexpected_response(self):
        for location, code, insert in (((127, 41), 6, False), ((1, 15), 5, True), ((1, 15), 6, False)):
            with self.assertRaises(ValueError):
                live.edit_module(None, Event(), live=self.patch, location=location, code=code, insert=insert)
        self.sdk.zoib_patch_edit.assert_not_called()
        self.sdk.zoib_patch_edit.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "Unexpected modules"):
            live.edit_module(None, Event(), live=self.patch, location=(1, 15), code=5, insert=False)

    def test_configure_uses_native_mask_and_preserves_cables(self):
        def apply(handle, ptr):
            edit = c.cast(ptr, c.POINTER(live.Edit)).contents
            self.assertEqual(edit.operation, live.CONFIGURE)
            self.assertEqual(edit.revision, self.state[1])
            self.assertEqual(edit.first.address(), (1, 15, 0))
            self.assertEqual(edit.code, 0)
            self.assertEqual(edit.color, 3)
            self.assertEqual(edit.mask, 0b10001)
            self.assertEqual(bytes(edit.options), bytes([3, 0, 0, 0, 1, 0, 0, 0]))
            self.state = (14, 124, 43)
            return 0

        self.sdk.zoib_patch_edit.side_effect = apply
        active = replace(self.patch, features=live.COLOR, wires={(self.source, self.target): 8999})
        nodes = active.nodes.copy()
        nodes[1, 15] = (55, 5, bytes([3, 0, 0, 0, 1, 0, 0, 0]))
        data = {"zoib_state": (14, 124, 43), "modules": [dict(color="Red", page=1, position=[15])]}
        with patch.object(live, "_graph", return_value=(nodes, active.ports, active.wires)), \
             patch.object(zoib, "_editor_snapshot", return_value=data):
            result = live.configure_module(None, Event(), live=active, location=(1, 15), code=5,
                                           options=((0, 0, 3), (4, 0, 1)), color=3)
        self.assertEqual(result.live.nodes, nodes)
        self.assertEqual(result.live.wires, active.wires)
        self.sdk.zoib_patch_put.assert_not_called()

    def test_configure_rejects_wrong_option_unsupported_color_and_bad_readback(self):
        args = dict(live=self.patch, location=(1, 15), code=5)
        with self.assertRaisesRegex(ValueError, "differ"):
            live.configure_module(None, Event(), **args, options=((0, 1, 2),))
        with self.assertRaisesRegex(ValueError, "color"):
            live.configure_module(None, Event(), **args, options=(), color=3)
        self.sdk.zoib_patch_edit.assert_not_called()
        self.sdk.zoib_patch_edit.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "Unexpected modules"):
            live.configure_module(None, Event(), **args, options=((0, 0, 2),))

    def test_knob_uses_module_key_and_exact_previous_value(self):
        self.edit(12345, 65535, knob=True)
        _, ptr, value, expected, revision = self.sdk.zoib_patch_set_at.call_args.args
        addr = c.cast(ptr, c.POINTER(live.Parameter)).contents
        self.assertEqual((addr.first.address(), addr.cable), (self.target, 0))
        self.assertEqual((value, expected, revision), (65535, 12345, 123))

    def test_checked_set_chains_guards_without_extra_host_reads(self):
        self.patch = replace(self.patch, features=live.CHECKED_SET, wires={(self.source, self.target): 9000})

        def write(handle, pointer, value, expected, slot, revision, values, result):
            address = c.cast(pointer, c.POINTER(live.Parameter)).contents
            self.assertEqual((slot, revision, values), self.state)
            if address.cable:
                self.assertEqual((address.first.address(), address.second.address()), (self.source, self.target))
                self.assertEqual((expected, value, values), (9000, 8100, 43))
            else:
                self.assertEqual(address.first.address(), self.target)
                self.assertEqual((expected, value, values), (65535, 32, 42))
            self.state = (slot, revision, values + 1)
            c.cast(result, c.POINTER(c.c_uint32))[0] = self.state[2]
            return zoib.OK

        self.sdk.zoib_patch_checked_set.side_effect = write
        zoib._patch_state.reset_mock()
        self.edit(65535, 32, knob=True)
        self.edit(9000, 8100)
        self.assertEqual(self.patch.state, (14, 123, 44))
        self.assertEqual(self.patch.wires[self.source, self.target], 8100)
        self.assertFalse(zoib._patch_session.call_args.kwargs["ping"])
        zoib._patch_state.assert_not_called()
        self.sdk.zoib_patch_set_at.assert_not_called()

    def test_checked_set_error_does_not_resend_or_adopt_update(self):
        self.patch = replace(self.patch, features=live.CHECKED_SET)
        self.sdk.zoib_patch_checked_set.return_value = zoib.TIMEOUT
        self.check.side_effect = RuntimeError("timeout")
        with self.assertRaisesRegex(RuntimeError, "timeout"):
            self.edit(13, 45000, knob=True)
        self.assertEqual(self.patch.state, self.state)
        self.assertEqual(zoib._patch_session.call_args.kwargs.get("attempts"), 1)
        self.sdk.zoib_patch_checked_set.assert_called_once()
        self.sdk.zoib_patch_set_at.assert_not_called()

    def test_reject_stale_observations_before_writing(self):
        for self.state in [(15, 123, 42), (14, 124, 42), (14, 123, 43)]:
            with self.assertRaisesRegex(RuntimeError, "changed"):
                self.edit(None, 7600)
        self.sdk.zoib_patch_connect_at.assert_not_called()

    def test_feature_and_port_guards(self):
        self.patch = replace(self.patch, features=0)
        with self.assertRaisesRegex(RuntimeError, "specified strength"):
            self.edit(None, 10000)
        self.patch.ports[self.source] = "audio_out"
        with self.assertRaisesRegex(ValueError, "incompatible"):
            self.edit(None, 10000)
        self.sdk.zoib_patch_connect_at.assert_not_called()
        self.sdk.zoib_patch_edit.assert_not_called()

    def test_unexpected_result_is_not_adopted(self):
        self.sdk.zoib_patch_connect_at.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "differ"):
            self.edit(None, 10000)
        self.assertFalse(self.patch.wires)

    def test_cv_read_is_signed_and_separate_from_the_knob(self):
        def read(handle, port, revision, result):
            self.assertEqual(c.cast(port, c.POINTER(live.Port)).contents.address(), self.target)
            self.assertEqual(revision, self.state[1])
            c.cast(result, c.POINTER(live.CV))[0] = live.CV(-(1 << 30), 65535, 1)
            return 0

        self.sdk.zoib_patch_cv.side_effect = read
        patch = replace(self.patch, features=live.SAMPLE_CV)
        self.assertEqual(live.sample(None, Event(), live=patch, target=self.target), live.Reading(-.5, 1))
        self.sdk.zoib_patch_set_at.assert_not_called()
