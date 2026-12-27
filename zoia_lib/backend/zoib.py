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
from zoia_lib.backend.patch_binary import PatchBinary, ZOIB_MODULE_ID

PATCH_SIZE = 32768
ABI_VERSION = 5
OK, IO_ERROR, TIMEOUT = 0, 3, 4
BUSY, NO_SERVICE, BAD_VERSION = 5, 18, 19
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


class ZoibBlob(c.Structure):
    _fields_ = [("bytes", BytePointer), ("size", c.c_size_t)]


class ZoibInstallItem(c.Structure):
    _fields_ = [("action", c.c_int), ("package", ZoibLivePackage)]


@dataclass(frozen=True)
class DeviceInfo:
    firmware: str
    build_id: str
    runtime_checksum: int
    packages: dict[str, int]
    inventory_error: str = ""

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
    except (OSError, AttributeError) as error:
        raise RuntimeError(f"Could not load libzoib from {library}: {error}") from error
    return sdk


@contextmanager
def _monitor_session(connection, cancelled, *, timeout_ms=500, attempts=3):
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
            raise RuntimeError("ZoiB PatchMid is unavailable. Load the Patch and PatchMid packages on ZOIA.")
        if result == BAD_VERSION:
            service = "Monitor" if monitor else "PatchMid"
            raise RuntimeError(
                f"Incompatible {service} MIDI protocol. "
                "Use matching Monitor, Patch and PatchMid packages from Getting Started."
            )
        if result == BUSY:
            raise RuntimeError("ZOIA is busy. Return to the patch grid and try again.")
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
        check(sdk.zoib_ping(session), "Detecting ZoiB", monitor=True)
        yield sdk, session, check
    finally:
        sdk.zoib_destroy(session)


@contextmanager
def _patch_session(connection, cancelled, **options):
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
    return DeviceInfo(firmware, bytes(status.build_id).hex(), status.runtime_checksum, packages, error)


def _get_patch(sdk, patch, check):
    image = (c.c_uint8 * PATCH_SIZE)()
    check(sdk.zoib_patch_get(patch, image, len(image)), "Reading patch")
    return bytes(image)


def read_patch(connection, cancelled):
    """Return a native patch image while the caller owns the MIDI input stream."""
    with _patch_session(connection, cancelled) as session:
        return _get_patch(*session)


def _custom_catalog(sdk, patch, check):
    catalog = {}

    @TypeVisitor
    def visit(_context, pointer):
        entry = pointer.contents
        if entry.code < CUSTOM_TYPE:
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


def _custom_jacks(sdk, patch, check):
    # All graph pointers expire when the SDK visitor returns.
    nodes = {}
    revision = None

    @GraphVisitor
    def visit(_context, pointer):
        nonlocal revision
        graph = pointer.contents
        revision = graph.revision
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
        return OK

    check(sdk.zoib_patch_graph(patch, visit, None), "Reading ZoiB patch points")
    if _patch_state(sdk, patch, check)[1] != revision:
        raise RuntimeError("The active patch changed while reading patch points.")
    return nodes


def read_editor_patch(connection, cancelled):
    """Download an editable snapshot and best-effort, document-local metadata."""
    with _patch_session(connection, cancelled) as session:
        document = PatchBinary().parse_data(_get_patch(*session))
        custom = [m for m in document["modules"] if m["mod_idx"] == ZOIB_MODULE_ID]
        try:
            catalog = _custom_catalog(*session)
            document["zoib_catalog"] = catalog
            for module in custom:
                entry = catalog.get(module["function_id"])
                if entry:
                    module["type"] = entry["name"]
                    module["zoib_options"] = entry["options"]
            if custom:
                nodes = _custom_jacks(*session)
                for module in custom:
                    address = (module["page"], module["position"][0])
                    node = nodes.get(address)
                    if not node or node[:2] != (module["function_id"], module["options_binary"]):
                        continue
                    blocks = node[2]
                    if sum(b["isParam"] for b in blocks.values()) != module["params"]:
                        continue
                    # Keep every saved cable endpoint and starred control identifiable.
                    ports = {(b["position"], b["type"].split("_")[-1]): b for b in blocks.values()}
                    if any((b["position"], b["type"]) not in ports or
                           (b["isParam"] and not ports[b["position"], b["type"]]["isParam"])
                           for b in module["blocks"].values()):
                        continue
                    module["blocks"] = blocks
                    module["zoib_jacks"] = True
                if any(not m.get("zoib_jacks") for m in custom):
                    document["zoib_warning"] = "Some custom patch points did not match the snapshot."
        except RuntimeError as error:
            if cancelled.is_set():
                raise
            document["zoib_warning"] = str(error)
        return document


def _patch_state(sdk, patch, check):
    observation = ZoibObservation()
    check(sdk.zoib_patch_observe(patch, c.byref(observation)), "Checking the active patch")
    return observation.slot, observation.revision, observation.values


def read_active_slot(connection, cancelled):
    """Read the current slot without downloading the patch."""
    with _patch_session(connection, cancelled, timeout_ms=250, attempts=1) as session:
        return _patch_state(*session)[0]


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


def send_patch(connection, cancelled, image, backup_directory, confirm):
    """Back up the current patch and send only after confirm accepts that backup."""
    _used_patch_bytes(image)
    with _patch_session(connection, cancelled) as session:
        state = _patch_state(*session)
        original = _get_patch(*session)
        configuration = _snapshot_configuration(original)
        if _patch_state(*session) != state:
            raise RuntimeError("The active patch changed while backing it up. Try again from the patch grid.")
        slot = state[0]
        backup = _save_backup(original, backup_directory, slot)
        if cancelled.is_set() or not confirm(backup, slot) or cancelled.is_set():
            return None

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
