"""Prepare Live Editor files from the verified ZoiB firmware release."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from zipfile import ZipFile


PROJECT = "https://github.com/meanmedianmoge/ZoiB"
VERSION = "2.5.0"
ARCHIVE = f"zoib-v{VERSION}"
DOWNLOAD_URL = f"{PROJECT}/releases/download/{VERSION}/{ARCHIVE}.zip"
RELEASE_SHA256 = "90ba175ae6ed3be48d1ec95e3777ec33a4bd07db9d0d76fcf17c71970e29e6b4"
BASE_VERSION = "5.41"
FIRMWARE = "eezo0541.bin"
# The Monitor service reports the resident build ID and whole-file ZPK CRCs,
# not a release tag. These come from boot.zbx and the verified ZIP above.
BUILD_ID = "7517481241a3d3289c4c6cd22cea0526"
# Adler-32 through the start of the mutable data section in this boot.zbx.
RUNTIME_CHECKSUM = 0x64C0848C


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
PACKAGES = {
    "ZBASE": Package("ZBase", 0xACA94132, REQUIRED, "Module and SD services", "sdcard/zoib"),
    "MONITOR": Package("Monitor", 0x81CF7B72, REQUIRED, "MIDI communication", "sdcard/zoib"),
    "PATCH": Package("Patch", 0xAA36FF51, REQUIRED, "Live patch editing"),
    "PATCHMID": Package("PatchMid", 0x706131FE, REQUIRED, "Patch transfers over MIDI"),
    "PANEL": Package("Panel", 0xF327D6BD, REQUIRED, "Front panel control over MIDI · Preview"),
    "SDMIDI": Package("SdMIDI", 0x58DE00C5, REQUIRED, "SD file transfers over MIDI · Preview"),
    "REPITCH": Package("Repitch", 0x5AAD615C, MODULE, "Pitch shifter", "sdcard/zoib"),
    "TRANSPRT": Package("Transport", 0xC816B157, MODULE, "Tempo and transport master", "sdcard/zoib"),
    "SYNC_LFO": Package("Sync LFO", 0x37543EE9, MODULE, "Modulation synced to Transport", "sdcard/zoib"),
    "SLOPE": Package("Slope Filter", 0x1C0B9E09, MODULE, "Low-pass or high-pass filter · Preview"),
    "NAM": Package("NAM", 0xD46C5B8F, PEDAL, "Needs a separate .ZNA model · Preview"),
    "CONV": Package("IR Room", 0x27A267D8, PEDAL, "Needs an impulse response WAV · Experimental"),
}
REQUIRED_PACKAGES = {name: pkg.crc for name, pkg in PACKAGES.items() if pkg.group == REQUIRED}
EXTRAS = {name: pkg for name, pkg in PACKAGES.items() if pkg.group in (MODULE, PEDAL)}
SD_FILES = (FIRMWARE, "zoib/boot.zbx")


def package_path(name):
    return f"{ARCHIVE}/{PACKAGES[name].source}/{name.lower()}.zpk"


def verified_archive(data: bytes) -> ZipFile:
    if sha256(data).hexdigest() != RELEASE_SHA256:
        raise ValueError(f"The download does not match the published ZoiB {VERSION} checksum.")
    return ZipFile(BytesIO(data))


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
