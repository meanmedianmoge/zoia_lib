"""Build the ZoiB host library for source use or PyInstaller staging."""

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "libzoib"


def build(source, destination):
    if (source / "src/host/libzoib/include/zoib.h").is_file():
        sdk, headers = source / "src", "host/libzoib/include"
    elif (source / "sdk/include/zoib.h").is_file():
        sdk, headers = source / "sdk", "include"
    else:
        raise SystemExit(f"No ZoiB checkout or extracted SDK found in {source}")

    libraries = ["-lz"]
    if sys.platform == "darwin":
        filename = "libzoib.dylib"
        arch = os.environ.get("ZOIA_TARGET_ARCH") or platform.machine()
        targets = ("arm64", "x86_64") if arch == "universal2" else (arch,)
        flags = ["-dynamiclib", "-install_name", f"@rpath/{filename}"]
        for target in targets:
            flags.extend(["-arch", target])
    elif sys.platform == "win32":
        filename = "libzoib.dll"
        # MinGW-w64 with static zlib keeps the DLL independent of the build environment.
        flags = ["-shared", "-static", "-Wl,--export-all-symbols"]
    elif sys.platform.startswith("linux"):
        filename = "libzoib.so"
        flags = ["-shared", "-Wl,-z,defs"]
        libraries.append("-lm")
    else:
        raise SystemExit(f"Unsupported libzoib platform: {sys.platform}")

    if sys.platform != "win32":
        flags.extend(["-fPIC", "-fvisibility=hidden"])
    compiler = os.environ.get("CC") or ("gcc" if sys.platform == "win32" else "cc")
    sources = sorted((sdk / "host/libzoib").rglob("*.c"))
    sources.extend([sdk / "shared/wire/zlink.c", sdk / "shared/zpk/zpk.c"])
    destination.mkdir(parents=True, exist_ok=True)
    library = destination / filename
    with TemporaryDirectory(dir=destination) as temp:
        output = Path(temp) / filename
        subprocess.run([
            compiler, "-O2", "-std=c11", *flags, "-Ishared", "-Ihost/libzoib",
            f"-I{headers}", *sources, *libraries, "-o", output,
        ], cwd=sdk, check=True)
        output.replace(library)
    if source == VENDOR:
        shutil.copyfile(VENDOR / "LICENSE", destination / "ZOIB-LICENSE.txt")
    return library


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", default=VENDOR,
                        help="Optional ZoiB checkout or extracted release")
    parser.add_argument("--dest", type=Path, default=ROOT / "zoia_lib/backend/lib")
    args = parser.parse_args()
    print(build(args.source.resolve(), args.dest.resolve()))
