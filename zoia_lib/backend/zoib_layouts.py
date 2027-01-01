"""Resolve custom module defaults and conditional jacks without changing the pedal."""
import json

from zoia_lib.backend.patch_binary import ZOIB_MODULE_ID
from zoia_lib.backend.patch_connections import remap_connections
from zoia_lib.backend.utilities import meipass


def active_blocks(layout, options):
    blocks = {}
    for index, jack in enumerate(layout["jacks"]):
        if jack.get("mask") and not (jack["mask"] & (1 << options[jack["when"]])):
            continue
        blocks[f"{jack['name']} [{index}]"] = {
            "position": index, "type": jack["type"], "isParam": jack["type"] == "cv_in",
        }
    return blocks


def _definitions():
    try:
        with open(meipass("zoia_lib/common/schemas/ZoiBLayouts.json")) as source:
            return json.load(source)
    except (OSError, json.JSONDecodeError):
        return {}


def matches_saved_jacks(module, blocks):
    """Preserve the knob count, cable directions and starred inputs from the file."""
    if sum(b["isParam"] for b in blocks.values()) != module["params"]:
        return False
    ports = {(b["position"], b["type"].split("_")[-1]): b for b in blocks.values()}
    for saved in module["blocks"].values():
        port = ports.get((saved["position"], saved["type"]))
        if not port or (saved["isParam"] and not port["isParam"]):
            return False
    return True


def resolve_offline_jacks(modules, *, include_legacy=False):
    """Enrich the editor's file copy without claiming a package is installed."""
    legacy = {15: (192,), 16: (193,), 17: (192, 15)} if include_legacy else {}
    definitions = _definitions()
    for module in modules:
        if (module.get("mod_idx") != ZOIB_MODULE_ID or module.get("zoib_placeholder")
                or module.get("zoib_jacks") or module.get("size_of_saveable_data")
                or module.get("version") != 0):
            continue
        fid = module["function_id"]
        options = module["options_binary"]
        if len(options) != 8 or options[7] != fid or (include_legacy and module.get("saved_data")):
            continue
        # Patchwork's legacy packages reused IDs. Match every candidate before
        # assigning labels, keeping the saved header and raw knobs untouched.
        matches = []
        for candidate in (fid, *legacy.get(fid, ())):
            layout = definitions.get(str(candidate))
            if not layout:
                continue
            if fid == 16 and candidate == 193 and options[5] >= 3:
                continue  # Auto was introduced after Poly Pitch moved to 193.
            specs = layout["options"]
            if any(options[len(specs):7]) or any(
                    not 0 <= options[i] < len(values) for i, (_, values) in enumerate(specs)):
                continue
            blocks = active_blocks(layout, options)
            if matches_saved_jacks(module, blocks):
                matches.append((layout, blocks))
        if len(matches) == 1:
            layout, blocks = matches[0]
            module.update(type=layout["name"], blocks=blocks, zoib_jacks=True,
                          zoib_options=layout["options"])
        elif matches:
            names = " or ".join(layout["name"] for layout, _ in matches)
            module["type"] = f"ZoiB #{fid} · {names}"
            module["position"] = list(range(module["position"][0],
                                            module["position"][0] + max(len(b) for _, b in matches)))


def matching_layouts(catalog, modules):
    """The device decides membership. Reject incompatible local definitions."""
    definitions = _definitions()
    matched = {}
    for fid, entry in catalog.items():
        layout = definitions.get(str(fid))
        if not layout or layout["name"] != entry["name"]:
            continue
        advertised = [list(pair) for pair in entry["options"]]
        # Earlier Transport has the same three inputs and no outputs switch.
        # Only accept that exact predecessor, never an arbitrary option prefix.
        if (fid == 3 and layout["name"] == "Transport"
                and len(advertised) == 4
                and layout["options"] == advertised + [["outputs", ["off", "on"]]]):
            layout = dict(layout, options=advertised, defaults=layout["defaults"][:4],
                          jacks=layout["jacks"][:3])
        # Original Sync LFO has only out at jack 0 and five options.
        if (fid == 4 and layout["name"] == "Sync LFO" and len(advertised) == 5
                and layout["options"] == advertised + [
                    ["phase input", ["off", "on"]], ["swing control", ["off", "on"]]]):
            layout = dict(layout, options=advertised, defaults=layout["defaults"][:5],
                          jacks=layout["jacks"][:1])
        # Auto was appended without changing any jacks or saved indices.
        if (fid == 193 and layout["name"] == "Poly Pitch"
                and advertised == layout["options"][:-1] + [
                    ["detection", ["Fundamental", "Direct", "Phase"]]]
                and layout["options"][-1] == ["detection", ["Fundamental", "Direct", "Phase", "Auto"]]):
            layout = dict(layout, options=advertised, defaults=layout["defaults"][:-1] + [0])
        if layout["options"] != advertised:
            continue
        for module in modules:
            if module.get("function_id") != fid:
                continue
            options = module["options_binary"]
            if (not module.get("zoib_jacks") or module["size_of_saveable_data"]
                    or (fid in (3, 4) and any(options[len(advertised):7]))
                    or any(options[i] >= len(values) for i, (_, values) in enumerate(entry["options"]))
                    or active_blocks(layout, options) != module["blocks"]):
                break
        else:
            matched[fid] = layout
    return matched


