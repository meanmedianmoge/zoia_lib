"""Transfer the active patch through the ZoiB host SDK."""

from contextlib import contextmanager
import ctypes as c
from ctypes.util import find_library
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import struct
import sys
from tempfile import mkstemp
from time import monotonic

from zoia_lib.backend import zoib_release
from zoia_lib.backend.zoib_layouts import matches_saved_jacks
from zoia_lib.backend.patch_binary import PatchBinary, ZOIB_MODULE_ID, custom_module_headers

PATCH_SIZE = 32768
ABI_VERSION = 5
OK, IO_ERROR, TIMEOUT = 0, 3, 4
BUSY, NOT_SUPPORTED, NO_SERVICE, BAD_VERSION = 5, 7, 18, 19
PATCH_METER = 8
STALE, RESTORED, LOST, SUPERSEDED = 8, 29, 30, 31
Z2_SIGNATURE = b"\xf0\x7d\x5a\x32"
CUSTOM_TYPE = 0x100

BytePointer = c.POINTER(c.c_uint8)
Send = c.CFUNCTYPE(c.c_int, c.c_void_p, BytePointer, c.c_size_t)
Receive = c.CFUNCTYPE(
    c.c_int, c.c_void_p, BytePointer, c.c_size_t, c.c_uint, c.POINTER(c.c_size_t)
)
Monotonic = c.CFUNCTYPE(c.c_int, c.c_void_p, c.POINTER(c.c_uint64))
Delay = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_uint)


class ZoibIO(c.Structure):
    _fields_ = [
        ("context", c.c_void_p),
        ("send", Send),
        ("receive", Receive),
        ("monotonic_ms", Monotonic),
        ("delay_ms", Delay),
    ]


class ZoibStatus(c.Structure):
    _fields_ = [
        ("version", c.c_char * 64), ("build_id", c.c_uint8 * 16), ("base_sha256", c.c_uint8 * 32),
        ("runtime_checksum", c.c_uint32), ("arena_start", c.c_uint32), ("arena_end", c.c_uint32),
        ("frames", c.c_uint32), ("errors", c.c_uint32), ("drops", c.c_uint32),
    ]


class ZoibLivePackage(c.Structure):
    _fields_ = [
        ("name", c.c_char * 64), ("kind", c.c_char * 64),
        ("base", c.c_uint32), ("size", c.c_uint32), ("checksum", c.c_uint32), ("crc", c.c_uint32),
    ]


PackageVisitor = c.CFUNCTYPE(c.c_int, c.c_void_p, c.POINTER(ZoibLivePackage))


class ZoibMetric(c.Structure):
    _fields_ = [
        ("package", c.c_char * 64), ("name", c.c_char * 64), ("value", c.c_char * 64),
        ("type", c.c_uint), ("instance", c.c_int), ("module", c.c_uint),
        ("page", c.c_uint), ("cell", c.c_uint), ("raw", c.c_uint32),
    ]


MetricVisitor = c.CFUNCTYPE(c.c_int, c.c_void_p, c.POINTER(ZoibMetric))


@dataclass(frozen=True)
class Metric:
    package: str
    name: str
    value: str
    location: tuple[int, int, int] | None = None


class ZoibBlob(c.Structure):
    _fields_ = [("bytes", BytePointer), ("size", c.c_size_t)]


class ZoibPackageInfo(c.Structure):
    _fields_ = [
        ("name", c.c_char * 64), ("kind", c.c_char * 64), ("build_id", c.c_uint8 * 16),
        ("size", c.c_uint32), ("image_size", c.c_uint32), ("checksum", c.c_uint32),
        ("crc", c.c_uint32), ("fixups", c.c_uint32), ("hooks", c.c_uint32),
    ]


class ZoibPackageInterface(c.Structure):
    _fields_ = [
        ("name", c.c_char * 64), ("version", c.c_uint16), ("slots", c.c_uint16), ("provided", c.c_int),
    ]


