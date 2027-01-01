"""Stage a module configuration without modifying the builder or the pedal."""

from copy import deepcopy
from dataclasses import dataclass, replace
from functools import partial

from zoia_lib.backend import zoib, zoib_live
from zoia_lib.backend.patch_binary import PatchBinary, ZOIB_MODULE_ID
from zoia_lib.backend.stock_state import default_stock_state
from zoia_lib.backend.zoib_layouts import change_options, remap_custom_connections


COLORS = tuple(PatchBinary._get_color_name(i) for i in range(1, 16))


def module_start_position(config):
    position = config.get("position", [0]) if config else [0]
    if isinstance(position, list) and position:
        try:
            return int(min(position))
        except (TypeError, ValueError):
            return 0
    if isinstance(position, int):
        return int(position)
    return 0


def fields(module_index, mid, config):
    """Yield option labels, menu choices and selected indices in file order."""
    if config.get("mod_idx") == ZOIB_MODULE_ID:
        for slot, (name, values) in enumerate(config.get("zoib_options", ())):
            yield name, values, config["options_binary"][slot]
    else:
        for name, values in module_index[mid].get("options", {}).items():
            current = config.get("options_binary", {}).get(name)
            if current is None:
                value = config.get("options", {}).get(name)
                current = values.index(value) if value in values else 0
            yield name, values, current


def settings(module_index, mid, config):
    result = {"Color": config.get("color", "Blue")}
    for name, choices, selected in fields(module_index, mid, config):
        result[name] = choices[selected] if 0 <= selected < len(choices) else selected
    if "panel_key" not in config:
        row, col = divmod(module_start_position(config), 8)
        result["Position"] = f"P{config.get('page', 0) + 1} R{row + 1} C{col + 1}"
    return result


@dataclass(frozen=True)
class OptionChange:
    index: int
    mid: str
    before: dict
    after: dict
    wires: tuple
    options: tuple
    color: int

    @property
    def location(self):
        return self.before.get("page", 0), min(self.before["position"])

    @property
    def destination(self):
        return self.after.get("page", 0), min(self.after["position"])

    def inverse(self):
        return replace(self, before=self.after, after=self.before,
                       wires=tuple((i, new, old) for i, old, new in self.wires),
                       options=tuple((i, new, old) for i, old, new in self.options),
                       color=COLORS.index(self.before.get("color", "Blue")) + 1 if self.color else 0)

    def apply(self, patch):
        patch.selected_modules[self.index] = self.mid, deepcopy(self.after)
        for row, _, wire in self.wires:
            patch.connections[row] = wire.copy()

    def request(self, live):
        code = (zoib.CUSTOM_TYPE | self.before["function_id"] if self.mid.startswith("zoib:")
                else int(self.mid))
        if self.destination != self.location:
            if self.options or self.color:
                raise ValueError("Move the module separately from changing its options.")
            return partial(zoib_live.move_module, live=live, code=code, location=self.location,
                           destination=self.destination)
        return partial(zoib_live.configure_module, live=live, code=code, location=self.location,
                       options=self.options, color=self.color)


def _stock(editor, mid, index, before, after):
    if mid == "4":
        options = after["options"]
        if options["number_of_steps"] * options["number_of_pages"] > 255:
            raise ValueError("ZOIA can save at most 255 sequencer steps per track.")
        data = after.get("saved_data", [])
        # Legacy sequencers have a fixed extension. Modern files only store
        # the extra steps that are in use, with padding to a word boundary.
        if len(data) >= 572 and data[513] == 1:
            size = len(default_stock_state(4, after["options_binary"]))
            previous = after.get("size_of_saveable_data", len(data))
            after["saved_data"] = list(bytes(data[:min(previous, size)]).ljust(size, b"\0"))
            after["size_of_saveable_data"] = size
    try:
        editor._update_stock_config(mid, after)
    except (IndexError, KeyError, TypeError) as error:
        raise ValueError("Cannot resolve this combination of module options.") from error
    for name in before.get("starred_params", ()):
        if name not in after["parameters"]:
            raise ValueError(f"Unstar {name} before removing this control.")
    for wire in editor.connections:
        for end in ("source", "destination"):
            module, jack = map(int, wire[end].split("."))
            if module != index:
                continue
            name = editor._block_name_for_module(mid, before, jack)
            if (editor._block_name_for_module(mid, after, jack) != name or
                    editor._block_type_for_module(mid, after, jack) !=
                    editor._block_type_for_module(mid, before, jack)):
                raise ValueError(f"Disconnect {name} before changing this option.")
            if mid == "4" and jack in (34, 35) and end == "source":
                if (options["key_input"] != "off" or jack >= 34 + options["num_of_tracks"]):
                    raise ValueError("Disconnect the legacy sequencer output first.")


