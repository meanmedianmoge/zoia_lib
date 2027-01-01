"""Routing data shared by the editor views and PatchBuilderEditor."""

from copy import deepcopy
from dataclasses import dataclass, replace
from functools import partial
from itertools import count

from zoia_lib.backend import zoib, zoib_live
from zoia_lib.backend.patch_binary import ZOIB_MODULE_ID
from zoia_lib.backend.patch_connections import connection_endpoints, remap_connection, remap_connections, shift_connections
from zoia_lib.interface.routing_options import COLORS, OptionChange, fields, module_start_position, settings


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
    wire: dict | None = None

    @property
    def key(self):
        return self.source, self.target

    def inverse(self):
        return replace(self, old=self.new, new=self.old)


@dataclass(frozen=True)
class ConfigChange:
    index: int
    name: str
    before: dict
    after: dict

    def inverse(self):
        return replace(self, before=self.after, after=self.before)

    def apply(self, config):
        for field in self.before.keys() - self.after.keys():
            config.pop(field, None)
        config.update(deepcopy(self.after))


class StarChange(ConfigChange):
    """Star membership, order and CC assignment."""


class ParameterChange(ConfigChange):
    """Classic knob with no addressable routing input."""


@dataclass(frozen=True)
class ModuleChange:
    insert: bool
    # Original file rows can be noncontiguous for Classic multi-selection.
    members: tuple[tuple[int, int, tuple[str, dict]], ...]
    cables: tuple = ()
    preset: bool = False

    @property
    def index(self):
        return self.members[0][0]

    @property
    def module(self):
        return self.members[0][2]

    def inverse(self):
        return replace(self, insert=not self.insert)

    @property
    def location(self):
        config = self.module[1]
        return config.get("page", 0), min(config["position"])


@dataclass(frozen=True)
class ReorderChange:
    # Each new file row names its previous row. No module data is copied.
    order: tuple[int, ...]
    # Stable IDs for a group drop, with the current module first.
    selected_ids: tuple[int, ...] = ()

    def row_mapping(self):
        return {old: new for new, old in enumerate(self.order)}

    def inverse(self):
        mapping = self.row_mapping()
        return replace(self, order=tuple(mapping[i] for i in range(len(self.order))))


@dataclass(frozen=True)
class PageChange:
    before: tuple[str, ...]
    after: tuple[str, ...]

    def inverse(self):
        return PageChange(self.after, self.before)


def gain(raw):
    return f"{(raw - 10000) / 100:.2f} dB"


def wire_gain(wire):
    if "strength_raw" in wire:
        return wire["strength_raw"]
    return round(wire.get("strength", 100) * 100)