InterfaceVisitor = c.CFUNCTYPE(c.c_int, c.c_void_p, c.POINTER(ZoibPackageInterface))


class ZoibInstallItem(c.Structure):
    _fields_ = [("action", c.c_int), ("package", ZoibLivePackage)]


@dataclass(frozen=True)
class DeviceInfo:
    firmware: str
    build_id: str
    runtime_checksum: int
    packages: dict[str, int]
    inventory_error: str = ""
    metrics_available: bool = False

    @property
    def missing(self):
        if self.inventory_error:
            return []
        return [name for name in zoib_release.REQUIRED_PACKAGES if name not in self.packages]

    @property
    def different(self):
        return [name for name, crc in zoib_release.REQUIRED_PACKAGES.items()
                if name in self.packages and self.packages[name] != crc]

    @property
    def known_build(self):
        return self.build_id == zoib_release.BUILD_ID and self.firmware == zoib_release.BASE_VERSION


class ZoibObservation(c.Structure):
    _fields_ = [
        ("revision", c.c_uint32),
        ("values", c.c_uint32),
        ("slot", c.c_uint32),
        ("page", c.c_uint8),
        ("selected", c.c_uint8),
        ("focus", c.c_uint8 * 3),
        ("dsp_source", c.c_uint8),
        ("dsp_tenths", c.c_uint16),
    ]


class ZoibMeter(c.Structure):
    """Display only. This reply has no patch identity or edit guard."""
    _fields_ = [("slot", c.c_uint32), ("dsp_tenths", c.c_uint16), ("dsp_source", c.c_uint8)]


class ZoibOption(c.Structure):
    _fields_ = [
        ("name", c.c_char * 64), ("count", c.c_uint), ("named", c.c_int),
        ("choices", (c.c_char * 64) * 16),
    ]


class ZoibType(c.Structure):
    _fields_ = [
        ("name", c.c_char * 64), ("code", c.c_uint16), ("count", c.c_uint8),
        ("options", ZoibOption * 8),
    ]


class ZoibNode(c.Structure):
    _fields_ = [
        ("name", c.c_char * 64), ("id", c.c_uint32), ("code", c.c_uint16),
        ("page", c.c_uint8), ("key", c.c_uint8), ("color", c.c_uint8),
        ("options", c.c_uint8 * 8),
    ]


class ZoibJack(c.Structure):
    _fields_ = [
        ("name", c.c_char * 64), ("page", c.c_uint8), ("key", c.c_uint8),
        ("jack", c.c_uint8), ("input", c.c_uint8), ("audio", c.c_uint8),
    ]


class ZoibGraph(c.Structure):
    _fields_ = [
        ("revision", c.c_uint32), ("node_count", c.c_size_t),
        ("jack_count", c.c_size_t), ("wire_count", c.c_size_t),
        ("nodes", c.POINTER(ZoibNode)), ("jacks", c.POINTER(ZoibJack)),
        ("wires", c.c_void_p),
    ]


TypeVisitor = c.CFUNCTYPE(c.c_int, c.c_void_p, c.POINTER(ZoibType))
GraphVisitor = c.CFUNCTYPE(c.c_int, c.c_void_p, c.POINTER(ZoibGraph))


class DeviceBusy(RuntimeError):
    """The pedal replied but cannot handle the request yet."""


class PatchSendError(RuntimeError):
    def __init__(self, message, backup):
        super().__init__(message)
        self.backup = backup


