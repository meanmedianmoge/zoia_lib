"""Revision-checked incremental edits on the active ZoiB patch (ABI 5)."""

import ctypes as c
from dataclasses import dataclass, replace
from pathlib import Path

from zoia_lib.backend import zoib
from zoia_lib.backend.patch_binary import PatchBinary

COLOR = 1
CONNECT_STRENGTH = 2
SAMPLE_CV = 4
CHECKED_SET = 16
INSERT = 0
DELETE = 1
MOVE = 2
CONFIGURE = 3
DISCONNECT = 5
Address = tuple[int, int, int]  # page, module's first key, native jack number


class Port(c.Structure):
    _fields_ = [("page", c.c_uint8), ("key", c.c_uint8), ("jack", c.c_uint8)]

    def address(self):
        return self.page, self.key, self.jack


class Parameter(c.Structure):
    _fields_ = [("first", Port), ("second", Port), ("cable", c.c_uint8)]


class Wire(c.Structure):
    _fields_ = [("source", Port), ("target", Port), ("strength", c.c_uint16)]


class Edit(c.Structure):
    _fields_ = [
        ("revision", c.c_uint32), ("operation", c.c_int), ("first", Port), ("second", Port),
        ("code", c.c_uint16), ("mask", c.c_uint8), ("options", c.c_uint8 * 8), ("color", c.c_uint8),
    ]


class CV(c.Structure):
    _fields_ = [("signal", c.c_int32), ("knob", c.c_uint16), ("input", c.c_uint8)]


@dataclass(frozen=True)
class Reading:
    signal: float
    base: float


@dataclass(frozen=True)
class LivePatch:
    state: tuple[int, int, int]
    nodes: dict
    ports: dict
    wires: dict
    features: int
    backup: Path
    pending_colors: tuple = ()


@dataclass(frozen=True)
class ModuleResult:
    live: LivePatch
    document: dict | None


def _bind(sdk):
    for name, args in (
        ("zoib_patch_features", (c.POINTER(c.c_uint32),)),
        ("zoib_patch_set_at", (c.POINTER(Parameter), c.c_uint16, c.c_uint16, c.c_uint32)),
        ("zoib_patch_connect_at", (c.POINTER(Wire), c.c_uint32)),
        ("zoib_patch_edit", (c.POINTER(Edit),)),
        ("zoib_patch_cv", (c.POINTER(Port), c.c_uint32, c.POINTER(CV))),
    ):
        function = getattr(sdk, name)
        function.argtypes = (c.c_void_p, *args)
        function.restype = c.c_int


def _require_state(session, expected):
    if zoib._patch_state(*session) != expected:
        raise RuntimeError("The patch or its values changed on ZOIA. Use Read From ZOIA again.")


def _graph(session, state, custom=None):
    sdk, patch, check = session
    nodes, ports, wires = {}, {}, {}
    revision = None

    @zoib.GraphVisitor
    def visit(_context, pointer):
        nonlocal revision
        graph = pointer.contents
        revision = graph.revision
        if custom is not None:
            zoib._copy_custom_jacks(graph, custom)
        for node in graph.nodes[:graph.node_count]:
            nodes[node.page, node.key] = (node.id, node.code, bytes(node.options))
        for jack in graph.jacks[:graph.jack_count]:
            ports[jack.page, jack.key, jack.jack] = (
                ("audio" if jack.audio else "cv") + ("_in" if jack.input else "_out")
            )
        array = c.cast(graph.wires, c.POINTER(Wire))
        for wire in array[:graph.wire_count]:
            wires[wire.source.address(), wire.target.address()] = wire.strength
        return zoib.OK

    check(sdk.zoib_patch_graph(patch, visit, None), "Reading live connections")
    if revision != state[1]:
        raise RuntimeError("The active patch changed while checking its connections.")
    _require_state(session, state)
    return nodes, ports, wires