def stage_options(editor, index, changes, color=None, live=None, *, reset=False):
    mid, config = editor.selected_modules[index]
    custom = config.get("mod_idx") == ZOIB_MODULE_ID
    if custom and config["function_id"] not in editor.zoib_layouts:
        raise ValueError("A matching ZoiB module layout is required to edit these options.")
    if live and "panel_key" in config:
        raise ValueError("Panel options can only be changed offline.")
    after = deepcopy(config)
    specs = list(fields(editor.module_index, mid, config))
    if reset:
        if live:
            raise ValueError("Switch to Async to reset module defaults.")
        defaults = editor._new_module_config(mid, device_defaults=True)
        changes = {slot: value for slot, (_, _, value) in enumerate(fields(editor.module_index, mid, defaults))}
        color = defaults.get("color", "Blue")
        if custom:
            # Reset replaces knob values too. Keep instance metadata, stars and placement.
            for key in ("options_binary", "blocks", "parameters", "parameters_raw", "params", "size"):
                after[key] = defaults[key]
        else:
            after.update(options=defaults["options"], options_binary=defaults["options_binary"],
                         parameters=defaults["parameters"], params=defaults["params"],
                         params_auto=defaults["params_auto"])
    color_id = 0
    if color is not None and color != config.get("color", "Blue"):
        if live and not live.features & zoib_live.COLOR:
            raise ValueError("This ZoiB version cannot change module colors live.")
        color_id = COLORS.index(color) + 1
    edits = []
    # The sequencer's pages field is last in a patch file and second on the pedal.
    menu = (0, 2, 3, 4, 5, 1) if mid == "4" else range(len(specs))
    counts = (editor.patch_dict or {}).get("zoib_option_counts")
    for slot, value in changes.items():
        if not 0 <= slot < len(specs):
            raise ValueError("Unknown module option.")
        name, choices, old = specs[slot]
        if not 0 <= value < len(choices):
            raise ValueError(f"Invalid value for {name}.")
        if value == old:
            continue
        if live and not custom and counts is not None:
            sizes = counts.get(int(mid), ())
            if menu[slot] >= len(sizes) or sizes[menu[slot]] != len(choices):
                raise ValueError(f"ZOIA does not advertise a matching {name} option.")
        edits.append((menu[slot], old, value))
        if not custom:
            after.setdefault("options", {})[name] = choices[value]
            after.setdefault("options_binary", {})[name] = value
    if not edits and not color_id and not reset:
        return None

    wires = ()
    if custom and (edits or reset):
        layout = editor.zoib_layouts[config["function_id"]]
        if reset:
            after, updated = remap_custom_connections(config, after, layout, index, editor.connections)
        else:
            after, updated = change_options(after, layout, changes, index, editor.connections)
        wires = tuple((i, old.copy(), new) for i, (old, new)
                      in enumerate(zip(editor.connections, updated)) if old != new)
        if live and wires:
            raise ValueError("Disconnect cables from the changing jacks before applying this live.")
    elif edits or reset:
        _stock(editor, mid, index, config, after)
    if color_id:
        after["color"] = color
        after.pop("header_color_id", None)

    if editor._module_span_length(after, mid) > editor._module_span_length(config, mid):
        positions = editor._module_absolute_positions(mid, after)
        if max(positions) >= 40 or not editor._is_positions_free(after.get("page", 0), positions, index):
            if live:
                raise ValueError("The extra jacks need more free pads at this position.")
            editor._assign_module_position(after, mid, module_start_position(config), index)
            if after["page"] >= 64 or max(editor._module_absolute_positions(mid, after)) >= 40:
                raise ValueError("No room for the extra jacks.")
    if reset and after == config:
        return None
    return OptionChange(index, mid, deepcopy(config), after, wires, tuple(edits), color_id)