def load_sdk():
    filename = {"darwin": "libzoib.dylib", "win32": "libzoib.dll"}.get(
        sys.platform, "libzoib.so"
    )
    local = Path(__file__).with_name("lib") / filename
    configured = os.environ.get("ZOIB_LIBRARY")
    if getattr(sys, "frozen", False):
        # PyInstaller places native dependencies beside the flattened modules.
        if not local.is_file():
            raise RuntimeError(f"Bundled {filename} is missing. Reinstall ZOIA Librarian.")
        library = str(local)
    elif configured:
        library = str(Path(configured).expanduser().resolve())
    else:
        library = str(local) if local.is_file() else find_library("zoib")
    if library is None:
        raise RuntimeError("libzoib is missing. Run python tools/build_libzoib.py from the Librarian source folder.")

    try:
        sdk = c.CDLL(library)
        sdk.zoib_abi_version.argtypes = []
        sdk.zoib_abi_version.restype = c.c_uint
        version = sdk.zoib_abi_version()
        if version != ABI_VERSION:
            raise RuntimeError(f"libzoib ABI {version} is installed. Patch transfers require ABI {ABI_VERSION}.")

        for name, result, args in (
            ("zoib_create", c.c_int, (c.POINTER(ZoibIO), c.c_uint, c.c_uint, c.POINTER(c.c_void_p))),
            ("zoib_destroy", None, (c.c_void_p,)),
            ("zoib_ping", c.c_int, (c.c_void_p,)),
            ("zoib_status", c.c_int, (c.c_void_p, c.POINTER(ZoibStatus))),
            ("zoib_packages", c.c_int, (c.c_void_p, PackageVisitor, c.c_void_p)),
            ("zoib_pkg_install", c.c_int, (c.c_void_p, c.POINTER(ZoibBlob), c.POINTER(ZoibInstallItem))),
            ("zoib_sd_create", c.c_int, (c.c_void_p, c.POINTER(c.c_void_p))),
            ("zoib_sd_destroy", None, (c.c_void_p,)),
            ("zoib_sd_get", c.c_int, (c.c_void_p, c.c_char_p, BytePointer, c.c_size_t, c.POINTER(c.c_size_t))),
            ("zoib_sd_put", c.c_int, (c.c_void_p, c.c_char_p, BytePointer, c.c_size_t, c.c_int, c.POINTER(c.c_size_t))),
            ("zoib_patch_create", c.c_int, (c.c_void_p, c.POINTER(c.c_void_p))),
            ("zoib_patch_destroy", None, (c.c_void_p,)),
            ("zoib_patch_get", c.c_int, (c.c_void_p, BytePointer, c.c_size_t)),
            ("zoib_patch_types", c.c_int, (c.c_void_p, TypeVisitor, c.c_void_p)),
            ("zoib_patch_graph", c.c_int, (c.c_void_p, GraphVisitor, c.c_void_p)),
            ("zoib_patch_put", c.c_int, (c.c_void_p, BytePointer, c.c_size_t)),
            ("zoib_patch_observe", c.c_int, (c.c_void_p, c.POINTER(ZoibObservation))),
            ("zoib_strerror", c.c_char_p, (c.c_int,)),
        ):
            function = getattr(sdk, name)
            function.argtypes = args
            function.restype = result
        # Earlier ABI 5 libraries support editing but predate package metrics.
        if hasattr(sdk, "zoib_pkg_info_with_interfaces"):
            sdk.zoib_pkg_info_with_interfaces.argtypes = (
                c.POINTER(ZoibBlob), c.POINTER(ZoibPackageInfo), InterfaceVisitor, c.c_void_p,
            )
            sdk.zoib_pkg_info_with_interfaces.restype = c.c_int
        if hasattr(sdk, "zoib_metrics"):
            sdk.zoib_metrics.argtypes = (c.c_void_p, c.c_char_p, MetricVisitor, c.c_void_p)
            sdk.zoib_metrics.restype = c.c_int
    except (OSError, AttributeError) as error:
        raise RuntimeError(f"Could not load libzoib from {library}: {error}") from error
    return sdk


