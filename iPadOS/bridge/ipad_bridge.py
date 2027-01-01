"""Small JSON boundary between the native iPad UI and the shared parser."""
import json
import struct
import base64
import io
import re
import unicodedata
import zipfile
import zlib

from zoia_lib.backend.patch_binary import PatchBinary
from zoia_lib.backend.patch_connections import connection_endpoints
from zoia_lib.backend.zoib_layouts import resolve_offline_jacks
from zoia_lib.backend.utilities import generate_blank_patch


def _module_details(module):
    positions = module["position"]
    options = module["options"]
    parameters = module["parameters"]
    if module.get("zoib_jacks"):
        positions = list(range(positions[0], positions[0] + len(module["blocks"])))
        knobs = [name for name, block in module["blocks"].items() if block["isParam"]]
        parameters = {name: raw / 65535 for name, raw in zip(knobs, module["parameters_raw"])}
        options = {name: values[module["options_binary"][i]]
                   for i, (name, values) in enumerate(module["zoib_options"])}
    return {
        "number": module["number"], "name": module["name"], "type": module["type"],
        "page": module["page"], "positions": [] if "panel_key" in module else positions,
        "color": module["color"], "parameters": parameters,
        "options": {k: str(v) for k, v in options.items()},
    }


def _routing(patch):
    modules = patch["modules"]

    def endpoint(index, jack):
        if not 0 <= index < len(modules):
            raise ValueError("Invalid module reference.")
        label = PatchBinary._get_block_name(modules[index]["blocks"], jack)
        return {"module": index, "jack": jack, "label": label.replace("_", " ")}

    cables = []
    for cable in patch["connections"]:
        source, target = connection_endpoints(cable)
        cables.append({"source": endpoint(*source), "target": endpoint(*target),
                       "strengthRaw": cable["strength_raw"]})
    stars = [{"point": endpoint(star["module"], star["block"]),
              "cc": None if star["midi_cc"] == "None" else star["midi_cc"]}
             for star in patch["starred"]]
    return {"cables": cables, "stars": stars}


def decode_patch(data):
    # Bound input before entering the desktop parser. More complete malformed
    # structure validation belongs in the shared binary layer.
    if len(data) != 32768:
        raise ValueError("Expected a 32 KB ZOIA patch (.bin).")
    words = struct.unpack_from("<I", data)[0]
    if not 9 <= words <= 8192:
        raise ValueError("The patch header contains an invalid size.")
    module_count = struct.unpack_from("<i", data, 20)[0]
    if not 0 <= module_count <= words:
        raise ValueError("The patch header contains an invalid module count.")
    try:
        patch = PatchBinary(initialize_library=False).parse_data(data)
        resolve_offline_jacks(patch["modules"], include_legacy=True)
        return json.dumps({
            "routing": _routing(patch),
            "name": patch["name"],
            "pages": patch["pages"],
            "connectionCount": patch["meta"]["n_connections"],
            "estimatedCPU": patch["meta"]["cpu"],
            "modules": [_module_details(module) for module in patch["modules"]],
        }, allow_nan=False)
    except Exception as exc:
        raise ValueError("This file could not be decoded as a ZOIA patch.") from exc


def patch_transaction(payload):
    from iPadOS.bridge.patch_editor import edit_patch
    return edit_patch(payload)


def _export_name(value, fallback):
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_-")[:64]
    return value or fallback


def export_bank(payload):
    """Return a ZIP containing all 64 slots, using unchanged patch bytes."""
    request = json.loads(payload)
    folder = _export_name(request["name"], "ZOIA_Bank")
    slots = {}
    for entry in request["entries"]:
        slot = entry["slot"]
        if type(slot) is not int or not 0 <= slot < 64 or slot in slots:
            raise ValueError("Bank slots must be unique numbers from 000 to 063.")
        data = base64.b64decode(entry["data"], validate=True)
        if len(data) != 32768:
            raise ValueError(f"Slot {slot:03d} does not contain a 32 KB patch.")
        # Normalize existing SD-card prefixes before adding the assigned slot.
        name = entry["filename"].replace("\\", "/").rsplit("/", 1)[-1]
        name = re.sub(r"\.bin$", "", name, flags=re.IGNORECASE)
        name = re.sub(r"^\d{3}_", "", name)
        name = re.sub(r"^zoia_", "", name, flags=re.IGNORECASE)
        slots[slot] = (_export_name(name, "patch"), data)
    if not slots:
        raise ValueError("Add at least one patch before exporting this bank.")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for slot in range(64):
            name, data = slots.get(slot, ("", generate_blank_patch()))
            archive.writestr(f"{folder}/{slot:03d}_zoia_{name}.bin", data)
    return output.getvalue()


def module_catalog(data):
    from iPadOS.bridge.module_catalog import catalog
    return catalog(data)


def import_archive(data):
    """Inspect in memory only. Never expand sample files or filesystem paths."""
    if len(data) > 32 * 1024 * 1024:
        raise ValueError("Choose a ZIP under 32 MB.")
    result = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            path = info.filename.replace("\\", "/").split("/")
            filename = path[-1]
            if "__MACOSX" in path or any(part.startswith(".") and part not in (".", "..") for part in path) or not filename.lower().endswith(".bin"):
                continue
            if len(result) >= 256:
                raise ValueError("Import at most 256 patches per ZIP.")
            payload = None
            if info.file_size == 32768 and info.compress_type in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
                try:
                    payload = base64.b64encode(archive.read(info)).decode()
                except (RuntimeError, zipfile.BadZipFile, OSError, EOFError, zlib.error):
                    pass
            result.append(dict(filename=filename, data=payload))
    if not result:
        raise ValueError("The ZIP contains no ZOIA patch files.")
    return json.dumps(result)