def begin(connection, cancelled, *, state, directory):
    """Check the document's original snapshot and save a native recovery copy."""
    with zoib._patch_session(connection, cancelled) as session:
        sdk, patch, check = session
        _bind(sdk)
        _require_state(session, state)
        features = c.c_uint32()
        check(sdk.zoib_patch_features(patch, c.byref(features)), "Checking live edit support")
        if not hasattr(sdk, "zoib_patch_checked_set"):
            features.value &= ~CHECKED_SET
        image = zoib._get_patch(*session)
        nodes, ports, wires = _graph(session, state)
        backup = zoib._save_backup(image, directory, state[0])
        return LivePatch(state, nodes, ports, wires, features.value, backup)


def edit_module(connection, cancelled, *, live, location, code, insert):
    """Apply one module edit, then read back native order, defaults and saved state."""
    page, key = location
    if not (0 <= page < 64 and 0 <= key < 40 and 0 <= code < 512):
        raise ValueError("Live module edits require a grid location and valid module type.")
    current = live.nodes.get(location)
    if (insert and current) or (not insert and (not current or current[1] != code)):
        raise ValueError("The module location does not match the active patch.")
    edit = Edit(live.state[1], INSERT if insert else DELETE, Port(page, key, 0))
    if insert:
        edit.code = code
    return _module_edit(connection, cancelled, live, location, edit)


def move_module(connection, cancelled, *, live, location, destination, code):
    current = live.nodes.get(location)
    if (not current or current[1] != code or destination in live.nodes or
            any(not (0 <= page < 64 and 0 <= key < 40) for page, key in (location, destination))):
        raise ValueError("The move does not match the active patch.")
    edit = Edit(live.state[1], MOVE, Port(*location, 0), Port(*destination, 0))
    return _module_edit(connection, cancelled, live, location, edit)


def configure_module(connection, cancelled, *, live, location, code, options, color=0):
    """Options are (menu index, expected old byte, requested byte) triples."""
    page, key = location
    current = live.nodes.get(location)
    if not current or current[1] != code or not (0 <= page < 64 and 0 <= key < 40):
        raise ValueError("The module location does not match the active patch.")
    if color and (not live.features & COLOR or not 1 <= color <= 15):
        raise ValueError("This device cannot apply the requested module color.")
    edit = Edit(live.state[1], CONFIGURE, Port(page, key, 0))
    edit.color = color
    for slot, old, value in options:
        if (not 0 <= slot < 8 or not 0 <= value <= 255 or current[2][slot] != old
                or (code >= zoib.CUSTOM_TYPE and slot == 7)):
            raise ValueError("The module options differ from the active patch.")
        edit.mask |= 1 << slot
        edit.options[slot] = value
    if not edit.mask and not color:
        raise ValueError("No module options changed.")
    return _module_edit(connection, cancelled, live, location, edit)


@dataclass(frozen=True)
class PresetModule:
    location: tuple[int, int]
    code: int
    options: list
    color: int
    knobs: list


def insert_preset(connection, cancelled, *, live, modules, cables):
    """Apply only new modules and their internal wiring, with one native readback."""
    current = live
    added = []
    try:
        for module in modules:
            location = module.location
            if location in current.nodes:
                raise ValueError("The selected position is occupied on ZOIA.")
            edit = Edit(current.state[1], INSERT, Port(*location, 0))
            edit.code = module.code
            edit.color = module.color
            for slot, value in module.options:
                edit.mask |= 1 << slot
                edit.options[slot] = value
            current = _module_edit(connection, cancelled, current, location, edit, defer=True).live
            added.append(module)
            if any(current.nodes[location][2][slot] != value for slot, value in module.options):
                raise RuntimeError("ZOIA did not apply the saved options.")
            for jack, value in module.knobs:
                target = (*location, jack)
                old = round(sample(connection, cancelled, live=current, target=target).base * 65535)
                if old != value:
                    current = apply(connection, cancelled, live=current, source=None,
                                    target=target, old=old, new=value)
        for source, target, strength in cables:
            current = apply(connection, cancelled, live=current, source=source, target=target,
                            old=None, new=strength)
        return refresh_modules(connection, cancelled, live=current)
    except (RuntimeError, ValueError) as error:
        # Each delete still requires the exact slot, revision and values we last confirmed.
        for module in reversed(added):
            try:
                edit = Edit(current.state[1], DELETE, Port(*module.location, 0))
                current = _module_edit(connection, cancelled, current, module.location, edit, defer=True).live
            except (RuntimeError, ValueError) as cleanup:
                raise RuntimeError(f"{error} Check the pedal for partially added modules. {cleanup}") from error
        raise