@contextmanager
def _monitor_session(connection, cancelled, *, timeout_ms=500, attempts=3, ping=True):
    if connection.input is None or connection.output is None:
        raise RuntimeError("Connect both MIDI ports before transferring a patch.")

    sdk = load_sdk()
    midi_error = None

    @Send
    def send(_context, data, length):
        nonlocal midi_error
        if cancelled.is_set():
            return IO_ERROR
        try:
            connection.send_sysex(data[:length])
        except Exception as error:
            midi_error = error
            return IO_ERROR
        return OK

    @Receive
    def receive(_context, buffer, capacity, timeout_ms, count):
        nonlocal midi_error
        deadline = monotonic() + timeout_ms / 1000
        try:
            while not cancelled.is_set():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return TIMEOUT
                entry = next(connection.receive(), None)
                if entry is None:
                    cancelled.wait(min(remaining, 0.002))
                    continue
                message = bytes(entry[0])
                # RtMidi supplies complete SysEx messages. Leave other MIDI out
                # of the SDK callback buffer, including unrelated large SysEx.
                if message.startswith(Z2_SIGNATURE) and len(message) <= capacity:
                    c.memmove(buffer, message, len(message))
                    count[0] = len(message)
                    return OK
        except Exception as error:
            midi_error = error
        return IO_ERROR

    @Monotonic
    def monotonic_ms(_context, out):
        out[0] = int(monotonic() * 1000)
        return OK

    @Delay
    def delay_ms(_context, milliseconds):
        return IO_ERROR if cancelled.wait(milliseconds / 1000) else OK

    def check(result, operation, *, monitor=False, sd=False):
        if cancelled.is_set():
            raise RuntimeError("Patch transfer cancelled.")
        if midi_error is not None:
            raise RuntimeError(f"MIDI communication failed: {midi_error}") from midi_error
        if result == OK:
            return
        if sd:
            if result in (NO_SERVICE, BAD_VERSION, 10, 11):
                raise RuntimeError("SD access requires compatible SdMidi and ZBase packages. See Getting Started.")
            if result in (15, 23):
                raise RuntimeError("SD access stopped. Check the card and reboot before retrying.")
            if result == 21:
                raise RuntimeError("Card unavailable. Boot with the FAT32 card inserted and stay out of the SD menu.")
        if result == NO_SERVICE:
            if monitor:
                raise RuntimeError("ZoiB Monitor is unavailable. Check monitor.zpk on the SD card and reboot.")
            raise RuntimeError("ZoiB PatchMid is unavailable. Load ZBase and PatchMid on ZOIA.")
        if result == BAD_VERSION:
            service = "Monitor" if monitor else "PatchMid"
            raise RuntimeError(
                f"Incompatible {service} MIDI protocol. "
                "Use matching Monitor, ZBase and PatchMid packages from Getting Started."
            )
        if result == BUSY:
            raise DeviceBusy("ZOIA is busy. Return to the patch grid and try again.")
        if result in (STALE, SUPERSEDED):
            raise RuntimeError("The active patch changed during the transfer. Check the pedal before trying again.")
        if result == RESTORED:
            raise RuntimeError("ZOIA restored the previous live patch after the load failed. DSP and Undo were reset.")
        if result == LOST:
            raise RuntimeError("ZOIA could not restore the previous live patch. Reload a stored patch before saving.")
        if result == TIMEOUT and operation == "Detecting ZoiB":
            raise RuntimeError(
                "No response from ZoiB. Check both MIDI cables, SysEx support and monitor.zpk. "
                "Stock firmware supports MIDI Test only."
            )
        detail = sdk.zoib_strerror(result).decode("utf-8", errors="replace")
        raise RuntimeError(f"{operation} failed: {detail} ({result}).")

    callbacks = ZoibIO(None, send, receive, monotonic_ms, delay_ms)
    session = c.c_void_p()
    try:
        check(sdk.zoib_create(c.byref(callbacks), timeout_ms, attempts, c.byref(session)), "Creating MIDI session")
        if ping:
            check(sdk.zoib_ping(session), "Detecting ZoiB", monitor=True)
        yield sdk, session, check
    finally:
        sdk.zoib_destroy(session)


