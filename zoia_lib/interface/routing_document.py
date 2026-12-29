"""Routing data shared by the editor views and PatchBuilderEditor."""

from copy import deepcopy
from dataclasses import dataclass, replace
from functools import partial
from itertools import count

from zoia_lib.backend import zoib, zoib_live
from zoia_lib.backend.patch_binary import ZOIB_MODULE_ID
from zoia_lib.interface.routing_options import COLORS, OptionChange, fields, settings


@dataclass(frozen=True)
class Point:
    key: str
    module: int
    name: str
    label: str
    kind: str
    address: zoib_live.Address
    cell: int

    @property
    def signal(self):
        return self.kind.split("_")[0]


@dataclass(frozen=True)
class Change:
    source: str | None
    target: str
    old: int | None
    new: int | None
    row: int

    @property
    def key(self):
        return self.source, self.target

    def inverse(self):
        return Change(self.source, self.target, self.new, self.old, self.row)


@dataclass(frozen=True)
class ModuleChange:
    insert: bool
    index: int
    identity: int
    module: tuple[str, dict]
    cables: tuple = ()
    extra: tuple = ()
    preset: bool = False

    def inverse(self):
        return replace(self, insert=not self.insert)

    @property
    def location(self):
        config = self.module[1]
        return config.get("page", 0), min(config["position"])


def gain(raw):
    return f"{(raw - 10000) / 100:.2f} dB"


