"""Offline edit transactions for the iPad. Only verified native images leave this boundary."""
from copy import deepcopy
import base64
import json
from zoia_lib.backend.patch_binary import PatchBinary, ZOIB_MODULE_ID
from zoia_lib.backend.patch_connections import shift_connections, remap_connections
from zoia_lib.backend.patch_encode import PatchEncoder
from zoia_lib.backend.zoib_layouts import resolve_offline_jacks
from iPadOS.bridge.module_catalog import create, configure, configuration
from iPadOS.bridge.block_layout import diagram, compatible


def controls(modules):
    ports, knobs = [], []
    for m in modules:
        if m["mod_idx"] == ZOIB_MODULE_ID and not m.get("zoib_jacks"):
            continue
        names = []
        for name, block in m["blocks"].items():
            jack = block["position"]
            if block["isParam"]:
                names.append(name)
            if type(jack) is not int or block["type"] not in ("audio_out", "audio_in", "cv_in", "cv_out"):
                continue
            ports.append(dict(key=f'{m["number"]}.{jack}', module=m["number"],
                              label=name.replace("_", " "), kind=block["type"]))
        if len(names) == len(m["parameters_raw"]):
            knobs.extend(dict(module=m["number"], index=i, jack=m["blocks"][name]["position"] if type(m["blocks"][name]["position"]) is int else None,
                              label=name.replace("_", " "), raw=value)
                         for i, (name, value) in enumerate(zip(names, m["parameters_raw"]))
                         if 0 <= value <= 65535)
    return ports, knobs


def integer(value, upper):
    if type(value) is not int or not 0 <= value <= upper:
        raise ValueError("Value outside the supported range.")
    return value


def name(value):
    if not isinstance(value, str) or len(value) > 15 or not value.isascii() or not value.isprintable():
        raise ValueError("Use up to 15 printable ASCII characters.")
    return value


def footprint(module):
    if "panel_key" in module or (module["mod_idx"] == ZOIB_MODULE_ID and not module.get("zoib_jacks")):
        return 0
    return len(module["blocks"])


def available(modules, page, start, width, skip=None):
    if not width or start + width > 40:
        return False
    for other in modules:
        if other is skip or "panel_key" in other or other["page"] != page:
            continue
        size = footprint(other)
        if not size:
            return False
        pos = other["position"][0]
        if start < pos + size and pos < start + width:
            return False
    return True


def first_cc(stars):
    used = {s["midi_cc"] for s in stars}
    return next((i for i in range(128) if i not in used), "None")


def edit_stars(stars, index, assignments, knobs):
    for key, value in assignments.items():
        if not any(k["module"] == index and k["jack"] == int(key) for k in knobs):
            raise ValueError("Only known parameters can be starred.")
        jack = integer(int(key), 127)
        rows = [s for s in stars if s["module"] == index and s["block"] == jack]
        if value == -2:
            stars[:] = [s for s in stars if s not in rows]
            continue
        cc = "None" if value == -1 else integer(value, 127)
        if rows and rows[-1]["midi_cc"] == cc:
            continue
        if cc != "None" and any(s["midi_cc"] == cc for s in stars):
            raise ValueError(f"CC {cc} is already assigned.")
        if rows:
            rows[-1]["midi_cc"] = cc
        else:
            stars.append(dict(module=index, block=jack, midi_cc=cc))


def structural(patch, index, duplicate):
    modules, wires, stars = patch["modules"], patch["connections"], patch["starred"]
    module = modules[index]
    if duplicate:
        copy = deepcopy(module)
        place_module(modules, copy, module["page"])
        modules.insert(index + 1, copy)
        patch["colors"].insert(index + 1, patch["colors"][index])
        shift_connections(wires, index + 1, 1)
        for star in list(stars):
            if star["module"] > index:
                star["module"] += 1
            elif star["module"] == index:
                stars.append(dict(star, module=index + 1, midi_cc=first_cc(stars)))
    else:
        modules.pop(index)
        patch["colors"].pop(index)
        shift_connections(wires, index, -1)
        stars[:] = [s for s in stars if s["module"] != index]
        for star in stars:
            if star["module"] > index:
                star["module"] -= 1


