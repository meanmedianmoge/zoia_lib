# ZOIA Librarian for iPad

The SwiftUI app uses the repository's Python codec, module definitions,
stock state, ZoiB layouts and connection helpers. Swift owns local storage,
navigation and undo history. The Objective-C bridge runs the offline editor
in embedded Python 3.13. Qt and desktop library initialization stay outside
the iPad app.

## Development

Run the bridge and editor tests from the repository root with
`python3 -m unittest discover -s iPadOS/tests -v`. They use the same binary
fixtures as the desktop suite. Run the remaining build and Swift test
commands in this document from `iPadOS/`.

The Xcode packaging step in `tools/package_python.py` copies an explicit
set of files from the sibling `zoia_lib/` directory and the local `bridge/`
package. When adding imports, update the package list and verify a simulator
launch. A successful Swift build alone does not exercise the embedded imports.

Stereo Pulse and the Juniper demo from Patchwork round-trip byte for byte in
tests. This is fixture coverage only. The older input_test.bin fixture uses
one-word module lengths and its encoded copy can fail to decode. Keep it as
a legacy parser test. The app bundles Resources/StereoPulse.bin instead. Rebuild
that fixture with `python3 tools/make_sample.py` from this directory.

## Scope

The app supports PatchStorage browsing, offline editing, export and banks.
Desktop storage, Qt and device transfers remain outside the app.
Physical-device testing is pending.

## PatchStorage and library imports

Open **PatchStorage** to browse the ZOIA platform. Search and paging use the
public API with 12 cards per page. Tap a card for the author, revision, artwork,
description, statistics, tags and available patch files. Choose a compatible
file and **Add to local library**. **Open in library** selects the first
imported patch. Author, revision, description and source URL go into notes
on first import. Exact duplicates retain existing local metadata.

Library and PatchStorage share the same .bin and .zip importer. ZIP archives
are limited to 32 MiB and 256 patch entries. Only 32 KiB .bin files are
decoded in memory. The importer ignores sample audio and AppleDouble files,
reports invalid entries, and keeps valid patches. Imported ZIPs populate
the library without changing bank slots.

Debug argument `--ps-smoke-test` uses a temporary library and public network
access. It searches for Reich, downloads patch 200876, adds and configures
Sync LFO, checks history and persistence, exports a bank and verifies the
edited bytes in its ZIP. The report is Documents/ps-smoke-test.json.
The public fixture can change or disappear. Append `--ps-detail` to open the
first result's detail sheet.

## Editing a patch

Choose **New patch** to start in Classic, or use the prominent **Edit** button on an
existing patch to open **Edit patch** in Block. Classic has a searchable
catalog of 108 stock and nine ZoiB modules. Choose a type, set its options,
and add it to the next available pads. **+ Module → Copy from library**
copies one module with its settings and saved state. Cables, stars and CCs
stay with the source. Matching packages are required on a ZoiB device.
Ambiguous or unknown layouts cannot be reconfigured. Tap a module to adjust its name, color, page, pad, parameters,
stars or MIDI CCs. Apply commits the sheet as a single edit. Duplicate and
Delete act on the last applied module. Duplicates keep their own settings,
use free pads and receive independent CC assignments.

Orange paths carry audio and teal paths carry CV. Tap a path to select a cable
and change its gain or remove it. Use + Cable to connect matching jacks.
Classic's row menu moves modules in file order and opens options or reset.
Use Rack to select output and input jacks, Pads to move a module by holding
its first pad, and Matrix to create or adjust an audio or CV connection.
Tracker lists cables in file order, including parallel and unresolved
connections. Gains default to the desktop range of 0–112% with an optional
Patchwork range of ±200%. Knobs retain all 16 bits. The patch actions menu
supports page names, adding or removing a final empty page, review and discard.

Undo and Redo (⌘Z and ⇧⌘Z) share the most recent 64 edits across views.
History lasts for the open draft. Close prompts before discarding changes.
Save Copy stores an independent library record, or selects the existing
record if the bytes already exist. Export the selected copy from Library.
The source and bank references are unchanged.

The offline transaction in bridge/patch_editor.py uses PatchBinary and
PatchEncoder. Images that fail an exact baseline round trip stay read-only.
Every candidate must also reparse and re-encode exactly before PatchDraft
publishes it. The desktop RoutingDocument imports device services unavailable
in the embedded runtime. The iPad uses its offline validation rules and
stores verified images for undo. bridge/block_layout.py adapts the
placement and routing functions from 2.3 routing_simple.py for SwiftUI.

Live MIDI and installing device packages are outside the offline editor.
Use the debug launch arguments `--parser-smoke-test --editor` to exercise
history and open Stereo Pulse. Append `--module-form` or `--wire-form` for
the parameter and stereo cable sheets.

## Build and run the iPad app

Open `ZOIALibrarian-iPad.xcodeproj` and select the **ZOIA Librarian iPad**
scheme and an iPad simulator, then Run. Before the first build, run
`python3 tools/setup_python.py` to download the checksum-pinned runtime into
`Vendor/` (ignored by Git). The target supports iPadOS 18.0+
and iPad devices only. For a physical iPad, select your development team
under Signing & Capabilities and adjust the bundle identifier if needed.

The sidebar offers **Load sample** and **Import patch…**. The workspace
shows patch name, estimated CPU, connections, and modules grouped by page.
**Export original…** writes the same bytes through the system file exporter.
Import checks 32 KB length and header size, then attempts decoding. Unsupported
or malformed structures show an error and keep the previous patch open. The bundled
sample has stereo routing on Audio and an LFO on Modulation.

