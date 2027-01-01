"""Offline stock and ZoiB configurations, using the 2.3 codec and native saved state."""
import json
from zoia_lib.backend.patch_binary import PatchBinary, mod, ZOIB_MODULE_ID
from zoia_lib.backend.stock_state import default_stock_state
from zoia_lib.backend.zoib_layouts import _definitions, new_custom_module, change_options, remap_custom_connections

CUSTOM = _definitions()


def options_for(key):
    if key.startswith("zoib:"):
        return CUSTOM[key[5:]]["options"]
    return list(mod[key]["options"].items())


def defaults(key):
    return CUSTOM[key[5:]]["defaults"] if key.startswith("zoib:") else [0] * len(options_for(key))


def catalog(_):
    items = []
    for key in [*mod, *("zoib:" + fid for fid in CUSTOM)]:
        entry = CUSTOM[key[5:]] if key.startswith("zoib:") else mod[key]
        items.append(dict(id=key, name=entry["name"], category=entry.get("category", "ZoiB"),
                          cpu=entry.get("cpu", 0), defaults=defaults(key),
                          summary=" ".join(entry.get("description", "").split()),
                          options=[dict(label=k.replace("_", " "), choices=list(map(str, v)))
                                   for k, v in options_for(key)]))
    return json.dumps(items)


def configuration(m):
    if m["mod_idx"] != ZOIB_MODULE_ID:
        return dict(id=str(m["mod_idx"]), values=list(m["options_binary"].values()))
    fid = str(m["function_id"])
    if m.get("zoib_jacks") and CUSTOM.get(fid, {}).get("name") == m["type"]:
        return dict(id="zoib:" + fid, values=m["options_binary"][:len(m["zoib_options"])])
    return None


def stock(key, values, previous=None, reset=False):
    code, definition = int(key), mod[key]
    options = {k: choices[i] for (k, choices), i in zip(options_for(key), values)}
    binary = dict(zip(options, values))
    version = previous["version"] if previous else int(code in {6, 49, 59, 106})
    if code == 4 and options["number_of_steps"] * options["number_of_pages"] > 255:
        raise ValueError("Use at most 255 steps per sequencer track.")
    blocks = PatchBinary(initialize_library=False)._calc_blocks(dict(mod_idx=code, version=version, options=options))
    prior = {}
    if previous and not reset:
        old = [k for k, b in previous["blocks"].items() if b["isParam"]]
        if len(old) != len(previous["parameters_raw"]):
            raise ValueError("This legacy knob layout cannot be reconfigured.")
        prior = dict(zip(old, previous["parameters_raw"]))
    params = {}
    metadata = definition.get("param_defaults") or definition.get("param_default") or {}
    for k, b in blocks.items():
        if b["isParam"]:
            entry = metadata.get(k, 0) if isinstance(metadata, dict) else 0
            value = entry.get("value", 0) if isinstance(entry, dict) else entry
            params[k] = prior.get(k, max(0, min(65535, round(float(value or 0) * 65535))))
    state = default_stock_state(code, binary)
    size = len(state)
    if previous:
        old_size = previous["size_of_saveable_data"]
        saved = bytes(previous["saved_data"])
        if code == 4 and len(saved) >= 572 and saved[513] == 1:
            state = saved[:min(old_size, size)].ljust(size, b"\0")
        else:
            state = saved
            size = old_size
    return dict(mod_idx=code, version=version, blocks=blocks, options=options, options_binary=binary,
                params=len(params), parameters_raw=list(params.values()), parameters=params,
                size=14 + len(params) + (len(state) + 3) // 4, size_of_saveable_data=size,
                saved_data=list(state), type=definition["name"], name="", color="Blue")


def check_values(key, values):
    specs = options_for(key)
    if len(values) != len(specs) or any(type(i) is not int or not 0 <= i < len(choices)
                                       for i, (_, choices) in zip(values, specs)):
        raise ValueError("Invalid module settings.")


def create(key, values):
    check_values(key, values)
    if not key.startswith("zoib:"):
        return stock(key, values)
    layout = CUSTOM[key[5:]]
    base = new_custom_module(int(key[5:]), layout, layout)
    return change_options(base, layout, dict(enumerate(values)), 0, [])[0]


def configure(patch, index, values, reset):
    before = patch["modules"][index]
    config = configuration(before)
    if config is None:
        raise ValueError("These options require an unambiguous current module layout.")
    key = config["id"]
    if reset:
        values = defaults(key)
    if values == config["values"] and not reset:
        return before
    check_values(key, values)
    wires = patch["connections"]
    if key.startswith("zoib:"):
        layout = CUSTOM[key[5:]]
        if reset:
            updated, wires = remap_custom_connections(before, create(key, values), layout, index, wires)
        else:
            updated, wires = change_options(before, layout, dict(enumerate(values)), index, wires)
        patch["connections"] = wires
    else:
        updated = stock(key, values, before, reset)
        for wire in wires:
            for end in ("source", "destination"):
                number, jack = map(int, wire[end].split("."))
                if number != index:
                    continue
                old = PatchBinary._get_block_name(before["blocks"], jack)
                new = PatchBinary._get_block_name(updated["blocks"], jack)
                if not old or old != new or before["blocks"][old]["type"] != updated["blocks"][new]["type"]:
                    raise ValueError(f"Disconnect jack {jack} before changing these options.")
    for star in patch["starred"]:
        if star["module"] == index:
            jack = star["block"]
            new = PatchBinary._get_block_name(updated["blocks"], jack)
            if not new or new != PatchBinary._get_block_name(before["blocks"], jack) or not updated["blocks"][new]["isParam"]:
                raise ValueError(f"Unstar jack {jack} before changing these options.")
    after = {**before, **updated, "name": before["name"], "page": before["page"],
             "color": before["color"], "position": before["position"]}
    if reset:
        after.update(color="Blue", header_color_id=1)
        patch["colors"][index] = 1
    return after