@contextmanager
def _patch_session(connection, cancelled, **options):
    """Use attempts=1 for writes. The SDK can resend a request on receive timeout."""
    with _monitor_session(connection, cancelled, **options) as (sdk, session, check):
        patch = c.c_void_p()
        try:
            check(sdk.zoib_patch_create(session, c.byref(patch)), "Creating patch session")
            yield sdk, patch, check
        finally:
            sdk.zoib_patch_destroy(patch)


def read_device_info(connection, cancelled):
    """Query Monitor independently of PatchMid so missing patch services can be diagnosed."""
    with _monitor_session(connection, cancelled, timeout_ms=350, attempts=2) as (sdk, session, check):
        return _device_info(sdk, session, check, cancelled)


def _device_info(sdk, session, check, cancelled):
    packages = {}

    @PackageVisitor
    def visit(_context, pointer):
        entry = pointer.contents
        packages[entry.name.decode("ascii", "replace")] = entry.crc
        return OK

    status = ZoibStatus()
    check(sdk.zoib_status(session, c.byref(status)), "Reading ZoiB firmware", monitor=True)
    version = status.version.decode("ascii")
    firmware = f"{int(version[:2])}.{version[2:]}"
    error = ""
    try:
        check(sdk.zoib_packages(session, visit, None), "Reading active packages", monitor=True)
    except RuntimeError as exc:
        if cancelled.is_set():
            raise
        # A partial inventory cannot establish which packages are missing.
        packages.clear()
        error = str(exc)
    return DeviceInfo(firmware, bytes(status.build_id).hex(), status.runtime_checksum,
                      packages, error, metrics_available=hasattr(sdk, "zoib_metrics"))


def read_metrics(connection, cancelled, query=None):
    """Read a single snapshot. Module readings can require a full graph scan."""
    rows = []

    @MetricVisitor
    def visit(_context, pointer):
        if cancelled.is_set():
            return IO_ERROR
        item = pointer.contents
        location = (item.module, item.page, item.cell) if item.instance else None
        # The SDK owns this row and formats signed heap indices and error codes.
        rows.append(Metric(item.package.decode("ascii", "replace"), item.name.decode("ascii", "replace"),
                           item.value.decode("ascii", "replace"), location))
        return OK

    with _monitor_session(connection, cancelled) as (sdk, session, check):
        if not hasattr(sdk, "zoib_metrics"):
            raise RuntimeError(f"Package metrics require the ZoiB {zoib_release.VERSION} desktop library.")
        pattern = query.encode("ascii") if query else None
        check(sdk.zoib_metrics(session, pattern, visit, None), "Reading package metrics")
    return rows


def _get_patch(sdk, patch, check):
    image = (c.c_uint8 * PATCH_SIZE)()
    check(sdk.zoib_patch_get(patch, image, len(image)), "Reading patch")
    return bytes(image)


def read_patch(connection, cancelled):
    """Return a native patch image while the caller owns the MIDI input stream."""
    with _patch_session(connection, cancelled) as session:
        return _get_patch(*session)


def _custom_catalog(sdk, patch, check, *, stock=None):
    catalog = {}

    @TypeVisitor
    def visit(_context, pointer):
        entry = pointer.contents
        if entry.code < CUSTOM_TYPE:
            if stock is not None:
                stock[entry.code] = [o.count for o in entry.options[:entry.count]]
            return OK
        options = []
        for option in entry.options[:entry.count]:
            if option.named:
                choices = [label.value.decode("utf-8", "replace") for label in option.choices[:option.count]]
            else:
                choices = [str(i) for i in range(option.count)]
            options.append((option.name.decode("utf-8", "replace"), choices))
        catalog[entry.code - CUSTOM_TYPE] = {
            "name": entry.name.decode("utf-8", "replace"), "options": options,
        }
        return OK

    check(sdk.zoib_patch_types(patch, visit, None), "Reading ZoiB module catalog")
    return catalog