def _module_edit(connection, cancelled, live, location, edit, *, defer=False):
    labels = {INSERT: "Adding module", DELETE: "Removing module",
              MOVE: "Moving module", CONFIGURE: "Changing module options"}
    with zoib._patch_session(connection, cancelled, attempts=1) as session:
        sdk, patch, check = session
        _bind(sdk)
        _require_state(session, live.state)
        check(sdk.zoib_patch_edit(patch, c.byref(edit)), labels[edit.operation])
        updated = zoib._patch_state(*session)
        if updated[0] != live.state[0]:
            raise RuntimeError("ZOIA changed slots during the module edit.")
        custom = {}
        nodes, ports, wires = _graph(session, updated, custom)
        expected = live.nodes.copy()
        remaining = live.wires
        colors = dict(live.pending_colors)
        if edit.operation == MOVE:
            destination = edit.second.address()[:2]
            expected[destination] = expected.pop(location)
            if location in colors:
                colors[destination] = colors.pop(location)

            def moved(port):
                return (*destination, port[2]) if port[:2] == location else port

            remaining = {(moved(a), moved(b)): raw for (a, b), raw in live.wires.items()}
            if ports != {moved(port): kind for port, kind in live.ports.items()}:
                raise RuntimeError("Unexpected patch points after moving the module.")
        elif edit.operation == INSERT:
            if location not in nodes or nodes[location][1] != edit.code:
                raise RuntimeError("ZOIA did not add the requested module.")
            expected[location] = nodes[location]
        elif edit.operation == DELETE:
            del expected[location]
            remaining = {pair: value for pair, value in live.wires.items()
                         if all(port[:2] != location for port in pair)}
        else:
            identity, code, original = expected[location]
            values = bytes(edit.options[i] if edit.mask & (1 << i) else v for i, v in enumerate(original))
            expected[location] = identity, code, values
        if nodes != expected or wires != remaining:
            raise RuntimeError("Unexpected modules or connections after the edit.")

        if edit.operation == DELETE:
            colors.pop(location, None)
        elif edit.color:
            colors[location] = edit.color
        current = replace(live, state=updated, nodes=nodes, ports=ports, wires=wires,
                          pending_colors=tuple(colors.items()))
        if defer:
            return ModuleResult(current, None)
        return _readback(session, cancelled, current, custom)


def refresh_modules(connection, cancelled, *, live):
    """Retry only the native snapshot, using the latest acknowledged edits."""
    with zoib._patch_session(connection, cancelled, ping=False) as session:
        try:
            _require_state(session, live.state)
        except zoib.DeviceBusy:
            if cancelled.is_set():
                raise
            return ModuleResult(live, None)
        return _readback(session, cancelled, live)


def _readback(session, cancelled, live, custom=None):
    try:
        document = zoib._editor_snapshot(session, cancelled, live.state, custom)
    except zoib.DeviceBusy:
        # PATCH allows graph edits in menus but only serializes on the grid.
        if cancelled.is_set():
            raise
        return ModuleResult(live, None)
    if document.get("zoib_state") != live.state:
        raise RuntimeError(document.get("zoib_warning") or "Could not verify the updated patch.")
    for location, color in live.pending_colors:
        if not any("panel_key" not in m and (m["page"], m["position"][0]) == location
                   and m["color"] == PatchBinary._get_color_name(color) for m in document["modules"]):
            raise RuntimeError("ZOIA did not apply the requested color.")
    return ModuleResult(replace(live, pending_colors=()), document)


