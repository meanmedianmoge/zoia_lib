"""Generate the browser catalogs using Librarian’s pinned ZoiB release."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "zoia_lib/common/schemas/ModuleIndex.json"
DATA = ROOT / "web/data"
ZOIB_PROVENANCE = Path("vendor/libzoib/README.md")


def stock_catalog():
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    catalog = {}
    for module_id, module in source.items():
        blocks = []
        for name, block in module.get("blocks", {}).items():
            blocks.append({"name": name, **block})
        defaults = module.get("param_defaults", {})
        parameters = [name for name, _ in sorted(defaults.items(), key=lambda item: item[1].get("order", 0))]
        catalog[module_id] = {
            "name": module.get("name", f"Module {module_id}"),
            "category": module.get("category", "Unknown"),
            "cpu": module.get("cpu", 0),
            "description": module.get("description", "").strip(),
            "defaultBlocks": module.get("default_blocks", 1),
            "minBlocks": module.get("min_blocks", 1),
            "maxBlocks": module.get("max_blocks", module.get("default_blocks", 1)),
            "parameters": parameters,
            "parameterDefaults": {name: meta.get("value", 0) for name, meta in defaults.items()},
            "options": module.get("options", {}),
            "blocks": blocks,
        }
    return json.dumps(catalog, separators=(",", ":")) + "\n"


def librarian_zoib_revision(librarian):
    provenance = librarian / ZOIB_PROVENANCE
    links = re.findall(
        r"\[release commit\]\(https://github\.com/meanmedianmoge/ZoiB/commit/([0-9a-f]{40})\)",
        provenance.read_text(encoding="utf-8")
    )
    if len(links) != 1:
        raise ValueError(f"{provenance} must identify exactly one ZoiB release commit.")
    return links[0]


def zoib_catalog(checkout, library, expected_revision):
    revision = subprocess.check_output(["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip()
    if revision != expected_revision:
        raise ValueError(f"ZoiB checkout is at {revision}; Librarian requires {expected_revision}.")
    modified = subprocess.check_output(
        ["git", "-C", str(checkout), "status", "--porcelain", "--untracked-files=no"], text=True
    )
    if modified:
        raise ValueError("Use a clean ZoiB source checkout to generate the catalog.")

    src = checkout / "src"
    makefile = (src / "Makefile").read_text(encoding="utf-8")
    firmware = re.search(r"^export FW_VERSION\s*:=\s*([0-9]{4})\s*$", makefile, re.M)
    if not firmware:
        raise ValueError("ZoiB Makefile does not declare its firmware version.")
    # ZoiB's build tooling normally receives FW_VERSION through its Makefile.
    os.environ["FW_VERSION"] = firmware[1]
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(src / "build"))
    import fids
    from package_docs import readme
    from zhost import Host
    from zpk import module_target

    # Match the native descriptor name to the package identity, then let
    # ZoiB's own registry parser verify the package's saved ID.
    packages = {}
    for path in sorted((src / "firmware/packages/module").glob("*/README.md")):
        name, _, _ = readme(path)
        if name in packages:
            raise ValueError(f"Duplicate ZoiB module name: {name}.")
        packages[name] = module_target(path.parent.name).filename

    host = Host(library)
    layouts = {}
    for module in host.modules():
        fid = module.fid
        package = packages.get(module.name)
        if package is None or fid not in fids.OWNERS:
            raise ValueError(f"Unregistered native module: {module.name} (FID {fid}).")
        fids.check(package, fid)
        if fid in layouts:
            raise ValueError(f"Duplicate native ZoiB descriptor for FID {fid}.")

        jacks = []
        for index, jack in enumerate(module.jacks):
            kind = f"{jack.kind}_{jack.direction}"
            record = dict(name=jack.name, type=kind)
            if jack.mask:
                record.update(when=jack.when, mask=jack.mask)
            if kind == "cv_in":
                record["default"] = host.default_knob(module, index)
            jacks.append(record)
        layouts[fid] = dict(
            name=module.name, options=[(option.name, option.values) for option in module.options],
            defaults=[option.default for option in module.options], jacks=jacks
        )
    if not layouts:
        raise ValueError("No native ZoiB layouts were found.")
    return json.dumps(layouts, indent=2, sort_keys=True) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--librarian-source", type=Path, required=True, help="Librarian 2.3 checkout with SDK provenance")
    parser.add_argument("--print-zoib-revision", action="store_true", help="Print Librarian’s pinned ZoiB revision and exit")
    parser.add_argument("--zoib-source", type=Path, help="Clean checkout of Librarian’s pinned ZoiB revision")
    parser.add_argument("--native-library", type=Path, help="ZoiB native host library built from that checkout")
    parser.add_argument("--check", action="store_true", help="Fail if the browser catalogs differ from generated output")
    args = parser.parse_args()
    try:
        revision = librarian_zoib_revision(args.librarian_source)
        if args.print_zoib_revision:
            print(revision)
            return
        if not args.zoib_source or not args.native_library:
            parser.error("Catalog generation requires --zoib-source and --native-library.")
        catalogs = {
            DATA / "modules.json": stock_catalog(),
            DATA / "zoib-layouts.json": zoib_catalog(args.zoib_source.resolve(), args.native_library.resolve(), revision),
        }
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    for path, contents in catalogs.items():
        if args.check:
            if not path.is_file() or path.read_bytes() != contents.encode("utf-8"):
                parser.exit(1, f"{path.relative_to(ROOT)} is stale. Regenerate the browser catalogs before deploying.\n")
        else:
            path.write_text(contents, encoding="utf-8")


if __name__ == "__main__":
    main()
