"""Install required Live Editor services or selected extras over ZoiB MIDI."""

import ctypes as c
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp
from zlib import crc32

import requests

from zoia_lib.backend import zoib, zoib_release as release

NOT_FOUND = 6
MAX_ARCHIVE = 2 * 1024 * 1024
MAX_PACKAGE = 1024 * 1024


@dataclass(frozen=True)
class PackageInstall:
    device: zoib.DeviceInfo
    # None selects a temporary installation with no SD access.
    backup_root: Path | None
    archive: Path | None = None
    # Only an explicit baseline request (None) can touch required packages.
    extras: tuple[str, ...] | None = None
    pedal_confirmed: bool = False

    def targets(self):
        if self.extras is None:
            return tuple(release.REQUIRED_PACKAGES)
        if not self.extras or any(name not in release.EXTRAS for name in self.extras):
            raise ValueError("Select one or more optional packages from this release.")
        if not self.pedal_confirmed and any(release.EXTRAS[n].group == release.PEDAL for n in self.extras):
            raise ValueError("Confirm a ZOIA pedal before installing pedal-only modules.")
        reason = extras_unavailable_reason(self.device)
        if reason:
            raise RuntimeError(reason)
        return tuple(name for name in release.EXTRAS if name in self.extras)


def unavailable_reason(info):
    if not info or info.inventory_error or "MONITOR" not in info.packages:
        return "MIDI installation needs a working Monitor and a complete package list."
    if not info.known_build or info.runtime_checksum != release.RUNTIME_CHECKSUM:
        return f"MIDI installation requires ZoiB {release.VERSION} firmware and boot.zbx. See Getting Started."
    if "PATCH" in info.packages:
        return "Back up and remove standalone PATCH.ZPK from /ZOIB/ and reboot before installing PatchMid."
    return ""


def extras_unavailable_reason(info):
    reason = unavailable_reason(info)
    if reason:
        return reason
    if any(name in info.missing or name in info.different for name in ("ZBASE", "MONITOR")):
        return "Install matching ZBase and Monitor first, then check again."
    return ""


def _release_files(archive, names):
    if archive and archive.is_file():
        with archive.open("rb") as stream:
            data = stream.read(MAX_ARCHIVE + 1)
    else:
        data = bytearray()
        with requests.get(release.DOWNLOAD_URL, stream=True, timeout=(5, 20)) as response:
            response.raise_for_status()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > MAX_ARCHIVE:
                    raise ValueError("The ZoiB download exceeds the expected size.")
    with release.verified_archive(data) as bundle:
        boot = bundle.read(f"{release.ARCHIVE}/sdcard/zoib/boot.zbx")
        packages = {name: bundle.read(release.package_path(name)) for name in names}
    return boot, packages


def _buffer(data):
    return (c.c_uint8 * len(data)).from_buffer_copy(data)


def _interfaces(sdk, name, data):
    inspect = getattr(sdk, "zoib_pkg_info_with_interfaces", None)
    if inspect is None:
        raise RuntimeError("Package checks require the updated Librarian SDK. Rebuild or update libzoib.")
    records = []

    @zoib.InterfaceVisitor
    def collect(_, pointer):
        item = pointer.contents
        records.append((item.name, item.version, item.slots, bool(item.provided)))
        return zoib.OK

    blob = zoib.ZoibBlob(_buffer(data), len(data))
    info = zoib.ZoibPackageInfo()
    if (inspect(c.byref(blob), c.byref(info), collect, None) != zoib.OK
            or info.name != name.encode() or bytes(info.build_id).hex() != release.BUILD_ID
            or info.crc != release.PACKAGES[name].crc):
        raise RuntimeError(f"Cannot verify {name}.ZPK against ZoiB {release.VERSION}.")
    return [(key.decode("ascii"), version, slots, provided) for key, version, slots, provided in records]


# Built into the pinned boot.zbx. These are the only providers outside ZPKs.
_BUILTINS = {"INSTALL": (4, 4), "SCHED": (1, 3), "SDLOAD": (1, 1)}


def _dependencies(contracts, active, sequence):
    """Check exact interfaces in load order. Return external files needed at boot."""
    available = {key: (abi, None) for key, abi in _BUILTINS.items()}
    external = set()

    def publish(name):
        for key, version, slots, provided in contracts[name]:
            if provided:
                if key in available:
                    raise RuntimeError(f"{name} duplicates the {key} interface.")
                available[key] = ((version, slots), name)

    for name in contracts:
        if name not in sequence and active.get(name) == release.PACKAGES[name].crc:
            publish(name)
    for name in sequence:
        for key, version, slots, provided in contracts[name]:
            if provided:
                continue
            abi, owner = available.get(key, (None, None))
            if abi != (version, slots):
                raise RuntimeError(
                    f"{name} needs {key} v{version} ({slots} slots). "
                    "Install the matching provider first and check the device again."
                )
            if owner and owner not in sequence:
                external.add(owner)
        publish(name)
    return sorted(external)