def sample(connection, cancelled, *, live, target: Address):
    if not live.features & SAMPLE_CV or live.ports.get(target) != "cv_in":
        raise ValueError("This input does not support live CV readings.")
    with zoib._patch_session(connection, cancelled) as session:
        sdk, patch, check = session
        _bind(sdk)
        _require_state(session, live.state)
        result = CV()
        check(sdk.zoib_patch_cv(patch, c.byref(Port(*target)), live.state[1], c.byref(result)),
              "Reading incoming CV")
        if not result.input:
            raise RuntimeError("Expected a CV input.")
        return Reading(result.signal / (1 << 31), result.knob / 65535)


def apply(connection, cancelled, *, live, target: Address, source: Address | None, old, new):
    """None source selects a knob. None old/new adds/removes a cable."""
    kind = live.ports.get(target)
    if source is None:
        if kind != "cv_in" or any(v is None or not 0 <= v <= 65535 for v in (old, new)):
            raise ValueError("Unknown live parameter or invalid knob value.")
    else:
        if kind not in ("audio_in", "cv_in") or live.ports.get(source) != kind.replace("_in", "_out"):
            raise ValueError("The live ports are missing or have incompatible signal types.")
        if live.wires.get((source, target)) != old or old == new:
            raise ValueError("The live connection does not match the editor.")
        if new is not None and not 0 <= new <= 11200:
            raise ValueError("Connection gain is outside the ZoiB range.")
    setting = old is not None and new is not None
    compact = setting and bool(live.features & CHECKED_SET)
    with zoib._patch_session(connection, cancelled, attempts=1, ping=not compact) as session:
        sdk, patch, check = session
        _bind(sdk)
        slot, revision, _ = live.state
        wires = live.wires.copy()
        if setting:
            address = (Parameter(Port(*source), Port(*target), 1) if source is not None
                       else Parameter(Port(*target), Port(), 0))
            if compact:
                write = sdk.zoib_patch_checked_set
                write.argtypes = (c.c_void_p, c.POINTER(Parameter), c.c_uint16, c.c_uint16,
                                  c.c_uint32, c.c_uint32, c.c_uint32, c.POINTER(c.c_uint32))
                values = c.c_uint32()
                check(write(patch, c.byref(address), new, old, *live.state, c.byref(values)),
                      "Setting value")
                if source is not None:
                    wires[source, target] = new
                return replace(live, state=(slot, revision, values.value), wires=wires)
        _require_state(session, live.state)
        if old is None:
            if not live.features & CONNECT_STRENGTH:
                raise RuntimeError("This PatchMid version cannot connect at a specified strength.")
            wire = Wire(Port(*source), Port(*target), new)
            check(sdk.zoib_patch_connect_at(patch, c.byref(wire), revision), "Connecting ports")
        elif new is None:
            edit = Edit(revision, DISCONNECT, Port(*source), Port(*target))
            check(sdk.zoib_patch_edit(patch, c.byref(edit)), "Disconnecting ports")
        else:
            check(sdk.zoib_patch_set_at(patch, c.byref(address), new, old, revision), "Setting value")
        if source is not None:
            if new is None:
                del wires[source, target]
            else:
                wires[source, target] = new
        updated = zoib._patch_state(*session)
        if updated[0] != slot:
            raise RuntimeError("ZOIA changed slots during the edit.")
        if old is None or new is None:
            # A new graph revision is only usable after checking the actual change.
            if _graph(session, updated) != (live.nodes, live.ports, wires):
                raise RuntimeError("The resulting connections differ from the requested edit.")
        elif updated[1] != revision:
            raise RuntimeError("The patch changed during the edit.")
        return replace(live, state=updated, wires=wires)