def place_module(modules, module, page, skip=None):
    width = footprint(module)
    if width > 40:
        raise ValueError(f"This layout needs {width} pads. Choose settings that fit 40 pads.")
    if not width:
        raise ValueError("No compatible pad layout is available.")
    pages = [page] + [i for i in range(64) if i != page]
    spot = next(((p, start) for p in pages for start in range(41 - width)
                 if available(modules, p, start, width, skip)), None)
    if spot is None:
        raise ValueError("No free pads for this module.")
    page, start = spot
    module.update(page=page, position=list(range(start, start + width)))


def insert(patch, change):
    if "donor" in change:
        data = base64.b64decode(change["donor"], validate=True)
        if len(data) != 32768:
            raise ValueError("Invalid source patch.")
        source = PatchBinary(initialize_library=False).parse_data(data)
        resolve_offline_jacks(source["modules"], include_legacy=True)
        if not verified(source, data):
            raise ValueError("Cannot copy from a read-only patch.")
        index = integer(change["row"], len(source["modules"]) - 1)
        module = source["modules"][index]
        color = source["colors"][index]
    else:
        module = create(change["key"], change["values"])
        color = integer(change.get("raw", 1), 15)
        module["color"] = PatchBinary._get_color_name(color)
        module["name"] = name(change.get("name", ""))
    place_module(patch["modules"], module, integer(change.get("page", 0), 63))
    patch["modules"].append(module)
    patch["colors"].append(color)


def reorder(patch, row, dest):
    modules = patch["modules"]
    order = list(range(len(modules)))
    integer(dest, len(order) - 1)
    integer(row, len(order) - 1)
    order.insert(dest, order.pop(row))
    indices = {old: new for new, old in enumerate(order)}
    modules[:] = [modules[i] for i in order]
    patch["colors"] = [patch["colors"][i] for i in order]
    patch["connections"] = remap_connections(patch["connections"], lambda m, j: (indices[m], j))
    for star in patch["starred"]:
        star["module"] = indices[star["module"]]


def edit_page(patch, change):
    pages = patch["pages"]
    if change["op"] == "addPage":
        if len(pages) >= 64:
            raise ValueError("A patch can have at most 64 pages.")
        pages.append(f"Page {len(pages) + 1}")
        patch["page_name_count"] = len(pages)
    elif change["op"] == "removePage":
        if len(pages) <= 1 or any(m["page"] == len(pages) - 1 for m in patch["modules"]):
            raise ValueError("Only an empty final page can be removed. Keep at least one page.")
        pages.pop()
        patch["page_name_count"] = min(patch["page_name_count"], len(pages))
    else:
        index = integer(change["row"], len(pages) - 1)
        title = name(change["name"].strip())
        if pages[index] or title != f"Page {index + 1}":
            pages[index] = title
    patch["pages_count"] = len(pages)


def update_layout(patch, index, values, reset=False):
    modules = patch["modules"]
    old = modules[index]
    updated = configure(patch, index, values, reset)
    if updated is not old and "panel_key" not in old:
        width = footprint(updated)
        if not available(modules, old["page"], old["position"][0], width, old):
            place_module(modules, updated, old["page"], old)
    modules[index] = updated


def gain(change):
    raw = change["raw"]
    if change.get("extended") is True:
        if type(raw) is not int or not -20000 <= raw <= 20000:
            raise ValueError("Use a strength between −200% and 200%.")
        return raw
    return integer(raw, 11200)