def _copy_custom_jacks(graph, nodes):
    for node in graph.nodes[:graph.node_count]:
        if node.code >= CUSTOM_TYPE:
            nodes[node.page, node.key] = (node.code - CUSTOM_TYPE, list(node.options), {})
    for jack in graph.jacks[:graph.jack_count]:
        node = nodes.get((jack.page, jack.key))
        if node is None:
            continue
        direction = "in" if jack.input else "out"
        signal = "audio" if jack.audio else "cv"
        name = jack.name.decode("utf-8", "replace") or direction
        node[2][f"{name} [{jack.jack}]"] = {
            "type": f"{signal}_{direction}", "position": jack.jack,
            "isParam": bool(jack.input and not jack.audio),
        }


def _custom_jacks(sdk, patch, check):
    # All graph pointers expire when the SDK visitor returns.
    nodes = {}
    revision = None

    @GraphVisitor
    def visit(_context, pointer):
        nonlocal revision
        graph = pointer.contents
        revision = graph.revision
        _copy_custom_jacks(graph, nodes)
        return OK

    check(sdk.zoib_patch_graph(patch, visit, None), "Reading ZoiB patch points")
    if _patch_state(sdk, patch, check)[1] != revision:
        raise RuntimeError("The active patch changed while reading patch points.")
    return nodes


def _apply_custom_jacks(module, nodes):
    address = (module["page"], module["position"][0])
    node = nodes.get(address)
    if not node or node[:2] != (module["function_id"], module["options_binary"]):
        return
    blocks = node[2]
    # PATCHMID has no missing flag. As in libzoib, match the proxy's one
    # fixed jack, since the user can rename the node. The catalog can
    # already contain the restored package while this instance is stale.
    if len(blocks) == 1 and blocks.get("unknown fn [0]", {}).get("type") == "cv_in":
        module["zoib_placeholder"] = True
        return
    if not matches_saved_jacks(module, blocks):
        return
    module["blocks"] = blocks
    module["zoib_jacks"] = True


def _custom_grid_warning(modules):
    """Only a matched live graph tells us the width of a custom module."""
    starts = {(m["page"], m["position"][0]): m for m in modules if "panel_key" not in m}
    for (page, start), module in starts.items():
        if not module.get("zoib_jacks"):
            continue
        # Enabled jacks occupy consecutive cells even when their saved IDs have gaps.
        end = start + len(module["blocks"])
        for key in range(start + 1, min(end, 40)):
            other = starts.get((page, key))
            if other:
                return (f"{module['type']} overlaps {other['type']} on page {page + 1}, "
                        f"row {key // 8 + 1}, column {key % 8 + 1}. "
                        "One block may hide the other on the grid.")
        if end > 40:
            return f"{module['type']} extends past the end of page {page + 1}. Check the layout before saving."
    return ""


def read_editor_patch(connection, cancelled):
    """Download an editable snapshot and best-effort, document-local metadata."""
    with _patch_session(connection, cancelled) as session:
        # A document may only start incremental edits from a stable read.
        # Keep ordinary reads available on devices without observation support.
        try:
            before = _patch_state(*session)
        except RuntimeError:
            if cancelled.is_set():
                raise
            before = None
        return _editor_snapshot(session, cancelled, before)


