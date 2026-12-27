# ZoiB host SDK

`sdk/` matches the rebuilt [ZoiB 2.5.0 release](https://github.com/meanmedianmoge/ZoiB/releases/tag/2.5.0)
byte for byte. The SHA-256 of `zoib-v2.5.0.zip` is
`90ba175ae6ed3be48d1ec95e3777ec33a4bd07db9d0d76fcf17c71970e29e6b4`.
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
