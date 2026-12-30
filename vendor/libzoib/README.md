# ZoiB host SDK

`sdk/` matches the [ZoiB 2.6.0 release](https://github.com/meanmedianmoge/ZoiB/releases/tag/2.6.0)
byte for byte. The [release commit](https://github.com/meanmedianmoge/ZoiB/commit/25c5e58ebea699b34d0277d65a62723638b7b89c)
includes all 45 SDK files. ZPK v4 requires a matching loader and packages. The SDK exposes package counters and live module
readings through `zoib_metrics()`. Patch operations accept Euroburo fixed panel
keys 44 through 58 on page 127 for jack focus, parameters and cable endpoints.
The SHA-256 of `zoib-v2.6.0.zip` is
`f15b50ec91f5d97ff4533a34d37dc101808a82b0023417c42de24ed73f0be1e5`.
The MIT notice in `LICENSE` comes from the same repository and ships with the library.

The release includes the Euroburo fix from [ZoiB commit 57b281a](https://github.com/meanmedianmoge/ZoiB/commit/57b281a86845a058f7de982e326b88250df53f0e).
`sdk/host/libzoib/patch/graph.c` accepts the fixed Euroburo panel nodes on
page 127 and validates their key and type.

Only the host library is built. Firmware, SD packages and the CLI are separate.
To refresh the SDK, replace `sdk/` from a verified release, update the notice and
provenance, check the Python binding against `include/zoib.h`, and test both
hardware variants. The current binding uses host ABI 5. The Monitor and PatchMid
wire protocol versions are 4 and 3. Review the service headers separately
from the host ABI and check custom module layouts when module definitions change.

The editor layout for Poly Pitch (FID 193) comes from the separate `pitch-cv`
branch at `73c0caa`. Regenerate layouts with
`FW_VERSION=0541 python3 tools/build-zoib-layouts.py /path/to/pitch-cv-checkout`
and compare the shared layouts against master. Running the generator against
2.6.0 master alone drops Poly Pitch. Its package remains outside the release.
