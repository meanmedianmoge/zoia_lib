# ZoiB host SDK

`sdk/` matches the [ZoiB 2.5.1 release](https://github.com/meanmedianmoge/ZoiB/releases/tag/2.5.1)
byte for byte. The [release commit](https://github.com/meanmedianmoge/ZoiB/commit/6ccb65867e40a8eafa67117fc1193b9443f6a701)
includes all 42 SDK files. Patch operations accept Euroburo fixed panel
keys 44 through 58 on page 127 for jack focus, parameters and cable endpoints.
The SHA-256 of `zoib-v2.5.1.zip` is
`670d53264401a85df6e1762eb867b26d00b11a3559aa5ca7f9194c6b63dff2a1`.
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