class RoutingDocument:
    """Keys are file module.jack pairs. A missing source denotes the base knob."""

    def __init__(self, editor):
        self.editor = editor
        self.reset()

    def reset(self):
        # File indices move on deletion. Keep stable identities for review and undo.
        self.ids = list(range(len(self.editor.selected_modules)))
        self._next_id = count(len(self.ids))
        self._rebuild()
        self.mark_synced()
        self.undo = []
        self.redo = []

    def _rebuild(self):
        editor = self.editor
        self.pages = editor._build_patch_dict()["pages"]
        self.points = {}
        self.values = {}
        self.labels = {}
        self.inputs = []
        self.outputs = []
        self.ambiguous = set()
        self.settings = {}
        for i, (mod_id, config) in enumerate(editor.selected_modules):
            self._module(i, mod_id, config)
            self.settings[self.ids[i]] = settings(editor, mod_id, config)
        # Zebu's single-jack panel modules can appear anywhere in file order.
        fixed = (p for p in self.points.values() if p.address[0] == 127 and 44 <= p.address[1] <= 58)
        self.zebu = {p.module: p for p in sorted(fixed, key=lambda p: p.address)}
        for wire in editor.connections:
            pair = wire["source"], wire["destination"]
            if pair in self.values:
                self.ambiguous.add(pair)
            self.values[pair] = wire.get("strength_raw", round(wire.get("strength", 100) * 100))

    def panel_name(self, number):
        return self.editor._module_display_name(*self.editor.selected_modules[number]).removeprefix("Euro ")

    def mark_synced(self):
        self.baseline = self.values.copy()
        self.original_ids = self.ids.copy()
        self.original_labels = self.labels.copy()
        self.original_settings = self.settings
        self.original_modules = deepcopy(self.editor.selected_modules)
        self.original_wires = [dict(w) for w in self.editor.connections]

    @property
    def dirty(self):
        return (self.ids != self.original_ids or self.values != self.baseline
                or self.settings != self.original_settings)

    def discard(self):
        self.ids = self.original_ids.copy()
        self.editor.selected_modules[:] = deepcopy(self.original_modules)
        self.editor.connections[:] = [dict(w) for w in self.original_wires]
        self._rebuild()
        self.undo.clear()
        self.redo.clear()

    def add_module(self, mod_id, page, live=False, *, position=None, copied_config=None):
        editor = self.editor
        if not 0 <= page < 64:
            raise ValueError("Choose a page between 1 and 64.")
        group = mod_id.startswith("super:")
        if group:
            entry = editor.supermodules[int(mod_id.split(":")[1])]
            entries = entry.get("modules", [])
            if not entries:
                raise ValueError("This supermodule has no modules.")
        elif copied_config is not None:
            entries = [{"mod_id": mod_id, "config": copied_config}]
        else:
            entries = [{"mod_id": mod_id, "config": editor._new_module_config(mod_id)}]

        occupied = editor._occupied_positions_exact(page)
        cursor = 0 if position is None else position
        modules = []
        stock = (editor.patch_dict or {}).get("zoib_stock_types") if live else None
        for item in entries:
            mid = str(item.get("mod_id"))
            config = deepcopy(item.get("config", {}))
            if mid not in editor.module_index or "panel_key" in config:
                raise ValueError("This selection contains an unavailable module.")
            if mid.startswith("zoib:"):
                if int(mid.split(":")[1]) not in editor.zoib_layouts:
                    raise ValueError("The saved custom module layout is unavailable.")
            elif stock is not None and int(mid) not in stock:
                raise ValueError("This module is unavailable on the connected device.")
            elif copied_config is None and (group or mid in editor.module_overrides):
                # Match Classic's option-dependent block and parameter counts before placement.
                editor._update_stock_config(mid, config)
            if copied_config is not None:
                # A duplicate has a new identity and no external cables or MIDI assignments.
                config.pop("number", None)
                config.pop("starred_params", None)
                config.pop("starred_cc", None)
                config.update(connections=[], starred=[])
                if live:
                    config.update(name="", saved_data=[], size_of_saveable_data=0)
            config.pop("position", None)
            size = editor._module_span_length(config, mid)
            if position is not None and not modules:
                if not 0 <= position <= 40 - size or not occupied.isdisjoint(range(position, position + size)):
                    raise ValueError("This module won't fit at the selected cell.")
                start = position
            else:
                start = next((k for k in range(cursor, 41 - size)
                              if occupied.isdisjoint(range(k, k + size))), None)
            if start is None:
                if position is not None:
                    raise ValueError("The supermodule won't fit from the selected cell.")
                raise ValueError("No room on this page. Choose a different page.")
            occupied.update(range(start, start + size))
            if position is not None:
                cursor = start + size
            config.update(page=page, position=[start])
            modules.append((mid, config))

        index = len(self.ids)
        cables = []
        if group:
            editor._resolve_inserted_supermodule_cc_conflicts(index, len(modules),
                                                             editor.selected_modules + modules)
            for saved in entry.get("connections", []):
                wire = deepcopy(saved)
                for key, prefix in (("source", "source"), ("destination", "dest")):
                    number, jack = map(int, wire[key].split("."))
                    if not 0 <= number < len(modules):
                        raise ValueError("Invalid supermodule cable.")
                    wire[key] = f"{index + number}.{jack}"
                    wire[prefix + "_raw"] = index + number
                    wire[prefix + "_block_raw"] = jack
                cables.append((len(editor.connections) + len(cables), wire))
        extra = tuple((next(self._next_id), module) for module in modules[1:])
        return ModuleChange(True, index, next(self._next_id), modules[0], tuple(cables), extra,
                            copied_config is not None or group or mod_id in editor.module_overrides)

    def _preset_request(self, live, change):
        editor = self.editor
        modules = [change.module] + [m for _, m in change.extra]
        plans = []
        for mid, cfg in modules:
            if cfg.get("starred_params") or cfg.get("saved_data") or cfg.get("name"):
                raise ValueError("Use Async for saved names, starred controls or module data.")
            custom = mid.startswith("zoib:")
            code = zoib.CUSTOM_TYPE | int(mid.split(":")[1]) if custom else int(mid)
            counts = (editor.patch_dict or {}).get("zoib_option_counts")
            options = []
            for slot, (name, choices, value) in enumerate(fields(editor, mid, cfg)):
                menu = (0, 2, 3, 4, 5, 1)[slot] if mid == "4" else slot
                if not custom and counts is not None:
                    sizes = counts.get(code, ())
                    if menu >= len(sizes) or sizes[menu] != len(choices):
                        raise ValueError(f"ZOIA does not advertise a matching {name} option.")
                if menu >= 8 or not 0 <= value < len(choices):
                    raise ValueError(f"Unsupported option {name}.")
                options.append((menu, value))
            color = COLORS.index(cfg["color"]) + 1 if cfg.get("color") else 0
            if color and not live.features & zoib_live.COLOR:
                raise ValueError("ZoiB cannot apply saved colors.")
            knobs = []
            if custom:
                names = editor._custom_param_names(cfg)
                values = dict(zip(names, cfg["parameters_raw"]))
            else:
                values = {name: round(value * 65535) for name, value in cfg.get("parameters", {}).items()}
            for name, meta in editor._module_blocks(mid, cfg).items():
                if meta.get("isParam") and name in values:
                    jack = meta.get("position")
                    if not isinstance(jack, int) or not 0 <= values[name] <= 65535:
                        raise ValueError("Unsupported saved knob. Use Async.")
                    knobs.append((jack, values[name]))
            if knobs and not live.features & zoib_live.SAMPLE_CV:
                raise ValueError("ZoiB cannot check saved knob values.")
            location = cfg["page"], cfg["position"][0]
            plans.append(zoib_live.PresetModule(location, code, options, color, knobs))

        def address(key):
            number, jack = map(int, key.split("."))
            return (*plans[number - change.index].location, jack)

        cables = []
        for _, wire in change.cables:
            raw = wire.get("strength_raw", round(wire.get("strength", 100) * 100))
            if not live.features & zoib_live.CONNECT_STRENGTH or not 0 <= raw <= 11200:
                raise ValueError("Cannot restore this cable strength live. Use Async.")
            cables.append((address(wire["source"]), address(wire["destination"]), raw))
        return partial(zoib_live.insert_preset, live=live, modules=plans, cables=cables)

    def remove_module(self, index):
        prefix = f"{index}."
        cables = tuple((i, dict(w)) for i, w in enumerate(self.editor.connections)
                       if w["source"].startswith(prefix) or w["destination"].startswith(prefix))
        return ModuleChange(False, index, self.ids[index],
                            deepcopy(self.editor.selected_modules[index]), cables)

    def _apply_module(self, change):
        editor = self.editor
        index = change.index
        members = ((change.identity, change.module),) + change.extra
        if change.insert:
            editor._shift_connections(index, len(members))
            for offset, (identity, module) in enumerate(members):
                self.ids.insert(index + offset, identity)
                editor.selected_modules.insert(index + offset, deepcopy(module))
            for row, wire in change.cables:
                editor.connections.insert(row, dict(wire))
        else:
            for _ in members:
                self.ids.pop(index)
                editor.selected_modules.pop(index)
                editor._shift_connections(index, -1)
        self._rebuild()

    def _module(self, i, mod_id, config):
        editor = self.editor
        page, start = config.get("page", 0), editor._module_start_position(config)
        if "panel_key" in config:
            page, start = 127, config["panel_key"]
        where = "Panel" if page == 127 else f"P{page + 1}"
        self.labels[i] = f"{where}  #{i}  {editor._module_display_name(mod_id, config)}"
        custom = config.get("mod_idx") == ZOIB_MODULE_ID
        if custom and not config.get("zoib_jacks") and config["function_id"] not in editor.zoib_layouts:
            return
        blocks = editor._module_blocks(mod_id, config)
        # Some saved sequencers predate the two key-input jacks. Only
        # infer the old numbering when the patch itself uses those outputs.
        legacy_tracks = False
        if mod_id == "4" and config.get("options", {}).get("key_input") == "off":
            used = {int(w["source"].split(".")[1]) for w in editor.connections
                    if w["source"].startswith(f"{i}.")}
            count = config["options"].get("num_of_tracks", 0)
            legacy_tracks = bool(used & {34, 35}) and used.issubset(range(34, 34 + count))
        entries = []
        for name, meta in blocks.items():
            pos = meta.get("position")
            for jack in pos if isinstance(pos, list) else [pos]:
                if isinstance(jack, int):
                    if legacy_tracks and name.startswith("out_track_"):
                        jack -= 2
                    entries.append((jack, name, meta))
        for offset, (jack, name, meta) in enumerate(sorted(entries, key=lambda e: e[0])):
            kind = meta.get("type")
            if kind not in ("audio_out", "audio_in", "cv_out", "cv_in"):
                continue
            key = f"{i}.{jack}"
            label = editor._patch_point_label(config, name).replace("_", " ")
            self.points[key] = Point(key, i, name, label, kind, (page, start, jack), start + offset)
            if kind.endswith("_out"):
                self.outputs.append(key)
                continue
            self.inputs.append(key)
            if kind != "cv_in" or not meta.get("isParam"):
                continue
            if custom:
                if config["function_id"] in editor.zoib_layouts:
                    index = editor._custom_param_names(config).index(name)
                    self.values[None, key] = config["parameters_raw"][index]
            else:
                value = config.get("parameters", {}).get(name)
                if value is not None:
                    self.values[None, key] = round(value * 65535)

    def label(self, key):
        point = self.points.get(key)
        if point:
            return f"{self.labels[point.module]} · {point.label}"
        module, _, jack = key.partition(".")
        return f"{self.labels.get(int(module), module)} · Jack {jack}"

    def compatible(self, source, target):
        a, b = self.points.get(source), self.points.get(target)
        return bool(a and b and a.kind.endswith("_out") and b.kind.endswith("_in")
                    and a.signal == b.signal and (source, target) not in self.ambiguous)

    def change(self, source, target, new):
        old = self.values.get((source, target))
        if old == new:
            return None
        if source is None:
            if old is None or new is None or not 0 <= new <= 65535:
                raise ValueError("This parameter cannot be edited.")
        elif not self.compatible(source, target) or (new is not None and not 0 <= new <= 11200):
            raise ValueError("Select a matching input and output.")
        wires = self.editor.connections
        row = next((i for i, w in enumerate(wires)
                    if (w["source"], w["destination"]) == (source, target)), len(wires))
        return Change(source, target, old, new, row)

    def request(self, live, change):
        if isinstance(change, OptionChange):
            return change.request(live)
        if isinstance(change, ModuleChange):
            if "panel_key" in change.module[1]:
                raise ValueError("Panel modules can only be removed offline.")
            if change.insert and change.preset:
                return self._preset_request(live, change)
            mod_id = change.module[0]
            code = zoib.CUSTOM_TYPE | int(mod_id.split(":")[1]) if mod_id.startswith("zoib:") else int(mod_id)
            return partial(zoib_live.edit_module, live=live, location=change.location,
                           code=code, insert=change.insert)
        target = self.points[change.target]
        source = self.points.get(change.source)
        for point in (target, source):
            if point and live.ports.get(point.address) != point.kind:
                raise ValueError("The selected jack differs from the one on ZOIA.")
        return partial(zoib_live.apply, live=live, target=target.address,
                       source=source.address if source else None, old=change.old, new=change.new)

    def commit(self, change, action="edit"):
        """Commit locally only once the live worker has acknowledged the edit."""
        if isinstance(change, ModuleChange):
            self._apply_module(change)
        elif isinstance(change, OptionChange):
            change.apply(self.editor)
            self._rebuild()
        else:
            self._apply_value(change)
        if action == "undo":
            self.redo.append(self.undo.pop())
        else:
            self.undo.append(change)
            if action == "redo":
                self.redo.pop()
            else:
                self.redo.clear()

    def _apply_value(self, change):
        wires = self.editor.connections
        if change.source is None:
            point = self.points[change.target]
            config = self.editor.selected_modules[point.module][1]
            self.editor._set_parameter(config, point.name, change.new / 65535)
        elif change.new is None:
            wires.pop(change.row)
        elif change.old is None:
            src, dst = self.points[change.source], self.points[change.target]
            wires.insert(change.row, dict(
                source=src.key, destination=dst.key, source_raw=src.module,
                source_block_raw=src.address[2], dest_raw=dst.module, dest_block_raw=dst.address[2],
                strength=change.new // 100, strength_raw=change.new,
            ))
        else:
            wires[change.row].update(strength_raw=change.new, strength=change.new // 100)
        if change.new is None:
            del self.values[change.key]
        else:
            self.values[change.key] = change.new

    def differences(self):
        for i, identity in enumerate(self.ids):
            before = self.original_settings.get(identity)
            if before is None or before == self.settings[identity]:
                continue
            for name, value in self.settings[identity].items():
                if before.get(name) != value:
                    yield f"{self.labels[i]} · {name.replace('_', ' ')}    {before.get(name)} → {value}"
        baseline = self.baseline
        if self.ids != self.original_ids:
            indices = {identity: i for i, identity in enumerate(self.ids)}
            moved = {}
            for i, identity in enumerate(self.original_ids):
                if identity in indices:
                    moved[i] = indices[identity]
                else:
                    prefix = f"{i}."
                    cables = sum(w["source"].startswith(prefix) or w["destination"].startswith(prefix)
                                 for w in self.original_wires)
                    suffix = f" and {cables} cable{'s' if cables != 1 else ''}" if cables else ""
                    yield f"Removed {self.original_labels[i]}{suffix}"
            added = set(indices.values()) - set(moved.values())
            for index in sorted(added):
                yield f"Added {self.labels[index]}"

            def remap(key):
                module, jack = key.split(".")
                if int(module) in moved:
                    return f"{moved[int(module)]}.{jack}"

            baseline = {}
            for (source, target), value in self.baseline.items():
                a, b = remap(source) if source else None, remap(target)
                if b and (a or source is None):
                    baseline[a, b] = value
            # The new module's controls are part of the addition.
            for key, value in self.values.items():
                if key[0] is None and self.points[key[1]].module in added:
                    baseline[key] = value
        for source, target in dict.fromkeys([*baseline, *self.values]):
            old = baseline.get((source, target))
            new = self.values.get((source, target))
            if old == new:
                continue
            label = self.label(target)
            if source:
                label = f"{self.label(source)} → {label}"
            before, after = [("Off" if v is None else gain(v) if source else f"{v / 65535:.5f}")
                             for v in (old, new)]
            yield f"{label}    {before} → {after}"