def _sync_card(sdk, sd, check, boot, packages, targets, root, progress, providers=()):
    def read(filename):
        received = c.c_size_t()
        data = (c.c_uint8 * MAX_PACKAGE)()
        result = sdk.zoib_sd_get(sd, filename.encode(), data, len(data), c.byref(received))
        if result == NOT_FOUND:
            return None
        check(result, f"Reading {filename}", sd=True)
        return bytes(data[:received.value])

    progress("Checking /ZOIB/BOOT.ZBX on the card…")
    if read("BOOT.ZBX") != boot:
        raise RuntimeError("Missing or different boot.zbx. Use Getting Started to update the card as a set.")

    if "PATCHMID" in targets and read("PATCH.ZPK") is not None:
        raise RuntimeError("Back up and remove standalone PATCH.ZPK from /ZOIB/ before installing PatchMid.")

    # Active providers can be RAM-only or differ from the next boot.
    for name in providers:
        if read(f"{name}.ZPK") != packages[name]:
            raise RuntimeError(f"Missing or different {name}.ZPK on the card. Update it before installing extras.")

    # A replace truncates immediately. Read and back up every changed file
    # before starting the first write, even if the device reports it inactive.
    backup = None
    changes = []
    for name in targets:
        filename = f"{name}.ZPK"
        progress(f"Checking /ZOIB/{filename}…")
        prior = read(filename)
        if prior == packages[name]:
            continue
        if prior is not None:
            if backup is None:
                root.mkdir(parents=True, exist_ok=True)
                backup = Path(mkdtemp(prefix="ZoiB-", dir=root))
            (backup / filename).write_bytes(prior)
        changes.append((filename, packages[name], prior is not None))

    location = f" Backups saved in {backup}." if backup else ""
    for index, (filename, data, replace) in enumerate(changes, 1):
        try:
            progress(f"Writing {filename} ({index} of {len(changes)})… Keep ZOIA powered on.")
            count = c.c_size_t()
            check(sdk.zoib_sd_put(sd, filename.encode(), _buffer(data), len(data),
                                  int(replace), c.byref(count)), f"Writing {filename}", sd=True)
            progress(f"Verifying {filename} ({index} of {len(changes)})…")
            if count.value != len(data) or read(filename) != data:
                raise RuntimeError("The file did not verify.")
        except RuntimeError as error:
            raise RuntimeError(
                f"{error} /ZOIB/{filename} may be incomplete. Repair it before rebooting.{location}"
            ) from error
    updated = ", ".join(change[0] for change in changes)
    return (f"Updated and verified {updated}." if changes else "Selected files already match the release.") + location


def install_packages(connection, cancelled, request, progress):
    info = request.device
    reason = unavailable_reason(info)
    if reason:
        raise RuntimeError(reason)
    targets = request.targets()
    missing = [name for name in targets if name not in info.packages]
    different = [name for name in targets if name in info.packages
                 and info.packages[name] != release.PACKAGES[name].crc]
    persistent = request.backup_root is not None
    if not persistent and (different or not missing):
        raise RuntimeError("Only missing packages can be loaded temporarily. Updates require a reboot.")

    if request.archive and request.archive.is_file():
        progress(f"Verifying the Getting Started download at {request.archive}…")
    else:
        progress(f"Downloading and verifying ZoiB {release.VERSION} from GitHub…")
    # The verified archive supplies reference bytes for active providers.
    files = set(targets if persistent else missing) | set(release.REQUIRED_PACKAGES)
    boot, packages = _release_files(request.archive, files)
    progress("Rechecking firmware and packages…")
    with zoib._monitor_session(connection, cancelled) as (sdk, session, check):
        if zoib._device_info(sdk, session, check, cancelled) != info:
            raise RuntimeError("ZoiB setup changed. Check the device and review the package list again.")

        progress("Checking package dependencies…")
        contracts = {name: _interfaces(sdk, name, packages[name]) for name in sorted(files)}
        providers = _dependencies(contracts, info.packages, targets) if persistent else ()
        # A staged upgrade may depend on providers available only after reboot.
        # Separately check just the sequence that will actually run in RAM.
        bootstrap = [name for name in ("ZBASE", "SDMIDI") if persistent and name not in info.packages]
        remaining = [] if different else [name for name in missing if name not in bootstrap]
        _dependencies(contracts, info.packages, bootstrap + remaining)

        def load(name):
            progress(f"Loading {name} into memory…")
            data = packages[name]
            blob = zoib.ZoibBlob(_buffer(data), len(data))
            item = zoib.ZoibInstallItem()
            check(sdk.zoib_pkg_install(session, c.byref(blob), c.byref(item)), f"Loading {name}", monitor=True)
            if item.package.name != name.encode() or item.package.crc != crc32(data):
                raise RuntimeError(f"Could not verify the active {name} package.")

        # Bootstrap SD access before writing. An extras-only transfer may
        # load SdMidi in memory but never changes the required files on SD.
        if persistent:
            for name in bootstrap:
                load(name)
            sd = c.c_void_p()
            check(sdk.zoib_sd_create(session, c.byref(sd)), "Opening the card", sd=True)
            try:
                result = _sync_card(sdk, sd, check, boot, packages, targets, request.backup_root,
                                    progress, providers)
            finally:
                sdk.zoib_sd_destroy(sd)
            if different:
                return f"{result} Reboot ZOIA to activate {', '.join(targets)}, then click Check Again."
        else:
            result = f"Loaded {', '.join(missing)} until reboot. The SD card is unchanged."

        try:
            for name in remaining:
                load(name)
        except RuntimeError as error:
            if persistent:
                raise RuntimeError(f"{result} {error} Reboot to load the files, then click Check Again.") from error
            raise
        return result
