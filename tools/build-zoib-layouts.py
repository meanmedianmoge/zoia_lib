"""Generate editor metadata from a trusted ZoiB source checkout, without the CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def native_sources(src):
    # Read only the source lists, including on Macs with GNU make 3.81.
    rules = ["include firmware/packages/system/zbase/Makefile",
             "files := $(addprefix firmware/packages/system/zbase/,$(proxy))"]
    for path in sorted(src.glob("firmware/packages/module/*/Makefile")):
        rules += ["pedal_only := no", "sources :=", f"include {path.relative_to(src)}",
                  "ifneq ($(pedal_only),yes)",
                  f"files += $(addprefix {path.parent.relative_to(src)}/,$(sources))", "endif"]
    rules += ["list:", "\t@echo $(files)"]
    return subprocess.check_output(["make", "-sf", "-", "list"], cwd=src,
                                   input="\n".join(rules) + "\n", text=True).split()


def compile_host(src, tmp):
    host = src / "firmware/native/zhost.c"
    flags = ["-shared"]
    if sys.platform == "darwin":
        # Adapt the ELF registry's section names to Mach-O in temporary copies.
        header = (src / "firmware/include/zmod.h").read_text()
        (tmp / "zmod.h").write_text(header.replace('"zmods"', '"__DATA,zmods"'))
        source = host.read_text()
        for symbol, edge in (("start", "start"), ("stop", "end")):
            source = source.replace(
                f'__{symbol}_zmods[] __attribute__((weak, visibility("hidden")))',
                f'__{symbol}_zmods[] __asm("section${edge}$__DATA$zmods")')
        host = tmp / "zhost.c"
        host.write_text(source)
        flags = ["-dynamiclib", "-include", str(tmp / "zmod.h")]
    library = tmp / "libzhost.so"
    subprocess.run([os.environ.get("CC", "cc"), *flags, "-O2", "-fPIC", "-DZOIB_HOST",
                    "-Ishared", "-Ifirmware/include", "-Ifirmware/native", "-Ifirmware/lib",
                    str(host), "firmware/native/firmware.c", *native_sources(src),
                    "-lm", "-o", str(library)], cwd=src, check=True)
    return library


def layout(host, module):
    jacks = []
    for index, jack in enumerate(module.jacks):
        kind = f"{jack.kind}_{jack.direction}"
        record = dict(name=jack.name, type=kind)
        if jack.mask:
            record.update(when=jack.when, mask=jack.mask)
        if kind == "cv_in":
            record["default"] = host.default_knob(module, index)
        jacks.append(record)
    return dict(name=module.name, options=[(o.name, o.values) for o in module.options],
                defaults=[o.default for o in module.options], jacks=jacks)


if __name__ == "__main__":
    src = Path(sys.argv[1]).resolve() / "src"
    sys.path.insert(0, str(src / "build"))
    from zhost import Host

    with TemporaryDirectory() as directory:
        host = Host(compile_host(src, Path(directory)))
        layouts = {m.fid: layout(host, m) for m in host.modules()}
        if not layouts:
            raise SystemExit("No native ZoiB descriptors found")
        dest = Path(__file__).resolve().parents[1] / "zoia_lib/common/schemas/ZoiBLayouts.json"
        dest.write_text(json.dumps(layouts, indent=2, sort_keys=True) + "\n")