def set_wire_gain(wire, raw):
    wire.update(remap_connection(wire))
    wire.update(strength_raw=raw, strength=raw // 100)


def set_parameter(config, name, value):
    if config.get("mod_idx") == ZOIB_MODULE_ID:
        index = custom_param_names(config).index(name)
        config["parameters_raw"][index] = round(value * 65535)
        name = f"param_{index}"
    config.setdefault("parameters", {})[name] = value


def custom_param_names(config):
    blocks = config["blocks"]
    return sorted((name for name, meta in blocks.items() if meta["isParam"]),
                  key=lambda name: blocks[name]["position"])


def module_blocks(module_index, mod_id, config):
    if config and config.get("blocks"):
        return config["blocks"]
    return module_index.get(str(mod_id), {}).get("blocks", {})


def next_star_order(modules):
    return 1 + max((record[0] for _, cfg in modules for record in cfg.get("_star_records", ())), default=-1)


def _star_entries(modules, module_index):
    """Effective export order, retaining the parameter name for Classic assignments."""
    ordered = []
    legacy = []
    for index, (mod_id, config) in enumerate(modules):
        blocks = module_blocks(module_index, mod_id, config)
        cc_map = config.get("starred_cc") if isinstance(config.get("starred_cc"), dict) else {}
        pending = {}
        names = config.get("starred_params")
        if not isinstance(names, (set, list, tuple)):
            names = ()
        for name in names:
            meta = blocks.get(name, {})
            if not meta.get("isParam"):
                continue
            position = meta.get("position")
            if position is not None and position != []:
                jacks = position if isinstance(position, list) else [position]
                cc = cc_map.get(name)
                pending[name] = (jacks, cc if cc is not None else "None")

        # Ranks stay with the module config through reordering, snapshots and undo.
        records = config.get("_star_records", ())
        last = {name: order for order, name, _, _ in records}
        for order, name, block, cc in records:
            if name is not None:
                if name not in pending:
                    continue
                jacks, current_cc = pending[name]
                if block not in jacks:
                    block = jacks[0]
                if order == last[name]:
                    # Classic displays one CC even if a file contained repeated records.
                    cc = current_cc
                    del pending[name]
            ordered.append((order, (index, name, int(block), cc)))
        for name in sorted(pending):
            jacks, cc = pending[name]
            legacy.append((index, name, int(jacks[0]), cc))
    return [star for _, star in sorted(ordered, key=lambda entry: entry[0])] + legacy


def starred_params(modules, module_index):
    return [{"module": index, "block": block, "midi_cc": cc}
            for index, _, block, cc in _star_entries(modules, module_index)]


class RoutingDocument:
    """Keys are file module.jack pairs. A missing source denotes the base knob."""

    def __init__(self, modules, connections, module_index, *, layouts=None, metadata=None,
                 module_name=None, point_name=None, prepare_modules=None):
        # Share the working lists by identity. Views supply optional presentation
        # and catalog callbacks, never a widget for committing a change.
        self.selected_modules = modules
        self.connections = connections
        self.module_index = module_index
        self.layouts = layouts if layouts is not None else {}
        self.metadata = metadata
        self.load_pages()
        self.module_name = module_name or self._default_name
        self.point_name = point_name or (lambda config, name: name)
        self.prepare_modules = prepare_modules
        self.reset()

    def _default_name(self, mid, config):
        return config.get("name") or self.module_index[mid].get("name", mid)

    def reset(self):
        # File indices move on deletion. Keep stable identities for review and undo.
        self.ids = list(range(len(self.selected_modules)))
        self._next_id = count(len(self.ids))
        self._rebuild()
        self.mark_synced()
        self.undo = []
        self.redo = []

    def _rebuild(self):
        self.pages = self.page_names(self.selected_modules)
        self.points = {}
        self.values = {}
        self.labels = {}
        self.inputs = []
        self.outputs = []
        self.parallel = {}
        self.unrouted = {}
        self.settings = {}
        for i, (mod_id, config) in enumerate(self.selected_modules):
            self.settings[self.ids[i]] = settings(self.module_index, mod_id, config)
            self._module(i, mod_id, config)
        self.stars = self._ordered_stars()
        # Zebu's single-jack panel modules can appear anywhere in file order.
        fixed = (p for p in self.points.values() if p.address[0] == 127 and 44 <= p.address[1] <= 58)
        self.zebu = {p.module: p for p in sorted(fixed, key=lambda p: p.address)}
        for wire in self.connections:
            pair = wire["source"], wire["destination"]
            if pair in self.values:
                self.parallel.setdefault(pair, [self.values[pair]]).append(wire_gain(wire))
            self.values[pair] = wire_gain(wire)

    def panel_name(self, number):
        return self.module_name(*self.selected_modules[number]).removeprefix("Euro ")

    def mark_synced(self):
        self.baseline = self.values.copy()
        self.original_parallel = self.parallel.copy()
        self.original_unrouted = self.unrouted
        self.original_pages = self.page_records
        self.original_stars = self.stars
        self.original_ids = self.ids.copy()
        self.original_labels = self.labels.copy()
        self.original_settings = self.settings
        self.original_modules = deepcopy(self.selected_modules)
        self.original_wires = [dict(w) for w in self.connections]

    @property
    def dirty(self):
        return (self.ids != self.original_ids or self.values != self.baseline
                or self.parallel != self.original_parallel or self.unrouted != self.original_unrouted
                or self.settings != self.original_settings or self.stars != self.original_stars
                or self.page_records != self.original_pages)

    def discard(self):
        self.page_records = self.original_pages
        self.ids = self.original_ids.copy()
        self.selected_modules[:] = deepcopy(self.original_modules)
        self.connections[:] = [dict(w) for w in self.original_wires]
        self._rebuild()
        self.undo.clear()
        self.redo.clear()

    def load_pages(self):
        """Keep native blank records separate from padding implied by module locations."""
        data = self.metadata or {}
        names = list(data.get("pages", ["Page 1"]))
        count = data.get("page_name_count", len(names))
        while names and len(names) > count and not names[-1]:
            names.pop()
        self.page_records = tuple(names)

    @staticmethod
    def _required_pages(modules):
        return 1 + max((int(cfg.get("page", 0)) for _, cfg in modules if "panel_key" not in cfg), default=0)

    def page_names(self, modules):
        return list(self.page_records) + [""] * (self._required_pages(modules) - len(self.page_records))

    def _page_change(self, pages):
        # Removing an added page or clearing a name can uncover implicit pages.
        if len(pages) == self._required_pages(self.selected_modules):
            while len(pages) > len(self.original_pages) and not pages[-1]:
                pages.pop()
        records = tuple(pages)
        if records != self.page_records:
            return PageChange(self.page_records, records)

    def rename_page(self, index, name):
        if not 0 <= index < min(64, len(self.pages)):
            return None
        name = name.strip()
        if name == self.pages[index] or (not self.pages[index] and name == f"Page {index + 1}"):
            return None
        pages = self.pages.copy()
        pages[index] = name
        return self._page_change(pages)

    def add_page(self):
        if len(self.pages) < 64:
            return self._page_change(self.pages + [f"Page {len(self.pages) + 1}"])

    def remove_page(self):
        if len(self.pages) > self._required_pages(self.selected_modules):
            return self._page_change(self.pages[:-1])

    def _ordered_stars(self):
        # Compare the actual export order, independent of file row and internal rank gaps.
        return tuple((self.ids[index], block, cc)
                     for index, _, block, cc in _star_entries(self.selected_modules, self.module_index))

    def _all_starred_cc_values(self):
        return {cc for _, _, cc in self.stars if cc != "None"}

    def change_star(self, index, name, *, checked=None, cc=None):
        if not 0 <= index < len(self.ids) or (checked is None) == (cc is None):
            raise ValueError("Invalid starred parameter edit.")
        mid, config = self.selected_modules[index]
        if not module_blocks(self.module_index, mid, config).get(name, {}).get("isParam"):
            raise ValueError("Only parameters can be starred.")
        keys = ("starred_params", "starred_cc", "_star_records")
        before = {key: deepcopy(config[key]) for key in keys if key in config}
        after = before.copy()
        names = set(before.get("starred_params") or ())
        assignments = dict(before.get("starred_cc") or {})
        if checked is not None:
            if checked == (name in names):
                return None
            records = [r for r in before.get("_star_records", ()) if r[1] != name]
            if checked:
                names.add(name)
                records.append((next_star_order(self.selected_modules), name, None, "None"))
                used = self._all_starred_cc_values()
                cc = next((n for n in range(128) if n not in used), -1)
            else:
                names.remove(name)
                cc = -1
            after.update(starred_params=names, _star_records=records)
        else:
            if name not in names or not -1 <= cc <= 127:
                raise ValueError("Invalid starred CC assignment.")
            if cc == assignments.get(name, -1):
                return None
            if cc in self._all_starred_cc_values():
                raise ValueError(f"CC {cc} is already assigned.")
        if cc == -1:
            assignments.pop(name, None)
        else:
            assignments[name] = cc
        after["starred_cc"] = assignments
        return StarChange(index, name, before, after)

    def add_module(self, mod_id, page, live=False, *, position=None, copied_config=None):
        if self.prepare_modules is None:
            raise ValueError("Adding modules requires a module catalog and placement policy.")
        modules, wires, preset = self.prepare_modules(mod_id, page, live, position=position,
                                                      copied_config=copied_config)
        return self.insert_modules(len(self.ids), modules, wires, preset=preset)

    def insert_modules(self, index, modules, wires=(), *, preset=False):
        if not modules or not 0 <= index <= len(self.ids):
            raise ValueError("Invalid module insertion.")
        modules = self._stage_inserted_stars(modules)
        members = tuple((row, next(self._next_id), module) for row, module in enumerate(modules, index))
        cables = tuple(enumerate(wires, start=len(self.connections)))
        return ModuleChange(True, members, cables, preset)

    def _stage_inserted_stars(self, modules):
        entries = _star_entries(modules, self.module_index)
        if not entries:
            return modules
        # Stage fresh records without changing the saved group or any existing owner.
        staged = list(modules)
        for index in {entry[0] for entry in entries}:
            mid, config = modules[index]
            staged[index] = mid, dict(config, _star_records=[], starred_cc={})

        # A fallback must not take a free CC requested later in the same group.
        used = self._all_starred_cc_values()
        requested = []
        for _, _, _, desired in entries:
            try:
                cc = int(desired)
            except (TypeError, ValueError):
                cc = -1
            requested.append(cc if 0 <= cc <= 127 else None)
        reserved = used.union(requested)
        free = (cc for cc in range(128) if cc not in reserved)
        start = next_star_order(self.selected_modules)
        for rank, ((index, name, block, _), cc) in enumerate(zip(entries, requested), start):
            config = staged[index][1]
            if cc in used or (cc is None and name is not None):
                cc = next(free, None)
            if cc is not None:
                used.add(cc)
            config["_star_records"].append((rank, name, block, cc if cc is not None else "None"))
            # Only the final occurrence of a named knob appears in its spinbox.
            if name is not None:
                if cc is None:
                    config["starred_cc"].pop(name, None)
                else:
                    config["starred_cc"][name] = cc
        return staged

    def _preset_request(self, live, change):
        modules = [module for _, _, module in change.members]
        plans = []
        for mid, cfg in modules:
            if cfg.get("starred_params") or cfg.get("_star_records") or cfg.get("saved_data") or cfg.get("name"):
                raise ValueError("Use Async for saved names, starred controls or module data.")
            custom = mid.startswith("zoib:")
            code = zoib.CUSTOM_TYPE | int(mid.split(":")[1]) if custom else int(mid)
            counts = (self.metadata or {}).get("zoib_option_counts")
            options = []
            for slot, (name, choices, value) in enumerate(fields(self.module_index, mid, cfg)):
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
                names = custom_param_names(cfg)
                values = dict(zip(names, cfg["parameters_raw"]))
            else:
                values = {name: round(value * 65535) for name, value in cfg.get("parameters", {}).items()}
            for name, meta in module_blocks(self.module_index, mid, cfg).items():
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

    def reorder_modules(self, order):
        order = tuple(order)
        current = tuple(range(len(self.ids)))
        if order == current:
            return None
        if sorted(order) != list(current):
            raise ValueError("Invalid module order.")
        return ReorderChange(order)

    def _apply_reorder(self, change):
        mapping = change.row_mapping()
        self.connections[:] = remap_connections(
            self.connections, lambda module, jack: (mapping.get(module, module), jack)
        )
        self.selected_modules[:] = [self.selected_modules[i] for i in change.order]
        self.ids[:] = [self.ids[i] for i in change.order]
        self._rebuild()

    def remove_module(self, index):
        return self.remove_modules([index])

    def remove_modules(self, indices):
        rows = set(indices)
        if not rows or min(rows) < 0 or max(rows) >= len(self.ids):
            raise ValueError("Invalid module selection.")
        members = tuple((i, self.ids[i], deepcopy(self.selected_modules[i])) for i in sorted(rows))
        cables = tuple((i, remap_connection(w)) for i, w in enumerate(self.connections)
                       if any(module in rows for module, _ in connection_endpoints(w)))
        return ModuleChange(False, members, cables)

    def _apply_module(self, change):
        if change.insert:
            for index, identity, module in change.members:
                shift_connections(self.connections, index, 1)
                self.ids.insert(index, identity)
                self.selected_modules.insert(index, deepcopy(module))
            for row, wire in change.cables:
                self.connections.insert(row, dict(wire))
        else:
            for index, _, _ in reversed(change.members):
                shift_connections(self.connections, index, -1)
                self.ids.pop(index)
                self.selected_modules.pop(index)
        self._rebuild()

    def _legacy_sequencer_tracks(self, index, config):
        options = config.get("options", {})
        if options.get("key_input") != "off":
            return False
        # Some sequencers predate the two key-input jacks. Infer their old
        # numbering only when the patch itself uses those outputs.
        prefix = f"{index}."
        used = {int(w["source"].split(".")[1]) for w in self.connections
                if w["source"].startswith(prefix)}
        return bool(used & {34, 35}) and used.issubset(range(34, 34 + options.get("num_of_tracks", 0)))

    def _module(self, i, mod_id, config):
        page, start = config.get("page", 0), module_start_position(config)
        if "panel_key" in config:
            page, start = 127, config["panel_key"]
        where = "Panel" if page == 127 else f"P{page + 1}"
        self.labels[i] = f"{where}  #{i}  {self.module_name(mod_id, config)}"
        custom = config.get("mod_idx") == ZOIB_MODULE_ID
        if custom and not config.get("zoib_jacks") and config["function_id"] not in self.layouts:
            return
        blocks = module_blocks(self.module_index, mod_id, config)
        legacy_tracks = mod_id == "4" and self._legacy_sequencer_tracks(i, config)
        entries = []
        for name, meta in blocks.items():
            pos = meta.get("position")
            for jack in pos if isinstance(pos, list) else [pos]:
                if isinstance(jack, int):
                    if legacy_tracks and name.startswith("out_track_"):
                        jack -= 2
                    entries.append((jack, name, meta))
        if custom:
            knobs = (dict(zip(custom_param_names(config), config["parameters_raw"]))
                     if config["function_id"] in self.layouts else {})
        else:
            knobs = {name: round(value * 65535) for name, value in config.get("parameters", {}).items()
                     if value is not None}
        routed = set()
        for offset, (jack, name, meta) in enumerate(sorted(entries, key=lambda e: e[0])):
            kind = meta.get("type")
            if kind not in ("audio_out", "audio_in", "cv_out", "cv_in"):
                continue
            key = f"{i}.{jack}"
            label = self.point_name(config, name).replace("_", " ")
            self.points[key] = Point(key, i, name, label, kind, (page, start, jack), start + offset)
            if kind.endswith("_out"):
                self.outputs.append(key)
                continue
            self.inputs.append(key)
            if kind == "cv_in" and meta.get("isParam") and name in knobs:
                self.values[None, key] = knobs[name]
                routed.add(name)

        # Classic can display stored knobs that lack an addressable CV input.
        for name, raw in knobs.items():
            if name not in routed:
                self.unrouted[self.ids[i], name] = raw

    def label(self, key):
        point = self.points.get(key)
        if point:
            return f"{self.labels[point.module]} · {point.label}"
        module, _, jack = key.partition(".")
        return f"{self.labels.get(int(module), module)} · Jack {jack}"

    def compatible(self, source, target):
        a, b = self.points.get(source), self.points.get(target)
        return bool(a and b and a.kind.endswith("_out") and b.kind.endswith("_in")
                    and a.signal == b.signal and (source, target) not in self.parallel)

    def change(self, source, target, new, *, classic_add=False):
        old = self.values.get((source, target))
        if old == new:
            return None
        if source is None:
            if old is None or new is None or not 0 <= new <= 65535:
                raise ValueError("This parameter cannot be edited.")
        elif (not ((classic_add and old is None and new is not None) or self.compatible(source, target))
              or (new is not None and not 0 <= new <= 11200)):
            raise ValueError("Select a matching input and output.")
        wires = self.connections
        row = next((i for i, w in enumerate(wires)
                    if (w["source"], w["destination"]) == (source, target)), len(wires))
        if new is None:
            return self.remove_wire(row)
        return Change(source, target, old, new, row)

    def change_parameter(self, index, name, raw):
        if not 0 <= index < len(self.ids) or not 0 <= raw <= 65535:
            raise ValueError("This parameter cannot be edited.")
        key = next((k for k in self.inputs if self.points[k].module == index
                    and self.points[k].name == name and (None, k) in self.values), None)
        if key is not None:
            return self.change(None, key, raw)
        mid, config = self.selected_modules[index]
        if config.get("mod_idx") == ZOIB_MODULE_ID and config["function_id"] not in self.layouts:
            raise ValueError("This module requires a matching layout.")
        old = self.unrouted.get((self.ids[index], name))
        if old is None and (config.get("mod_idx") == ZOIB_MODULE_ID
                            or not module_blocks(self.module_index, mid, config).get(name, {}).get("isParam")):
            raise ValueError("This parameter cannot be edited.")
        if old == raw:
            return None
        fields = ("parameters", "parameters_raw")
        before = {k: deepcopy(config[k]) for k in fields if k in config}
        staged = {**config, **deepcopy(before)}
        set_parameter(staged, name, raw / 65535)
        after = {k: staged[k] for k in fields if k in staged}
        return ParameterChange(index, name, before, after)

    def change_gain(self, row, raw):
        if not 0 <= row < len(self.connections):
            raise ValueError("Select a cable.")
        wire = self.connections[row]
        source, target = wire["source"], wire["destination"]
        if self.compatible(source, target):
            return self.change(source, target, raw)
        if not 0 <= raw <= 11200:
            raise ValueError("Invalid cable strength.")
        if wire_gain(wire) != raw:
            return Change(source, target, wire_gain(wire), raw, row, dict(wire))

    def remove_wire(self, row):
        wire = self.connections[row]
        return Change(wire["source"], wire["destination"], wire_gain(wire), None, row, dict(wire))

    def request(self, live, change):
        if isinstance(change, ParameterChange):
            raise ValueError("Switch to Async to edit this Classic control.")
        if isinstance(change, PageChange):
            raise ValueError("Switch to Async to edit pages.")
        if isinstance(change, StarChange):
            raise ValueError("Switch to Async to edit stars and CCs.")
        if isinstance(change, ReorderChange):
            raise ValueError("Switch to Async to reorder patch modules.")
        if isinstance(change, OptionChange):
            return change.request(live)
        if isinstance(change, ModuleChange):
            if len(change.members) > 1 and not (change.insert and change.preset):
                raise ValueError("Multiple modules can only be removed offline.")
            if "panel_key" in change.module[1]:
                raise ValueError("Panel modules can only be removed offline.")
            if change.insert and change.preset:
                return self._preset_request(live, change)
            mod_id = change.module[0]
            code = zoib.CUSTOM_TYPE | int(mod_id.split(":")[1]) if mod_id.startswith("zoib:") else int(mod_id)
            return partial(zoib_live.edit_module, live=live, location=change.location,
                           code=code, insert=change.insert)
        if change.source and not self.compatible(change.source, change.target):
            raise ValueError("Switch to Async to edit this Classic cable.")
        target = self.points[change.target]
        source = self.points.get(change.source)
        for point in (target, source):
            if point and live.ports.get(point.address) != point.kind:
                raise ValueError("The selected jack differs from the one on ZOIA.")
        return partial(zoib_live.apply, live=live, target=target.address,
                       source=source.address if source else None, old=change.old, new=change.new)

    def undo_change(self):
        """Stage the inverse without changing history until commit."""
        return self.undo[-1].inverse() if self.undo else None

    def redo_change(self):
        return self.redo[-1] if self.redo else None

    def commit(self, change, action="edit"):
        """Commit locally only once the live worker has acknowledged the edit."""
        if isinstance(change, PageChange):
            self.page_records = change.after
            self.pages = self.page_names(self.selected_modules)
        elif isinstance(change, ConfigChange):
            change.apply(self.selected_modules[change.index][1])
            if isinstance(change, StarChange):
                self.stars = self._ordered_stars()
            else:
                self._rebuild()
        elif isinstance(change, ModuleChange):
            self._apply_module(change)
        elif isinstance(change, ReorderChange):
            self._apply_reorder(change)
        elif isinstance(change, OptionChange):
            change.apply(self)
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
        wires = self.connections
        sequencer = None
        if change.source is not None and (change.new is None or change.old is None):
            index = int(change.source.split(".")[0])
            mid, config = self.selected_modules[index]
            if mid == "4":
                sequencer = index, config
                legacy_tracks = self._legacy_sequencer_tracks(*sequencer)

        if change.source is None:
            point = self.points[change.target]
            config = self.selected_modules[point.module][1]
            set_parameter(config, point.name, change.new / 65535)
        elif change.new is None:
            wires.pop(change.row)
        elif change.old is None:
            if change.wire is None:
                wire = {"source": change.source, "destination": change.target}
                set_wire_gain(wire, change.new)
            else:
                wire = dict(change.wire)
            wires.insert(change.row, wire)
        elif change.wire is not None and change.new == wire_gain(change.wire):
            wires[change.row] = dict(change.wire)
        else:
            set_wire_gain(wires[change.row], change.new)
        if sequencer is not None and legacy_tracks != self._legacy_sequencer_tracks(*sequencer):
            self._rebuild()
            return
        if change.wire is not None:
            # Classic can remove one row of a parallel pair, so that pair may still exist.
            remaining = [wire_gain(w) for w in wires
                         if (w["source"], w["destination"]) == change.key]
            if remaining:
                self.values[change.key] = remaining[-1]
            else:
                self.values.pop(change.key, None)
            if len(remaining) > 1:
                self.parallel[change.key] = remaining
            else:
                self.parallel.pop(change.key, None)
        elif change.new is None:
            self.values.pop(change.key, None)
        else:
            self.values[change.key] = change.new

    def _star_differences(self):
        rows = {identity: i for i, identity in enumerate(self.ids)}
        shared = rows.keys() & set(self.original_ids)

        def assignments(stars):
            # Preserve repeated imported records for the same parameter.
            result = {}
            for identity, block, cc in stars:
                if identity in shared:
                    result.setdefault((identity, block), []).append(cc)
            return result

        def describe(values):
            return ", ".join(f"CC {cc}" if cc != "None" else "no CC" for cc in values)

        before = assignments(self.original_stars)
        after = assignments(self.stars)
        for key in before | after:
            if before.get(key) == after.get(key):
                continue
            identity, block = key
            label = self.label(f"{rows[identity]}.{block}")
            if key not in before:
                yield f"Starred {label} · {describe(after[key])}"
            elif key not in after:
                yield f"Unstarred {label} · {describe(before[key])}"
            else:
                yield f"{label} · {describe(before[key])} → {describe(after[key])}"

        common = before.keys() & after.keys()
        old_order = [star[:2] for star in self.original_stars if star[:2] in common]
        new_order = [star[:2] for star in self.stars if star[:2] in common]
        if old_order != new_order:
            yield "Changed starred parameter order"

    def differences(self):
        if self.page_records != self.original_pages:
            # A name on an existing, implicit page is a rename, not an addition.
            required = self._required_pages(self.selected_modules)
            before = self.original_pages + ("",) * (required - len(self.original_pages))
            after = self.page_records + ("",) * (required - len(self.page_records))
            if before == after:
                yield "Changed stored page names"
            for i in range(max(len(before), len(after))):
                if i >= len(before):
                    yield f"Added page {i + 1} · {after[i] or 'unnamed'}"
                elif i >= len(after):
                    yield f"Removed page {i + 1} · {before[i] or 'unnamed'}"
                elif before[i] != after[i]:
                    yield f"Page {i + 1} · {before[i] or 'unnamed'} → {after[i] or 'unnamed'}"
        if self.stars != self.original_stars:
            yield from self._star_differences()
        for i, identity in enumerate(self.ids):
            before = self.original_settings.get(identity)
            if before is None or before == self.settings[identity]:
                continue
            for name, value in self.settings[identity].items():
                if before.get(name) != value:
                    yield f"{self.labels[i]} · {name.replace('_', ' ')}    {before.get(name)} → {value}"
        if self.unrouted != self.original_unrouted:
            rows = {identity: i for i, identity in enumerate(self.ids)}
            for (identity, name), raw in self.unrouted.items():
                old = self.original_unrouted.get((identity, name))
                if identity in self.original_settings and raw != old:
                    before = "Default" if old is None else f"{old / 65535:.5f}"
                    yield f"{self.labels[rows[identity]]} · {name}    {before} → {raw / 65535:.5f}"
        baseline = self.baseline
        parallel = self.original_parallel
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
            if list(moved.values()) != sorted(moved.values()):
                yield "Changed module order"
            added = set(indices.values()) - set(moved.values())
            for index in sorted(added):
                yield f"Added {self.labels[index]}"

            def remap(key):
                module, jack = key.split(".")
                if int(module) in moved:
                    return f"{moved[int(module)]}.{jack}"

            baseline = {}
            moved_parallel = {}
            for (source, target), value in self.baseline.items():
                a, b = remap(source) if source else None, remap(target)
                if b and (a or source is None):
                    baseline[a, b] = value
                    if (source, target) in parallel:
                        moved_parallel[a, b] = parallel[source, target]
            parallel = moved_parallel
            # The new module's controls are part of the addition.
            for key, value in self.values.items():
                if key[0] is None and self.points[key[1]].module in added:
                    baseline[key] = value
        for source, target in dict.fromkeys([*baseline, *self.values]):
            pair = source, target
            old, new = baseline.get(pair), self.values.get(pair)
            previous, current = parallel.get(pair), self.parallel.get(pair)
            if old == new and previous == current:
                continue
            label = self.label(target)
            if source:
                label = f"{self.label(source)} → {label}"
            if previous or current:
                previous = previous or ([] if old is None else [old])
                current = current or ([] if new is None else [new])
                if len(previous) != len(current):
                    before, after = [f"{n} cable{'s' if n != 1 else ''}" for n in (len(previous), len(current))]
                    yield f"{label}    {before} → {after}"
                else:
                    for row, (a, b) in enumerate(zip(previous, current), 1):
                        if a != b:
                            yield f"{label} · Cable {row}    {gain(a)} → {gain(b)}"
                continue
            before, after = [("Off" if v is None else gain(v) if source else f"{v / 65535:.5f}")
                             for v in (old, new)]
            yield f"{label}    {before} → {after}"