def _editor_snapshot(session, cancelled, before, custom_jacks=None):
    """A module edit already has a graph for this revision. Reuse its copied jacks."""
    document = PatchBinary().parse_data(_get_patch(*session))
    custom = [m for m in document["modules"] if m["mod_idx"] == ZOIB_MODULE_ID]
    missing = set()
    available = []
    try:
        # PatchMid omits stock types that cannot be inserted live.
        stock = {}
        catalog = _custom_catalog(*session, stock=stock)
        document["zoib_stock_types"] = list(stock)
        document["zoib_option_counts"] = stock
        document["zoib_catalog"] = catalog
        for module in custom:
            fid = module["function_id"]
            if fid not in catalog:
                missing.add(fid)
                module["zoib_placeholder"] = True
                continue
            module["type"] = catalog[fid]["name"]
            module["zoib_options"] = catalog[fid]["options"]
            available.append(module)
        if available:
            nodes = custom_jacks if custom_jacks is not None else _custom_jacks(*session)
            for module in available:
                _apply_custom_jacks(module, nodes)
                if module.get("zoib_placeholder"):
                    module.pop("zoib_options")
            if any(not m.get("zoib_jacks") for m in available):
                document["zoib_warning"] = "Some custom patch points did not match the snapshot."
    except RuntimeError as error:
        if cancelled.is_set():
            raise
        document["zoib_warning"] = str(error)

    placeholders = {m["function_id"] for m in custom if m.get("zoib_placeholder")}
    if placeholders:
        labels = ", ".join(zoib_release.module_label(fid) for fid in sorted(placeholders))
        recovery = (zoib_release.MODULE_RECOVERY if missing else
                    "The modules are available now. Reload the original patch on ZOIA.")
        document["zoib_warning"] = (
            f"“unknown fn” placeholder for {labels}. Don’t save this patch. "
            f"Saving may lose connections. {recovery} Use Read From ZOIA again."
        )
    conflicts = zoib_release.module_conflicts(
        {m["function_id"] for m in available}, document.get("zoib_catalog", {})
    )
    warnings = (conflicts, document.get("zoib_warning"), _custom_grid_warning(document["modules"]))
    if any(warnings):
        document["zoib_warning"] = " ".join(filter(None, warnings))
    if before and not document.get("zoib_warning"):
        try:
            if _patch_state(*session) == before:
                document["zoib_state"] = before
        except RuntimeError:
            if cancelled.is_set():
                raise
    return document


def _observe(sdk, patch, check):
    observation = ZoibObservation()
    check(sdk.zoib_patch_observe(patch, c.byref(observation)), "Checking the active patch")
    return observation


def _patch_state(sdk, patch, check):
    observation = _observe(sdk, patch, check)
    return observation.slot, observation.revision, observation.values


def read_active_status(connection, cancelled, *, probe=False, fast=False):
    """Negotiate once on connect. Never silently fall back during fast polling."""
    with _patch_session(connection, cancelled, timeout_ms=250, attempts=1, ping=not fast) as session:
        sdk, patch, check = session
        if probe and hasattr(sdk, "zoib_patch_meter"):
            features = c.c_uint32()
            sdk.zoib_patch_features.argtypes = (c.c_void_p, c.POINTER(c.c_uint32))
            result = sdk.zoib_patch_features(patch, c.byref(features))
            if result != NOT_SUPPORTED:  # Older PatchMid may not implement FEATURES.
                check(result, "Checking meter support")
                fast = bool(features.value & PATCH_METER)
        if fast:
            reading = ZoibMeter()
            sdk.zoib_patch_meter.argtypes = (c.c_void_p, c.POINTER(ZoibMeter))
            check(sdk.zoib_patch_meter(patch, c.byref(reading)), "Reading slot and DSP")
            return reading
        return _observe(*session)


def read_active_slot(connection, cancelled):
    return read_active_status(connection, cancelled).slot


def _used_patch_bytes(image):
    if len(image) != PATCH_SIZE:
        raise ValueError("A native ZOIA patch must be 32,768 bytes.")
    used = 4 * int.from_bytes(image[:4], "little")
    if not 32 <= used < PATCH_SIZE:
        raise ValueError("The patch has an invalid native file length.")
    return used


