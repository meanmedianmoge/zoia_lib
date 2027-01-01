# ZoiB host SDK

`sdk/` is based on the [ZoiB 2.6.2 release](https://github.com/meanmedianmoge/ZoiB/releases/tag/2.6.2)
with a local ABI 5 extension in `include/zoib.h` and `host/libzoib/monitor.c`.
These two files track the sibling ZoiB checkout for
`zoib_pkg_info_with_interfaces`. Keep the extension when refreshing the SDK
until a published SDK includes it. Rebuild with `python tools/build_libzoib.py`.
Older libraries can still edit patches, but installation requires inspection.

The [release commit](https://github.com/meanmedianmoge/ZoiB/commit/129c4a4a34e1173eec4ffd13de6344d9e64d72b7)
includes all 46 SDK files. ZPK v4 requires a matching loader and packages. The SDK exposes package counters and live module
readings through `zoib_metrics()`. Patch operations accept Euroburo fixed panel
keys 44 through 58 on page 127 for jack focus, parameters and cable endpoints.
The SHA-256 of `zoib-v2.6.2.zip` is
`3993508c2f1b8d814e59d9e5e16a9e17d33ad6116b4dc7f6e43d0cc31d082858`.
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

For local development, use the sibling `../ZoiB` checkout on `master`.
From the Librarian root, regenerate the editor layouts with
`FW_VERSION=0541 python3 tools/build-zoib-layouts.py ../ZoiB`.
For release builds, verify that the checkout matches the pinned release
commit above before regenerating layouts. Packaging uses the vendored SDK.
The 2.6.2 SDK adds `zoib_patch_params_with_hash()` and fixes backward clock readings during reply waits. The current Python binding continues to use its existing observation and checked-write calls. The editor layouts
include Sync LFO phase and swing, Buffer (FID 17) and Head (FID 18).