def _knobs(blocks):
    return sorted(b["position"] for b in blocks.values() if b["isParam"])


def _configure(module, layout, options):
    # File order is the order of enabled CV inputs, including gaps in jack IDs.
    old = dict(zip(_knobs(module["blocks"]), module["parameters_raw"]))
    blocks = active_blocks(layout, options)
    raw = [old.get(i, layout["jacks"][i]["default"]) for i in _knobs(blocks)]
    return dict(module, blocks=blocks, params=len(raw), size=14 + len(raw),
                options_binary=options, parameters_raw=raw,
                parameters={f"param_{i}": round(v / 65535, 2) for i, v in enumerate(raw)})


def new_custom_module(fid, entry, layout, override=None):
    options = [0] * 8
    options[:len(layout["defaults"])] = layout["defaults"]
    options[7] = fid
    module = dict(mod_idx=ZOIB_MODULE_ID, function_id=fid, type=entry["name"], name="",
                  category="Custom", cpu=0, color="Blue", page=0, version=0,
                  size_of_saveable_data=0, saved_data=[], options={}, blocks={},
                  parameters_raw=[], connections=[], starred=[], zoib_jacks=True,
                  zoib_options=entry["options"])
    if isinstance(override, dict) and override.get("layout") == layout:
        values = override.get("values")
        raw = override.get("parameters_raw")
        if (isinstance(values, list) and len(values) == len(layout["options"])
                and all(isinstance(v, int) and 0 <= v < len(spec[1])
                        for v, spec in zip(values, layout["options"]))
                and isinstance(raw, list) and all(isinstance(v, int) and 0 <= v <= 65535 for v in raw)
                and isinstance(override.get("color"), str)):
            candidate = values + options[len(values):]
            blocks = active_blocks(layout, candidate)
            if len(raw) == len(_knobs(blocks)):
                module.update(color=override["color"], blocks=blocks, parameters_raw=raw)
                options = candidate
    return _configure(module, layout, options)


def change_options(module, layout, changes, index, connections):
    """Resolve conditional jacks once, using the final combination of options."""
    options = list(module["options_binary"])
    for option, value in changes.items():
        if not 0 <= option < len(layout["options"]) or not 0 <= value < len(layout["options"][option][1]):
            raise ValueError("Invalid module option.")
        options[option] = value
    updated = _configure(module, layout, options)
    return remap_custom_connections(module, updated, layout, index, connections)


def remap_custom_connections(module, updated, layout, index, connections):
    for name in module.get("starred_params", ()):
        if name not in updated["blocks"]:
            raise ValueError(f"Unstar {name} before removing this patch point.")

    # Some layouts expose the same output at a different file index.
    def identity(jack):
        spec = layout["jacks"][jack]
        return spec["name"], spec["type"]

    old = [b["position"] for b in module["blocks"].values()]
    new = [b["position"] for b in updated["blocks"].values()]

    def translate(module_index, jack):
        if module_index != index or jack in new:
            return module_index, jack
        if not 0 <= jack < len(layout["jacks"]):
            raise ValueError(f"Disconnect jack {jack} before changing this option.")
        matches = [j for j in new if identity(j) == identity(jack)]
        if len(matches) != 1 or sum(identity(j) == identity(jack) for j in old) != 1:
            raise ValueError(f"Disconnect {identity(jack)[0]} before removing this patch point.")
        return module_index, matches[0]

    return updated, remap_connections(connections, translate, preserve_unchanged=True)
