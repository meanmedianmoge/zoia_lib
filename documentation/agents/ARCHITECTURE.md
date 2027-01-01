# ZOIA Librarian architecture

This guide covers patch editing, binary export and ZoiB integration. It tracks changes since [the 2.3 baseline at 0812f4c](https://github.com/meanmedianmoge/zoia_lib/commit/0812f4c0a179d8a9057c5c73a73ec43aa7923c72). Source links follow the current checkout. The final sections describe desired behavior and migration work.

## Where to start

| Task | Entry point | Responsibility |
|---|---|---|
| Open, build or export a patch | [PatchBuilderEditor](../../zoia_lib/interface/ZOIALibrarian_editor.py) | Holds working module configs, ordered connections, Classic controls and conversion to patch dictionaries |
| Route an edit or update views | [RoutingEditor](../../zoia_lib/interface/routing_editor.py) | Selection, Matrix, Tracker, shared controls, edit submission, undo/redo requests and Live completions |
| Validate and apply changes | [RoutingDocument](../../zoia_lib/interface/routing_document.py) | Derives points, values, labels and settings. Tracks stable IDs, review baseline and history. Applies changes to editor-owned data |
| Change options, color or location | [routing_options.py](../../zoia_lib/interface/routing_options.py) | Stages options and validates affected controls and jacks. OptionChange also represents physical moves |
| Trace a view gesture | [Rack](../../zoia_lib/interface/routing_rack.py), [Block](../../zoia_lib/interface/routing_simple.py) | Emit selections and edit requests. Pads and Classic page layout also use PatchBuilderEditor |
| Inspect binary fidelity | [PatchBinary](../../zoia_lib/backend/patch_binary.py), [PatchEncoder](../../zoia_lib/backend/patch_encode.py) | Decode native data and encode patch dictionaries |
| Coordinate transfers | [LiveEditorTab and PatchTransferWorker](../../zoia_lib/interface/ZOIALibrarian_midi.py) | Own the active transfer, polling, cancellation, confirmation and result routing |
| Inspect hardware interaction | [zoib_live.py](../../zoia_lib/backend/zoib_live.py), [zoib.py](../../zoia_lib/backend/zoib.py) | Incremental edits and graph verification, SDK sessions, native snapshots, backups and full sends |
| Resolve custom modules | [zoib_layouts.py](../../zoia_lib/backend/zoib_layouts.py) | Match supported layouts to saved module data. Local matching cannot establish installed device packages |

## iPadOS

[The SwiftUI target](../../iPadOS/README.md) builds independently of macOS.
PatchDecoder serializes calls through PythonPatchBridge to
[the offline transaction](../../iPadOS/bridge/patch_editor.py). Swift PatchDraft
stores verified images for undo and redo. Desktop RoutingDocument and Live
remain Qt-specific. Both applications use PatchBinary, PatchEncoder, stock
state, connection helpers and the same schema files. Embedded calls pass
`initialize_library=False` to keep desktop storage out of the iPad sandbox.
Offline iPad imports opt into legacy ZoiB ID matching. This never establishes
which packages are installed on a device.

Run `python3 -m unittest discover -s iPadOS/tests` from the repository root
alongside the desktop tests after editing shared code. Update
[the packaging list](../../iPadOS/tools/package_python.py) for new runtime
dependencies. Run the simulator with `--parser-smoke-test --editor` and
`--bank-smoke-test` separately to check the bundled Python imports and schemas.

## How an edit travels

For a shared cable or knob control, follow `RoutingEditor._edit` → `RoutingDocument.change` → `RoutingEditor._submit`. A no-op produces no change. Structural operations supply ModuleChange or OptionChange instead.

- **Offline or Async.** The editor commits immediately. `RoutingDocument.commit` applies the change and updates undo/redo. The editor refreshes affected controls. Undo submits an inverse and redo resubmits the original.
- **Live.** `RoutingDocument.request` translates the change into a backend operation. The editor holds the pending change and action while the worker owns MIDI. On success, `transfer_finished` commits the acknowledged value or adopts a verified native document. Errors invalidate Live eligibility.
- **Classic.** Knobs, stars and CC assignments, cable edits, inline colors, validated stock and custom options, Reset and module add, remove, duplicate and reorder use shared history. Classic stages automatic placement before submitting an insertion. A supermodule or a noncontiguous removal uses one ModuleChange with original row indices, stable IDs and cable rows. The Classic knob handler refreshes the snapshot without rebuilding the active slider during its signal.

### Classic options and Reset

The inline combos and Reset button stage an OptionChange through `stage_options`. The color combo displays Blue when the field is missing. A color edit clears the old native header override without recalculating jacks or parameters. Undo restores the original header. Custom edits require a matching layout. Regular edits preserve surviving knobs by jack ID. Reset uses device defaults, including raw knob values, even when the option indices already match. Both paths validate starred inputs and cable identity before committing remapped cable rows and placement together. A rejected combo restores its previous selection.

A successful Reset also forgets the saved override. That preference change stays outside patch undo. Rejected changes leave overrides untouched.

### Classic stars and CC assignments

The checkbox and CC spinbox submit a StarChange through RoutingEditor. RoutingDocument stages membership, ordered records and CC assignments together. It allocates the first free CC when starring, leaves the star unassigned if all are taken and treats −1 as unassigned. New conflicts are rejected. Imported duplicate and unresolved records retain their positions and reserve their CCs.

Classic supermodule paste, Classic duplication and routing insertion all stage new records in `RoutingDocument.insert_modules`. The document uses the same ordered entries as export, including unresolved jacks and earlier records for a repeated parameter. Existing assignments keep their owners. The first incoming request for a free CC keeps it. Conflicts and unassigned named knobs take the lowest available CC after reserving later requests. An unresolved star without a CC stays unassigned. Exhaustion leaves the star in place without a CC. Only the final named record controls the Classic spinbox. Undo and redo use the staged records.

Review and export use the same ordered records. Review compares stable module IDs, jack numbers and CC values so moving a module does not imply a CC edit. Undo and discard restore the previous order. Changing only the star order also blocks Live until the patch matches its baseline again. Star and CC history is offline only.

### Page names and page count

Pads and the floating Classic layout submit the same PageChange for rename, add and remove. RoutingDocument keeps stored names separate from the blank names implied by occupied pages. An unnamed page displays a numbered fallback. Viewing or accepting that fallback leaves the native name table unchanged. Removing a page is limited to an empty final page, with at least one page remaining. The maximum is 64.

Page edits participate in Review, Discard and shared undo history. A local page change blocks Live until the document matches its baseline. While Live is active, the spare grid is a visual target for an acknowledged module operation and stays outside page history and export. A verified native read replaces the stored names.

### Classic module order

Duplicate Module prepares an independent config, appends the copied stars in order and submits an insertion immediately after the source. Existing cables stay attached to their original modules.

ClassicModuleList combines all row moves in one drop into a single permutation. RoutingDocument validates it and commits a ReorderChange that moves stable IDs with their module configs and remaps cable endpoints. Undo submits the inverse permutation. The initial drop has already moved the list items, so only undo and redo rebuild the list. For a group drop, RoutingEditor stores the selected stable IDs on ReorderChange with the focused module first. The inverse retains these IDs. After each reorder Classic resolves them to the new rows and restores focus and selection with list signals blocked. Selection alone creates no history entry. Rack panel order remains visual. File reorder is offline only.

### Document and view responsibilities

Construct `RoutingDocument(modules, connections, module_index)` from working lists and a catalog. Keep both lists alive for the lifetime of the document. Reorder, custom jack remapping and native replacement update them in place. Native replacement also refreshes layout and device metadata before resetting history.

The document derives points, validates changes, applies them and owns history. `undo_change()` and `redo_change()` return a proposed change or `None`. Only `commit(change, action)` moves history. This lets Live wait for acknowledgement. Rack and Block receive their UI references from RoutingEditor. The builder supplies optional label callbacks and prepares additions using catalog defaults, geometry and overrides. RoutingDocument assigns the inserted stars and CCs.

Run [document tests](../../zoia_lib/tests/test_routing_document.py) independently with `venv/bin/python -m unittest zoia_lib.tests.test_routing_document`. They exercise stock and custom knobs, cable precision, module deletion, page limits and history without a Qt application.

### Why Classic still compares snapshots

Classic controls now use RoutingDocument. The editor still exposes shared, mutable module and cable lists. An external builder change can invalidate both history and the device state. The tab transition check and the explicit `classic_changed()` notification cover those writes. The explicit notification now compares immediately. No production caller required the zero-delay timer. Disabling the comparison left old undo and redo entries, stale cable compatibility and missing sequencer outputs in three regression tests.

The [ownership test](../../zoia_lib/tests/test_editor_ownership.py) flags new direct writes in views and simple local aliases. Review callbacks and mutable values passed into helpers separately. In particular, `_load_patch_modules` retains internal module dictionaries, `_build_patch_dict` uses copies for placement normalization, and Classic insertion prepares detached configs before submitting a change.

| Operation | Owner or exception |
|---|---|
| Shared module and cable lists | RoutingDocument applies value, module and order changes. OptionChange applies validated config and wire replacements. Classic drop callbacks submit a permutation. Rack order is visual. |
| Nested config, stars and pages | ParameterChange and StarChange apply staged fields. PageChange owns stored names. Classic and Pads callbacks submit the same page operations. |
| Classic slider and spinbox | `RoutingDocument.change_parameter` uses the normal knob change for a known input. A stored knob without an addressable jack uses an offline ParameterChange. Review tracks raw values by stable module ID and parameter name. The paired control updates with signals blocked. |
| Classic gain dialog | `RoutingDocument.change_gain` uses the normal pair for compatible jacks. Otherwise it captures the selected row and wire for exact undo. Review compares each parallel gain in file order. Unresolved and ambiguous pairs stay offline. |
| External builder changes | `_sync_classic` invalidates device state and resets the baseline and stacks on a mismatch. `test_builder_changes_invalidate_live_and_old_undo` and `test_legacy_sequencer_uses_saved_output_numbers` exercise direct writes followed by a tab switch. `test_classic_gain_handles_legacy_wire_and_explicit_rows` exercises explicit notification after external cable insertion. |
| Load, native readback and discard | Initial load normalizes placement. Verified readback replaces working data and history. Discard restores document snapshots. |

## State boundaries

| Question | Evidence to inspect | Caveat |
|---|---|---|
| What will be exported? | `selected_modules`, connections, `RoutingDocument.page_records` and `_build_patch_dict` | The builder places missing positions on a serialization copy. Page reads leave working configs unchanged. |
| What differs from the review baseline? | `RoutingDocument.dirty`, differences and `mark_synced` | Baseline covers IDs, values, settings, ordered stars with CCs and stored page names. |
| Which module is this? | Document ID, file index, native page/position and jack | Reordering the file changes indices. Rack display order is visual. Moving a module changes native location. Native reload can replace order and IDs. |
| Can a Live edit start? | Connection identity, `device_state`, review state and backend checks | A clean review alone cannot prove device equality. |
| Did the device accept the change? | LivePatch.state and worker result | Slot, graph revision and values fingerprint guard the next operation. They do not establish persistence. |
| Is the native document complete? | ModuleResult.document and `awaiting_grid` | A graph edit may succeed before native defaults and order are readable. |

## Live recovery and full send

Begin verifies the active patch and creates a backup. Live mutations and full sends use one SDK attempt per request. Separate readback sessions can retry observation. Supported value writes use CHECKED_SET. Other operations retain capability-specific checks and graph verification. A preset can require several writes. Cleanup attempts only acknowledged insertions under the last confirmed guards and can itself fail.

When a structural edit succeeds in a menu, ModuleResult can carry a live graph with no document. The editor stages the visible change and blocks export and send. Further acknowledged edits can advance the state. Retry only `refresh_modules` with the newest state. On verified readback, adopt native order and defaults and rebuild history. If disconnected while incomplete, stop retries and require a fresh read. Clearing the incomplete flag on disconnect would expose provisional data.

Full send builds an entire image, backs up the device patch, requests confirmation and rechecks device state and configuration before writing. Preserve that sequence. File export and device send use different name termination settings. Compare bytes within the same encoding mode.

## Regression cases

These are acceptance targets. Some expose known gaps at the baseline. Start with [routing tests](../../zoia_lib/tests/test_routing_editor.py), [live backend tests](../../zoia_lib/tests/test_zoib_live.py) and [send tests](../../zoia_lib/tests/test_zoib_send.py).

| Area | Exercise | Assert |
|---|---|---|
| Gain | Use the actual Classic dialog on raw 0, 9175, 10000 and 11200. Cancel, apply unchanged, then change and undo. | Exact raw values survive. Raw 9175 means −8.25 dB. Untouched Apply adds no history. |
| Classic knobs and row gains | Drag a Rack knob, edit a stored knob without a routing jack through both Classic controls, or adjust the first parallel cable and an unresolved cable in the dialog. | After processing events and switching tabs, undo and redo reproduce each encoded patch. Review detects a change to the first parallel cable even when the last gain stays unchanged. |
| Classic star history | Drag a Rack knob, click the Classic star checkbox, then enter a CC and switch views. | Each action has one undo step. Undo and redo restore the controls and encoded patch at each step. |
| Supermodule CC allocation | Insert from the Classic tree and through routing with unresolved, repeated and exhausted assignments. Include legacy groups and Classic duplication. | Compare decoded owners and ordered CCs after insertion, undo and redo. Saved groups remain unchanged. |
| CC allocation | On one module set A=10 and B=20, then change B to 21. Exercise the −1 selection. | A stays 10. Display, mapping and encoded assignment agree. |
| Star order | Export interleaved stars in fresh processes with PYTHONHASHSEED set to 1, 2, 3 and 4. | Preserve imported order and identical bytes within one mode. Set iteration cannot define output order. |
| Inline color | Drag a Rack knob, change the Classic color combo, then undo and redo across views. | Preserve earlier history and exact patch bytes at each step, including distinct imported header and display colors. |
| Custom options | Drag a Rack cutoff knob, switch resonance off in Classic, then reset and undo across views. Try disabling a starred or cabled Sync LFO input. | Preserve exact gains and raw knob values across history. Rejection preserves the combo, patch, override and history. |
| Stock options | Exercise both the inline combo and shared Options action with a connected or starred jack that would disappear. | Reject atomically. Check cables, stars, saved bytes, preferences and history. |
| Mixed views | Change a Rack knob, edit a Classic cable, switch tabs, drain Qt events and undo twice. | One change per gesture. Prior history survives. Passive rendering has no patch side effects. |
| Page history | Drag a Rack knob, rename a page, then add and remove an empty page in Pads and the floating Classic layout. | Undo and redo reproduce each export. Mixed Discard restores names and knob values. Sparse names and explicit blank pages round-trip. |
| Classic module history | Drag a Rack knob, then click Classic Add and Remove. Undo and redo each action. | Each action takes one step. Compare encoded patches at every step, including connected modules and noncontiguous selections. |
| Classic duplicate and reorder | Drag a Rack knob, choose Duplicate Module in Classic and move a list row. Undo and redo across views. | Preserve the knob edit, independent configs, stable IDs, exact gains and export bytes. One multi-selection drop adds one history entry. Undo and redo restore the selected group and focused module, including after a tab switch. |
| Structural edits | Insert before a module, paste at a nonzero row, reorder, delete and undo. Include parallel and unresolved cables. | Text endpoints agree with all raw indices. Valid text endpoints take precedence. Incomplete endpoints without a usable fallback fail export. |
| Live recovery | Inject a timeout, stale revision, deferred snapshot with a second edit, and disconnect before readback. | No mutation replay. Only confirmed state advances. Incomplete data stays blocked until verified. |

### ZoiB package dependency checks

[The installer](../../zoia_lib/backend/zoib_packages.py) uses the host SDK to inspect the
verified release files. It checks the RAM load order separately from the set
staged for reboot. The pinned bootloader supplies INSTALL, SCHED and SDLOAD.
Only matching package CRCs establish active providers. When installing extras
on SD, verify the required provider files on the card before any write. Keep
patch-level relationships such as Head reading from Buffer separate from
package interface declarations. Never add an unselected package to the card
to satisfy a missing dependency. Run `zoia_lib.tests.test_zoib_packages` with
`ZOIB_RELEASE_ZIP` pointing to the pinned ZIP to check the native binding.