```sh
xcodebuild -project ZOIALibrarian-iPad.xcodeproj \
  -scheme 'ZOIA Librarian iPad' -configuration Debug \
  -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath /tmp/zoia-ipad-build CODE_SIGNING_ALLOWED=NO build
```

The native bridge initializes an isolated interpreter once and acquires the
Python GIL for each call. A Swift actor decodes off the UI thread. Schema
resources and Python code are copied into the app; standard-library native
extensions are packaged and signed as individual frameworks. No runtime code
is downloaded by the app.

The runtime comes from [BeeWare Python-Apple-support 3.13-b18](https://github.com/beeware/Python-Apple-support/releases/tag/3.13-b18).
Its archive SHA-256 is recorded in `tools/setup_python.py`. Runtime licenses
are retained in the bundled standard library's LICENSE.txt. Packaging follows
[Python's iOS embedding guidance](https://docs.python.org/3.13/using/ios.html).

Debug builds accept `--parser-smoke-test` as a launch argument. This loads the
sample through the actual embedded runtime, checks repeated decoding and bad
input rejection, and writes `Documents/parser-smoke-test.json` inside the app
container. Check the sample preview for notes above the pad grid and Rate
on CC 21 and Pulse unassigned below it. Use **Edit → Tracker** to inspect
the Rate → Pulse connection at 37.25%.

The AppIcon asset uses the 1024 × 1024 rendition from the macOS app bundle,
converted to an opaque PNG on white. The desktop source is
`zoia_lib/interface/resources/logo.icns` in this repository.

## Offline library and patch inspector

Imports now save to the app's Application Support/PatchLibrary directory.
Each atomic JSON record includes a version, the unchanged original bytes,
decoded details, import date, library title, notes, and favorite flag. The
SHA-256 of the original identifies a patch: duplicate imports select the
existing copy and preserve custom details. The app performs no library sync or remote upload.

Use All patches/Favorites, search, and the sort menu in the sidebar. Search
matches titles, filenames, notes, page names, module names and types. Multiple .bin files can be
imported together; invalid files are reported without dropping successful
imports. Edit details changes library metadata only. Removing a patch asks
for confirmation and affects only the app's saved copy.

Library shows notes first, followed by the 8 × 5 pad layout and starred
parameters across all pages. Expand long notes with **Show full notes**.
Tap a pad or star to inspect its module. **Edit** opens the full editor,
including the Classic module list and Tracker. The PatchStorage browser
and detail sheet follow the app’s light or dark appearance.
Matching ZoiB layouts supply jack labels offline. Unknown layouts retain
generic identifiers. If both Buffer and the older I/Q fit ID 17, both names
are shown and the app leaves the options unspecified. Opening an older record recomputes the preview from
its original in memory. Inspection never rewrites the library record.

The debug parser smoke test uses an isolated temporary library and checks
persisted originals as well as embedded decoding. Storage tests run on macOS:

```sh
swiftc -parse-as-library -module-cache-path /tmp/zoia-swift-modules \
  Sources/PatchModels.swift Sources/PatchLibrary.swift tests/library_tests.swift \
  -o /tmp/zoia-library-tests
/tmp/zoia-library-tests
```

Append `Classic`, `Rack`, `Pads`, `Matrix` or `--insert-form` to the editor smoke arguments for view checks.

## Banks and SD-card export

The Banks tab creates persistent 64-slot banks numbered 000–063. Tap a slot
to assign or replace a library patch. Drag a slot onto another to swap, or
use its Move / swap menu for an explicit destination. Clear removes only
the slot assignment. Bank rename and deletion are available from the toolbar.
Library patches used by a bank must be removed from its slots before deletion.

Use **Import ZIP** or **Import folder** in the Banks sidebar. Both search
subfolders for numbered patches such as `007_zoia_Bass.bin` and create a new
bank named after the source. The first valid file per slot wins (archive
order for ZIPs, path order for folders). The import summary reports skipped
files. Desktop blank fillers leave slots empty. Identical patch bytes reuse
the existing library record and retain its title and notes. An import needs
at least one usable patch. Choose up to 256 .bin files and ZIPs up to 32 MiB.

Export ZIP contains a single safely named folder with exactly 64 .bin files.
Assigned slots use unchanged original bytes and names such as
`007_zoia_Dream_Mender.bin`; unused slots use `007_zoia_.bin` with the desktop
exporter's blank-patch bytes. Names are normalized to safe ASCII filenames.
Unzip in Files and copy the contained bank folder to your ZOIA SD card. ZIP
export itself does not modify a card. Sampler audio is not included yet.
Missing library references block export instead of silently creating blanks.

Banks are versioned atomic records in Application Support/Banks, independent
of the patch records. A deleted bank leaves the library patches intact.

```sh
swiftc -parse-as-library -module-cache-path /tmp/zoia-swift-modules \
  Sources/PatchModels.swift Sources/BankStore.swift tests/bank_tests.swift \
  -o /tmp/zoia-bank-tests
/tmp/zoia-bank-tests
swiftc -parse-as-library -module-cache-path /tmp/zoia-swift-modules \
  Sources/PatchModels.swift Sources/PatchLibrary.swift Sources/BankStore.swift \
  Sources/BankImport.swift tests/bank_import_tests.swift -o /tmp/zoia-bank-import-tests
/tmp/zoia-bank-import-tests
```

Debug launch argument `--bank-smoke-test` uses temporary library/bank storage,
assigns the bundled sample to slots 010 and 063, reimports the exported ZIP,
checks nested folder imports and persistence, then
writes Documents/bank-smoke-test.zip and Documents/bank-smoke-test.json in the
app container. The ZIP runs through the actual native/Python bridge.