def _snapshot_configuration(image):
    """Compare saved fields outside module-private data, as ZoiB does at commit."""
    used = _used_patch_bytes(image)
    module_count = struct.unpack_from("<I", image, 20)[0]
    position = 24
    start = 0
    fields = bytearray()
    for _ in range(module_count):
        if position + 56 > used:
            raise ValueError("The pedal snapshot has an invalid module record.")
        words, knobs, private_bytes = struct.unpack_from("<I20xII", image, position)
        end = position + words * 4
        private_start = position + (10 + knobs) * 4
        private_end = private_start + (private_bytes + 3) // 4 * 4
        if not private_end + 16 <= end <= used:
            raise ValueError("The pedal snapshot has an invalid module record.")
        if private_bytes:
            fields.extend(image[start:private_start])
            start = private_end
        position = end
    fields.extend(image[start:used])
    return bytes(fields)


def _save_backup(image, directory, slot):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    handle, filename = mkstemp(prefix=f"ZOIA-slot-{slot:03d}-{timestamp}-", suffix=".bin", dir=directory)
    path = Path(filename)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(image)
            file.flush()
            os.fsync(file.fileno())
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path


def _check_custom_modules(ids, catalog, expected):
    for fid in sorted(ids):
        if fid not in catalog:
            raise RuntimeError(
                f"{zoib_release.module_label(fid)} is not active on ZOIA. "
                "Restore the package in /ZOIB/ and choose “Load modules from SD” or reboot before retrying."
            )
        if expected is not None:
            if expected.get(fid) != catalog[fid]:
                raise RuntimeError(
                    f"Custom module #{fid} was unavailable or its name or options changed. "
                    "Check the loaded packages and reopen the original patch."
                )
    if expected is None:
        conflicts = zoib_release.module_conflicts(ids, catalog)
        if conflicts:
            raise RuntimeError(f"{conflicts} Check which package should be loaded before retrying.")


def send_patch(connection, cancelled, image, backup_directory, confirm, *, expected_catalog=None):
    """Back up the current patch and send only after confirm accepts that backup."""
    _used_patch_bytes(image)
    headers = list(custom_module_headers(image))
    ids = {options[7] for options, _ in headers}
    with _patch_session(connection, cancelled, attempts=1) as session:
        state = _patch_state(*session)
        original = _get_patch(*session)
        configuration = _snapshot_configuration(original)
        if _patch_state(*session) != state:
            raise RuntimeError("The active patch changed while backing it up. Try again from the patch grid.")
        slot = state[0]
        backup = _save_backup(original, backup_directory, slot)
        if cancelled.is_set() or not confirm(backup, slot) or cancelled.is_set():
            return None

        if ids:
            # The user may have switched devices or packages since opening the editor.
            catalog = _custom_catalog(*session)
            _check_custom_modules(ids, catalog, expected_catalog)
            # Files opened offline have no originating device catalog. Guard
            # incompatible layouts before sending any bytes to the pedal.
            for options, knobs in headers:
                fid = options[7]
                entry = catalog[fid]
                if fid == 17 and entry["name"] == "Buffer" and knobs:
                    raise RuntimeError("Module #17 has controls that Buffer cannot load. "
                                       "Check for an older Slope Filter before sending.")
                if fid == 4 and entry["name"] == "Sync LFO" and any(options[5:7]):
                    if len(entry["options"]) < 7:
                        raise RuntimeError("This Sync LFO package lacks phase and swing inputs.")
        if _patch_state(*session) != state:
            raise RuntimeError("The active patch changed after the backup. Start a new Send to ZOIA.")
        current = _get_patch(*session)
        if _patch_state(*session) != state or _snapshot_configuration(current) != configuration:
            raise RuntimeError("The active patch changed after the backup. Start a new Send to ZOIA.")
        # Some modules serialize changing playback data. Preserve the most
        # recent bytes as well as the exact backup shown at confirmation.
        if current != original:
            backup = _save_backup(current, backup_directory, slot)

        sdk, patch, check = session
        data = (c.c_uint8 * PATCH_SIZE).from_buffer_copy(image)
        try:
            check(sdk.zoib_patch_put(patch, data, len(data)), "Sending patch")
        except RuntimeError as error:
            raise PatchSendError(f"{error}\nCheck the pedal before sending again.", backup) from error
        return backup