def apply_change(patch, change, ports, knobs):
    modules, wires = patch["modules"], patch["connections"]
    op = change["op"]
    if op == "rename":
        patch["name"] = name(change["name"])
    elif op == "insert":
        insert(patch, change)
    elif op == "reorder":
        reorder(patch, change["row"], change["raw"])
    elif op in ("addPage", "removePage", "renamePage"):
        edit_page(patch, change)
    elif op in ("options", "reset"):
        index = integer(change["row"], len(modules) - 1)
        update_layout(patch, index, change["values"] if op == "options" else None, op == "reset")
    elif op in ("duplicate", "delete"):
        structural(patch, integer(change["row"], len(modules) - 1), op == "duplicate")
    elif op == "module":
        index = integer(change["row"], len(modules) - 1)
        module = modules[index]
        if "page" in change:
            page = integer(change["page"], 63)
            start = integer(change["position"], 39)
            width = footprint(module)
            if (page, start) != (module["page"], module["position"][0]):
                if not available(modules, page, start, width, module):
                    raise ValueError("Choose free pads that fit the whole module.")
                module.update(page=page, position=list(range(start, start + width)))
        edit_stars(patch["starred"], index, change.get("stars", {}), knobs)
        if change["name"] != module["name"]:
            module["name"] = name(change["name"])
        color = change["color"]
        if color != module["color"]:
            color_id = next(i for i in range(1, 16) if PatchBinary._get_color_name(i) == color)
            module.update(header_color_id=color_id, color=color)
            patch["colors"][index] = color_id
        for k, value in change["knobs"].items():
            if not any(x["module"] == index and x["index"] == int(k) for x in knobs):
                raise ValueError("Unknown knob layout.")
            module["parameters_raw"][int(k)] = integer(value, 65535)
        if "values" in change:
            update_layout(patch, index, change["values"])
    elif op == "connect":
        lookup = {port["key"]: port for port in ports}
        source, target = change["source"], change["target"]
        if source not in lookup or target not in lookup or not compatible(lookup[source], lookup[target]):
            raise ValueError("Choose matching audio or CV jacks.")
        if any(w["source"] == source and w["destination"] == target for w in wires):
            raise ValueError("That cable already exists.")
        wires.append(dict(source=source, destination=target, strength_raw=gain(change)))
    elif op in ("disconnect", "gain"):
        row = integer(change["row"], len(wires) - 1)
        if op == "disconnect":
            wires.pop(row)
        else:
            wires[row]["strength_raw"] = gain(change)
    else:
        raise ValueError("Unknown edit.")
    patch["meta"].update(n_connections=len(patch["connections"]), n_modules=len(modules), n_starred=len(patch["starred"]))


def verified(patch, image):
    try:
        return (all(m["size"] >= 14 + m["params"] for m in patch["modules"])
                and PatchEncoder(initialize_library=False).encode(patch) == image)
    except Exception:
        return False


def edit_patch(payload):
    from iPadOS.bridge.ipad_bridge import decode_patch
    request = json.loads(payload)
    image = base64.b64decode(request["data"], validate=True)
    details = json.loads(decode_patch(image))
    patch = PatchBinary(initialize_library=False).parse_data(image)
    resolve_offline_jacks(patch["modules"], include_legacy=True)
    ports, knobs = controls(patch["modules"])
    editable = verified(patch, image)
    if change := request.get("change"):
        if not editable:
            raise ValueError("This file cannot be re-encoded losslessly.")
        apply_change(patch, change, ports, knobs)
        try:
            image = bytes(PatchEncoder(initialize_library=False).encode(patch))
            updated = PatchBinary(initialize_library=False).parse_data(image)
            if not verified(updated, image):
                raise ValueError()
        except Exception as exc:
            raise ValueError("The edited patch cannot be stored safely in 32 KB.") from exc
        details = json.loads(decode_patch(image))
        patch = updated
        resolve_offline_jacks(patch["modules"], include_legacy=True)
        ports, knobs = controls(patch["modules"])
    nodes, links = diagram(ports, patch["connections"], len(patch["modules"]))
    return json.dumps(dict(configurations=[configuration(m) for m in patch["modules"]], data=base64.b64encode(image).decode(), details=details, editable=editable,
                           ports=ports, knobs=knobs, nodes=nodes, links=links))
