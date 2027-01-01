"""Prepare Live Editor files from the verified ZoiB firmware release."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from shutil import rmtree
from struct import Struct, unpack_from
from tempfile import mkdtemp
from zipfile import ZipFile
from zlib import adler32, crc32


PROJECT = "https://github.com/meanmedianmoge/ZoiB"
VERSION = "2.6.2"
ARCHIVE = f"zoib-v{VERSION}"
DOWNLOAD_URL = f"{PROJECT}/releases/download/{VERSION}/{ARCHIVE}.zip"
RELEASE_SHA256 = "3993508c2f1b8d814e59d9e5e16a9e17d33ad6116b4dc7f6e43d0cc31d082858"
BASE_VERSION = "5.41"
FIRMWARE = "eezo0541.bin"
# The Monitor service reports the resident build ID and whole-file ZPK CRCs,
# not a release tag. These come from boot.zbx and the verified ZIP above.
BUILD_ID = "7517481241a3d3289c4c6cd22cea0526"
# Adler-32 through the start of the mutable data section in this boot.zbx.
RUNTIME_CHECKSUM = 0x31A25AED
BOOT_CRC = 0xCFB641F4


@dataclass(frozen=True)
class Package:
    title: str
    crc: int
    group: str
    description: str
    source: str = "extras"


# ZIP location and Live Editor requirements are independent. Only reviewed
# names can be selected or used as filenames. Keep dependencies first.
REQUIRED = "required"
MODULE = "modules"
PEDAL = "pedal-only"
SYSTEM = "system"
PACKAGES = {
    "ZBASE": Package("ZBase", 0x590CB601, REQUIRED, "Module and SD services", "sdcard/zoib"),
    "MONITOR": Package("Monitor", 0x202F7A88, REQUIRED, "MIDI communication", "sdcard/zoib"),
    "PATCHMID": Package("PatchMid", 0x2D4B2342, REQUIRED, "Live editing, quick refresh and patch transfers over MIDI"),
    "PANEL": Package("Panel", 0x79DA134B, REQUIRED, "Front panel control over MIDI · Preview"),
    "SDMIDI": Package("SdMIDI", 0x76110DEB, REQUIRED, "SD file transfers over MIDI · Preview"),
    "REPITCH": Package("Repitch", 0x5607B98E, MODULE, "Pitch shifter", "sdcard/zoib"),
    "TRANSPRT": Package("Transport", 0x690EB889, MODULE, "Tempo master with optional transport CV outputs", "sdcard/zoib"),
    "PITCHCV": Package("Poly Pitch", 0xC47E4D30, MODULE, "One to six pitch CVs with optional gates · Experimental"),
    "SYNC_LFO": Package("Sync LFO", 0x503D0E0D, MODULE, "Transport modulation with optional phase and swing CV", "sdcard/zoib"),
    "SYNCGATE": Package("Sync Gate", 0xE8474189, MODULE, "Quantized gates synced to Transport · Experimental"),
    "BUFFER": Package("Buffer", 0x74E65BD4, MODULE, "Record up to 16 seconds for Head · Experimental"),
    "HEAD": Package("Head", 0x66FAB538, MODULE, "One to eight delay taps per reader · Requires Buffer · Experimental"),
    "SLOPE": Package("Slope Filter", 0x0FF0B7B9, MODULE, "Low-pass or high-pass filter · Preview"),
    "IQ": Package("I/Q", 0x7994AF8B, MODULE, "90° phase splitter · Experimental"),
    # System experiments, pinned for identification only. Installation is manual.
    "PLAN": Package("PLAN", 0x4D3392AE, SYSTEM, "Experimental cable mixer · Requires ZBase 2.6.2"),
    "UNITY": Package("Unity", 0xD998E30C, SYSTEM, "Experimental unity-gain mixer shortcut"),
    "POWF": Package("POWF", 0x9BAA098E, SYSTEM, "Experimental power function cache"),
    "SRAM": Package("SRAM", 0x60A1DED8, SYSTEM, "Experimental fast memory"),
    "NAM": Package("NAM", 0x411D25BD, PEDAL, "Needs a separate .ZNA model · Preview"),
    "CONV": Package("IR Room", 0xF26930E2, PEDAL, "Needs a compiled .ZIR impulse response · Experimental"),
}
REQUIRED_PACKAGES = {name: pkg.crc for name, pkg in PACKAGES.items() if pkg.group == REQUIRED}
EXTRAS = {name: pkg for name, pkg in PACKAGES.items() if pkg.group in (MODULE, PEDAL)}
SD_FILES = (FIRMWARE, "zoib/boot.zbx")
# A native patch stores function IDs, without package names or checksums.
MODULE_PACKAGES = {2: "REPITCH", 3: "TRANSPRT", 4: "SYNC_LFO", 9: "CONV", 14: "NAM",
                   15: "IQ", 16: "SYNCGATE", 17: "BUFFER", 18: "HEAD",
                   192: "SLOPE", 193: "PITCHCV"}
MODULE_RECOVERY = (
    "Restore the missing .zpk files in /ZOIB/ on the SD card. Reboot with the card inserted "
    "or choose “Load modules from SD” in the ZoiB picker. Then reload the original patch."
)


def module_label(fid):
    package = MODULE_PACKAGES.get(fid)
    return f"{PACKAGES[package].title} (#{fid})" if package else f"Custom #{fid}"


MODULE_SIGNAL_WARNING = (
    "If a module reuses a function ID and replaces an audio output with a CV output, "
    "ZOIA can keep the connection to the audio input. This can produce loud, continuous audio."
)


def module_conflicts(ids, catalog):
    """Compare only IDs used by the patch. A file cannot identify its original package."""
    conflicts = []
    for fid in sorted(ids):
        package = MODULE_PACKAGES.get(fid)
        if package and fid in catalog:
            standard = PACKAGES[package].title
            active = catalog[fid]["name"]
            if active != standard:
                conflicts.append(f"ZOIA lists {active} for ID {fid}. ZoiB {VERSION} uses {standard}.")
    if not conflicts:
        return ""
    return (
        f"Mute monitoring. {MODULE_SIGNAL_WARNING} "
        + " ".join(conflicts)
        + " ZOIA can also retain audio-to-CV connections or silently drop connections to missing outputs."
        " Check the wiring before saving."
    )


# ZoiB ZPK v4. Read the function ID from the first DATA descriptor
# without loading code or following package pointers.
_ZPK_HEADER = Struct("<4I16s4I8sI2H")
_ZPK_CONTRACT = Struct("<8s4I")  # kind, init, retire, metric offset and count
_ZPK_BLOCK = Struct("<3I")
_ZPK_LIMIT = 1024 * 1024


def _card_module_id(filename, data):
    """Identify module claims for this build. This is not a boot simulation."""
    header_size = _ZPK_HEADER.size + _ZPK_CONTRACT.size
    if not header_size <= len(data) <= _ZPK_LIMIT:
        return None
    magic, version, size, loaded, build, checksum, blocks, fixes, hooks, name, abi, provides, requires = (
        _ZPK_HEADER.unpack_from(data)
    )
    kind, _, _, metrics, count = _ZPK_CONTRACT.unpack_from(data, _ZPK_HEADER.size)
    if (magic != 0x024B505A or version != 4 or abi != 3 or build.hex() != BUILD_ID
            or size != len(data) or not 0 < loaded <= _ZPK_LIMIT
            or name.rstrip(b"\0") + b".ZPK" != filename.encode("utf-8")
            or kind != b"module\0\0" or provides or hooks or blocks != 2):
        return None
    records = header_size + 12 * requires
    body = records + _ZPK_BLOCK.size * (blocks + fixes)
    if body > size or adler32(data[36:], adler32(data[:32])) != checksum:
        return None
    text_kind, start, text_size = _ZPK_BLOCK.unpack_from(data, records)
    kind, offset, length = _ZPK_BLOCK.unpack_from(data, records + _ZPK_BLOCK.size)
    desc = body + offset
    if (text_kind != 1 or start or not 0 < text_size <= offset or offset % 32
            or kind != 2 or length < 128 or offset + length > loaded
            or desc + 128 > size or size > body + loaded):
        return None
    if count:
        if metrics % 4 or metrics < offset or metrics + 16 * count > min(offset + length, size - body):
            return None
    elif metrics:
        return None
    # The 5.41 vendor descriptor is 0x5c bytes, followed by ZMOD magic and FID.
    marker, fid = unpack_from("<II", data, desc + 0x5C)
    if data[desc] == 250 and marker == 0x444F4D5A and fid <= 255:
        return fid
    return None


def check_module_files(root, ids):
    """Compare the standard SD filenames with this release, independent of live state."""
    packages = {"ZBASE"} | {MODULE_PACKAGES[fid] for fid in ids if fid in MODULE_PACKAGES}
    try:
        folder = next((p for p in Path(root).iterdir() if p.name.lower() == "zoib" and p.is_dir()), None)
        files = {p.name.upper(): p for p in folder.iterdir() if p.is_file()} if folder else {}
        missing = [] if "BOOT.ZBX" in files else ["BOOT.ZBX"]
        required = {f"{pkg}.ZPK": PACKAGES[pkg].crc for pkg in packages}
        missing.extend(sorted(required.keys() - files.keys()))
        different = []
        if "BOOT.ZBX" in files:
            with files["BOOT.ZBX"].open("rb") as stream:
                loader = stream.read(_ZPK_LIMIT + 1)
            if len(loader) > _ZPK_LIMIT or crc32(loader) != BOOT_CRC:
                different.append("BOOT.ZBX")
        claims = {}
        for name in sorted(files):
            if not name.endswith(".ZPK") or len(name) > 12 or name.startswith("."):
                continue
            with files[name].open("rb") as stream:
                data = stream.read(_ZPK_LIMIT + 1)
            if name in required and (len(data) > _ZPK_LIMIT or crc32(data) != required[name]):
                different.append(name)
            fid = _card_module_id(name, data)
            if fid in ids:
                claims.setdefault(fid, []).append(name)
    except OSError:
        return ["Could not check the /ZOIB folder on this card."]

    issues = []
    for fid, names in sorted(claims.items()):
        if len(names) > 1:
            issues.append(f"Multiple packages claim ID {fid}: {', '.join(names)}. "
                          "Keep only the intended package in /ZOIB/ and reboot.")
    if missing:
        issues.append("Missing from /ZOIB: " + ", ".join(missing))
    if different:
        issues.append(f"Different from ZoiB {VERSION}: " + ", ".join(different))
    if ids.difference(MODULE_PACKAGES):
        issues.append("Unknown module IDs need to be checked manually.")
    return issues


def package_detail(name, crc):
    detail = f"{name} · CRC {crc:08x}"
    package = PACKAGES.get(name)
    if package and package.group == SYSTEM:
        match = "matches" if crc == package.crc else "differs from"
        detail += f" · {package.description} · {match} ZoiB {VERSION} · manual install"
    return detail


def package_path(name):
    return f"{ARCHIVE}/{PACKAGES[name].source}/{name.lower()}.zpk"


def verified_archive(data: bytes) -> ZipFile:
    if sha256(data).hexdigest() != RELEASE_SHA256:
        raise ValueError(f"The ZIP does not match the ZoiB {VERSION} checksum. "
                         "Download a fresh copy in Getting Started.")
    # The ZIP pin authenticates the bytes. Check the local catalogue too,
    # before preparing any files or passing packages to the MIDI installer.
    archive = ZipFile(BytesIO(data))
    try:
        if len(MODULE_PACKAGES) != len(EXTRAS) or set(MODULE_PACKAGES.values()) != set(EXTRAS):
            raise ValueError("Incomplete or duplicate ZoiB module assignments.")
        for fid, name in MODULE_PACKAGES.items():
            path = package_path(name)
            if path not in archive.namelist():
                raise ValueError(f"Missing ZoiB module package {name}.")
            actual = _card_module_id(f"{name}.ZPK", archive.read(path))
            if actual != fid:
                raise ValueError(f"{name} expected function ID {fid}, got {actual}.")
    except Exception:
        archive.close()
        raise
    return archive


def prepare_release(data: bytes, destination: Path) -> Path:
    """Save the ZIP and return a new folder whose contents go on the card."""
    with verified_archive(data) as release:
        files = {name: release.read(f"{ARCHIVE}/sdcard/{name}") for name in SD_FILES}
        for name in REQUIRED_PACKAGES:
            files[f"zoib/{name.lower()}.zpk"] = release.read(package_path(name))
        optional = {f"{pkg.group}/{name.lower()}.zpk": release.read(package_path(name))
                    for name, pkg in EXTRAS.items()}

    folder = Path(mkdtemp(prefix=f"ZoiB-{VERSION}-", dir=destination))
    card = folder / "sdcard"
    try:
        (folder / f"{ARCHIVE}.zip").write_bytes(data)
        (card / "zoib").mkdir(parents=True)
        for name, content in files.items():
            (card / name).write_bytes(content)
        for name, content in optional.items():
            path = folder / "optional" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    except OSError:
        rmtree(folder, ignore_errors=True)
        raise
    return card
