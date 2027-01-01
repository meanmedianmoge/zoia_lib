# ZOIA Librarian 2.3 | Editor audit and refactoring plan

**Read-only review · January 1, 2027 · [2.3 at 0812f4c](https://github.com/meanmedianmoge/zoia_lib/commit/0812f4c0a179d8a9057c5c73a73ec43aa7923c72)**

**Release recommendation.** Fix the Classic gain dialog, CC reassignment, star ordering and stock option validation first. Reuse the existing routing edit path. Keep the ZoiB transaction protocol stable. The longer migration can ship in small steps after those fixes.

**How to use this file.** Start at [Session 1](#session-1--protect-cable-values). Pick one unchecked change, follow its evidence links, reproduce it against your checkout, and record the result at the end. Links use the branch tip observed during review. Check for later fixes before editing.

**Evidence boundary.** I traced public source and relevant test bodies through GitHub. No repository writes, application execution, suite run, hardware tests or firmware changes. The only executed experiment was a standalone Python set-order check. “Confirmed” means the code establishes the behavior for the stated input. “Risk” means reachability, intent or impact still needs a test. This covers editor state, export and the Librarian side of live editing. It is not a census of all application widgets, generated UI, platform builds or every repository caller.

## Findings before release

### F1 · Classic can change a cable when Apply receives no edit

**Confirmed · high.** [ZOIALibrarian_editor.py L2378–2427][E2378-2427] reads integer strength, clamps it to 0–100 and overwrites both strength fields on acceptance. [routing_document.py L397–418][D397-418] stores the display field as raw gain divided by 100 with the fraction discarded. [patch_encode.py L164–189][P164-189] prefers the raw field when encoding. The shared [routing_editor.py L286–329][R286-329] control already supports −100.00 to +12.00 dB.

| Starting raw gain from routing | Expected on untouched Apply | Classic result |
|---|---|---|
| 9175 (−8.25 dB) | 9175 | 9100 (−9.00 dB) |
| 10000 (0 dB) | 10000 | 10000 |
| 11200 (+12 dB) | 11200 | 10000 (0 dB) |

Use the raw field when present, fall back to the existing legacy conversion, and stage a value until Apply. A zero raw value is valid. Reusing the shared control with a callback that immediately commits would break Cancel. Preserve the explicit row for ambiguous duplicate cables. [routing_document.py L340–358][D340-358] intentionally rejects ambiguous pairs. See S1 and S4.

### F2 · Editing one CC can move an unrelated assignment

**Confirmed · high.** In [ZOIALibrarian_editor.py L1431–1508][E1431-1508] the changed parameter keeps its requested CC. The occupied set from [ZOIALibrarian_editor.py L1510–1522][E1510-1522] excludes only that parameter. Every other mapped star on the same module consequently competes with its own current assignment.

**Repro.** With only A=10 and B=20 on one module, change B to 21. The occupied set contains 10 and then 21. A sees 10 taken and receives 0. Changing B back need not restore A. The preferred changed value is also kept even if another module owns it. The latter requires a product decision about intentional sharing.

**Separate mismatch.** The spinbox permits −1, but the handler returns without clearing the mapping. The control can show −1 while export keeps the old number. See [ZOIALibrarian_editor.py L3094–3117][E3094-3117] and [ZOIALibrarian_editor.py L2002–2032][E2002-2032]. Choose explicit unassignment or prevent selection and restore the actual value. Preserve existing imported mappings until the user edits them. See S2.

### F3 · Star order can vary across Python processes

**Confirmed source of nondeterminism · high for byte reproducibility.** [ZOIALibrarian_editor.py L2033–2063][E2033-2063] loads star membership into sets. [ZOIALibrarian_editor.py L1391–1429][E1391-1429] also uses a set. [ZOIALibrarian_editor.py L2002–2032][E2002-2032] iterates those names directly, grouped by current module index. [patch_encode.py L212–237][P212-237] writes that sequence in order. This loses original cross-module interleaving and allows within-module order to vary. Sorting names in the CC allocator does not fix export order.

A standalone check inserted frequency, resonance and gain into a set in that order. With PYTHONHASHSEED 1, 2, 3 and 4, the first item was respectively frequency, frequency, gain and resonance. All four sequences differed. This demonstrates the Python mechanism only. Verify the encoded patch in S2.

**Safe default.** Preserve incoming ordered star records across modules. Resolve them against stable module identities and jack identity when indices move. Append newly starred controls in a documented order. Keep a set for membership if useful. Never silently alphabetize an existing performance layout. Check on hardware whether the displayed order is significant. Preserve unknown records or warn before losing them.

### F4 · Classic inline stock options bypass the shared safety checks

**Confirmed path difference · high risk to cables and stars.** The inline combo invokes [ZOIALibrarian_editor.py L2882–2940][E2882-2940] and [ZOIALibrarian_editor.py L2979–3002][E2979-3002]. It changes options before recalculation. [ZOIALibrarian_editor.py L3154–3201][E3154-3201] catches several errors without reverting and filters unavailable stars and CCs. The shared dialog instead stages a copy, validates star and connected-jack identity, handles sequencer saved data and checks the step limit in [routing_options.py L81–167][O81-167]. A cable can survive with a changed jack meaning on the direct path. The exact exported result depends on the module.

**Test gap.** [test_routing_editor.py L641–675][T641-675] loops over tabs but triggers the same shared Options action. [test_routing_editor.py L675–695][T675-695] calls the validator directly. Neither interaction proves Classic’s inline combo reaches it. Reuse the existing fixture with cable 2.3 → 2.0, raw 8123, and option slot 3 set to 1. Repeat with cv_control starred. Test the real combo and shared action separately. See S3.

**Reset requires care.** [ZOIALibrarian_editor.py L3004–3025][E3004-3025] removes and saves the default override before rebuilding stock settings. Decide whether “Reset” should also forget a persistent override. Validate the proposed patch first. Keep that preference operation separate from patch undo. Custom options already have a different layout-aware path at [ZOIALibrarian_editor.py L2952–2977][E2952-2977].

## State and design findings

### F5 · Classic synchronization can accept unrelated edits as a new baseline

**Confirmed behavior, partly intentional.** Classic add/remove/gain writes directly at [ZOIALibrarian_editor.py L2339–2427][E2339-2427]. The refresh hook [ZOIALibrarian_editor.py L3339–3341][E3339-3341] schedules a zero-delay check. [routing_editor.py L546–595][R546-595] compares modules, wires and page fields against a deep copy. On mismatch it clears device eligibility and calls [routing_document.py L70–104][D70-104], which renumbers identities, rebuilds routing, marks the current state synced and empties both history stacks.

Make a Rack knob edit, then remove a cable via Classic’s own button. Drain Qt events. The knob value can remain in the patch while disappearing from Review and Undo. This is loss of edit history, not proof of lost patch bytes. [test_routing_editor.py L1300–1307][T1300-1307] expects invalidation for an out-of-band builder change, though it does not seed a nonempty undo stack. Keep that fallback for untracked writes until each writer migrates. See S4–S6.

### F6 · Review, discard and hardware eligibility cover different fields

**Confirmed coverage gap.** [routing_document.py L108–128][D108-128] compares identities, values and settings. [routing_options.py L30–38][O30-38] includes color, choices and position. Page names, stars and CC assignments have no corresponding entries. [ZOIALibrarian_editor.py L3303–3337][E3303-3337] and [routing_editor.py L747–756][R747-756] invalidate device state for pages. Star and CC handlers mutate configs without a direct equivalent notification. A later Classic comparison may notice the edit and reset the baseline. [routing_editor.py L1204–1228][R1204-1228] synchronizes before starting Live, so a temporarily enabled checkbox alone does not establish an unsafe write.

**Risk to test.** Discard restores modules and connections but leaves pending page fields alone. A rename plus a knob edit can produce a confusing partial discard or history reset depending on the view. Define the scope of Review explicitly and test leaving Classic before and after processing events. See S2 and S5.

### F7 · Asking for pages can mutate placement

**Confirmed conditional write.** [routing_document.py L83–104][D83-104] calls the full patch builder just to read pages. [ZOIALibrarian_editor.py L1942–1987][E1942-1987] assigns a position when the field is falsey. [ZOIALibrarian_editor.py L2549–2583][E2549-2583] writes placement back to the supplied config. Even the page layout and an export cancelled at the CPU warning can reach the builder first ([ZOIALibrarian_editor.py L220–230][E220-230], [ZOIALibrarian_editor.py L1701–1728][E1701-1728]). Missing positions, empty lists and scalar zero warrant separate tests. A normal list containing zero is truthy.

Move placement to explicit insert/load normalization. Extract a read-only page calculation before replacing the full builder calls. Do not change valid native positions or assign a new location during a passive refresh. See S5.

### F8 · Endpoint strings and raw indices must agree

**Risk with a concrete failure condition.** [patch_encode.py L164–189][P164-189] selects all four raw endpoint fields based solely on presence of strength_raw. Missing indices default to zero. Reorder, index shifting and both preset paths each rebuild endpoints independently ([ZOIALibrarian_editor.py L647–693][E647-693], [ZOIALibrarian_editor.py L2133–2166][E2133-2166], [ZOIALibrarian_editor.py L969–992][E969-992], [routing_document.py L188–205][D188-205]). Valid paths often populate all fields correctly. A malformed or partial dictionary with textual endpoints and raw gain can encode a different cable. Verify reachability with saved presets before treating it as a shipped corruption bug.

Use one endpoint conversion helper at the existing boundaries. Explain conflicts, preserve unsupported native records, and reject genuinely unresolved writes. Do not silently replace missing data with zero. See S6.

### F9 · Hardware acknowledgement and document completeness are separate

**Architectural risk.** [routing_editor.py L1279–1332][R1279-1332] can receive a confirmed graph with no native document. The UI stages the visual result, resets history and schedules readback. [routing_editor.py L1134–1168][R1134-1168] blocks export and send while incomplete. [routing_editor.py L1247–1277][R1247-1277] preserves that protection across stop/disconnect. Clearing awaiting_grid on every invalidation would re-enable export too early. [test_routing_editor.py L1336–1363][T1336-1363] verifies a second edit and later readback using the newest state.

Preserve this behavior. Verify the actual send/export entry points also reject incomplete data if invoked outside the buttons. Reconcile worker results only for the active transfer and connection. [ZOIALibrarian_midi.py L774–790][M774-790] already checks sender identity. A stale completion race has not been demonstrated. See S7.

### F10 · The document still calls back into its UI owner

**Design concern.** [routing_document.py L266–332][D266-332] requires editor lists, geometry, layout lookup, label formatting and reindexing. [routing_document.py L379–418][D379-418] reaches into the editor for parameter changes. The editor in turn schedules Classic synchronization. This makes independent model tests expensive and encourages parallel implementations. Extract one pure operation at a time. Leave Qt presentation, MIDI scheduling and native protocol guards in place. Defer worker redesign until there is a demonstrated failure or a much simpler equivalent. See S6–S8.

## State ownership and execution map

| State | Initialization and writers today | Readers, invalidation and intended owner |
|---|---|---|
| Source patch, catalog, layouts and connection ID | Incoming copy [ZOIALibrarian_editor.py L352–366][E352-366], initial lists and state [ZOIALibrarian_editor.py L518–540][E518-540], native reload [routing_editor.py L1102–1132][R1102-1132] | [ZOIALibrarian_editor.py L1895–1926][E1895-1926] retains internal module dicts. Treat patch_dict as working metadata. Use a separate snapshot for baseline comparisons. |
| Module order, configs, IDs and next ID | Classic append, duplicate, delete and reorder [ZOIALibrarian_editor.py L589–608][E589-608], [ZOIALibrarian_editor.py L773–809][E773-809], [ZOIALibrarian_editor.py L643–693][E643-693]. Document insert/delete [routing_document.py L259–282][D259-282] | Routing points, labels, export and undo depend on order. Reset regenerates IDs. Keep stable identities within document history. |
| Parameters, raw arrays and display values | Load restores precision. Classic [ZOIALibrarian_editor.py L1329–1389][E1329-1389] tries [routing_editor.py L546–562][R546-562] before fallback. [routing_document.py L397–418][D397-418] calls the setter. | [routing_document.py L320–332][D320-332] builds knob lookup. Keep native precision at edit boundaries. Stock normalized values and custom raw arrays have different storage rules. |
| Wires, gain, endpoint keys and ambiguity | Classic direct edits, document changes, structural shifts and preset insertion | [routing_document.py L83–104][D83-104] derives values and ambiguous pairs. Document owns ordered wires. Rebuild projections after structural changes. |
| Options, color, blocks, saved state and overrides | Inline handlers, Reset, custom layout edits and [routing_options.py L51–80][O51-80] staged changes | Jack identity, visible controls and export depend on these. Document owns configuration. Preferences own defaults. |
| Stars and CCs | Loaded from file, edited by widgets, remapped on preset insertion [ZOIALibrarian_editor.py L994–1056][E994-1056] | Export consumes ordered records. Track membership and assignments through undo and module reindexing. |
| Pending names, page list, current page | Builder merges source names and overrides. Layout edits pending fields. Native reload clears both. | Document owns names. Views own transient navigation. Preserve sparse names, trailing empty pages and the Live virtual page separately. |
| Baseline, original modules/wires/settings and history | [routing_document.py L108–128][D108-128], [routing_document.py L379–396][D379-396]. Reset clears stacks. Successful live value commit and full send advance baseline [routing_editor.py L1061–1069][R1061-1069], [routing_editor.py L1279–1290][R1279-1290] | Review, discard and mode gating. Acknowledgement, file export and pedal Save have distinct meanings. Preserve structural history clears. |
| Classic snapshot, timer, drawing guard, selection, filters | [routing_editor.py L546–595][R546-595], [routing_editor.py L822–840][R822-840], [routing_editor.py L877–895][R877-895] | Keep focus, filtering and selection local. Re-resolve after index changes. Retire comparison only after migrating direct writers. |
| Device state, live graph, pending action, busy and incomplete flags | Begin verifies state and backup [zoib_live.py L119–134][L119-134]. Submit stores pending. Completion adopts results. Disconnect invalidates. | Editor coordinates one request with one result. Backend owns device checks. Incomplete data survives loss of the session. |
| Transfer, origin, cancellation and polling | [ZOIALibrarian_midi.py L80–145][M80-145] dispatches jobs. [ZOIALibrarian_midi.py L707–735][M707-735] suspends polling. [ZOIALibrarian_midi.py L475–504][M475-504] handles disconnect. | [ZOIALibrarian_midi.py L774–808][M774-808] routes completion. Preserve serialized access, worker identity and confirmation handling. |

### Trace by gesture

- **Knob.** Classic slider/spinbox → classic_parameter → document change and commit. Rack release [routing_rack.py L650–667][K650-667] → [routing_rack.py L700–710][K700-710] → [routing_editor.py L1022–1068][R1022-1068]. Classic’s slider has 101 positions and its spinbox five decimals [ZOIALibrarian_editor.py L3069–3091][E3069-3091]. Test equivalent values and untouched precision separately.
- **Cable.** Block emits pair selection [routing_simple.py L331–375][B331-375]. Matrix click selects/connects [routing_editor.py L877–895][R877-895]. Rack emits a patch request. Shared gain/toggle [routing_editor.py L1002–1024][R1002-1024] → change → submit. Selection alone need not write. Classic offline list has independent handlers. Live Classic switches controls [ZOIALibrarian_editor.py L1265–1275][E1265-1275].
- **Modules.** Shared add/remove/options [routing_editor.py L664–745][R664-745] → [routing_document.py L129–206][D129-206] or staged options. Physical page drop validates footprint [ZOIALibrarian_editor.py L3271–3301][E3271-3301] → [routing_editor.py L757–765][R757-765]. Classic list reorder changes indices. Rack display reorder is visual [test_routing_editor.py L1052–1062][T1052-1062]. Test these separately.
- **Groups.** Classic inserts at row [ZOIALibrarian_editor.py L915–992][E915-992]. Document stages members and internal cables [routing_document.py L129–258][D129-258]. Live backend adds modules, parameters and wires [zoib_live.py L188–227][L188-227]. Rollback attempts only acknowledged additions and can itself fail.
- **Undo and discard.** [routing_editor.py L1025–1068][R1025-1068] submits inverse or prior change. [routing_document.py L379–396][D379-396] moves stacks. [routing_editor.py L1170–1188][R1170-1188] calls discard. Live structural undo is restricted. Native replacement can reorder modules, so prior index-based inverses become unsafe.
- **Export and send.** [ZOIALibrarian_editor.py L1701–1766][E1701-1766] and [ZOIALibrarian_editor.py L1853–1875][E1853-1875] build and encode in order mode. Send also terminates names. [zoib.py L703–739][Z703-739] backs up, confirms, checks catalog and rechecks state. Compare bytes within the same mode and decoded fields across modes.
- **Live.** [routing_editor.py L1204–1255][R1204-1255] → [ZOIALibrarian_midi.py L707–735][M707-735] → [zoib_live.py L326–384][L326-384] for values/wires or [zoib_live.py L228–310][L228-310] for modules → [routing_editor.py L1279–1332][R1279-1332]. Preserve checked writes, legacy fallback, graph verification and deferred readback. Retry observation only.

## Incremental refactoring plan

Each checkbox is a proposed reviewable change. Keep a failing reproduction and fix in the same mergeable commit. Run focused tests and the project suite at each stop. Revert steps in reverse dependency order if necessary. Leave unrelated formatting and frameworks out of these diffs.

### Session 1 — Protect cable values

**F1 · baseline only**

- [x] Record checkout SHA, Python/Qt versions and existing failures. Extend [test_routing_editor.py L862–899][T862-899] using the actual Classic dialog after a routing edit. Cover Cancel, untouched Apply, changed Apply, zero, 9175, 10000 and 11200, plus a legacy strength-only wire.
- [x] Replace the percentage-only conversion. Stage raw gain and call the existing edit path once on acceptance for supported pairs. Preserve safe row-specific handling for duplicate and unknown pairs.

**Stop when** untouched Apply preserves bytes, history, review and device eligibility. Changed gain undoes to the exact integer. Remove the integer-only write and keep snapshot fallback.

### Session 2 — Stabilize CCs and star records

**F2, F3, F6 · baseline only · separate commits**

- [x] Add A=10/B=20 → B=21 and unstar-B cases. Reserve other owners once. Define −1, duplicate requests, CC 0/127, full allocation and imported duplicates. Compare visible spinbox, CC map and parsed export. Remove the redundant allocation call in the toggle handler after proving single allocation.
- [x] Use three stars on one module interleaved with another module’s star. Export in fresh interpreters with PYTHONHASHSEED set before startup to 1, 2, 3 and 4. Compare ordered decoded triples and bytes in one mode. Repeat after reorder, delete/undo and unstar/re-star. Replace unordered traversal. Keep set lookup if useful.

**Stop when** a CC edit changes only the intended mapping, all seeds agree and untouched imported order survives. Fixing the production hash seed would mask the issue.

### Session 3 — Make stock options atomic

**F4 · use S2 star coverage**

- [x] Exercise the real combo, shared Options action and Reset with F4’s connected and starred cases. Force a recalculation exception. Compare settings, blocks, saved data, stars, wires, overrides and history before and after rejection.
- [x] Map the combo name to the shared stage_options slot. Respect sequencer menu order [routing_options.py L124–146][O124-146]. Restore rejected controls with signals blocked. Validate relocation before commit. Separate preference deletion from patch change.
- [x] Test a custom layout, an unknown layout and an oversized sequencer. Retain layout resolution and binary padding rules.

**Stop when** rejection has zero side effects and acceptance adds one history entry. Remove write-before-validation logic only for migrated controls.

### Session 4 — Route Classic edits through history

**F5, F10 · after S1**

- [x] Edit a Rack knob, add and remove a Classic cable, undo twice, redo twice and discard. Check after each operation and after draining Qt events. Repeat with duplicate endpoints and an unresolved jack.
- [x] Migrate Classic connect/disconnect to document changes. Preserve Classic compatibility checks and selection. Keep slider reconstruction outside its signal. Identify every remaining parameter fallback.

**Stop when** each supported gesture records one change, prior history survives and switching tabs creates none. Remove direct append/pop for migrated paths. Retain the external-change reset at [test_routing_editor.py L1300–1307][T1300-1307].

### Session 5 — Separate page reads from patch writes

**F6, F7 · after S2 and S4**

- [x] Snapshot working configs before any build. Exercise tab switches, layout, cancelled export, repeated build and missing placement. Include sparse names, page 64, trailing pages and temporary Live page [test_routing_editor.py L780–844][T780-844].
- [x] Extract pure page calculation. Normalize placement at load or insert. Make page and star edits reviewable and reversible or explicitly define a narrower review scope with safe preservation on discard.

**Stop when** repeated reads cause no mutation and mixed discard has one tested meaning. Remove duplicate overlays once the same names survive export and reload.

### Session 6 — Consolidate structure and endpoint remapping

**F5, F8, F10 · after S3–S5**

- [x] Test insert-before, multiselect deletion, reorder, paste at nonzero row, self-feedback and parallel cables. Assert raw/text agreement, both endpoint identities and exact gain after encode/decode, undo and redo. Include missing raw fields with nonzero text endpoints.
- [ ] Extract one pure remapper. Migrate one caller per commit. Preserve row order, group placement, overrides and CC rules. Keep physical movement separate from numeric reindexing.

**Stop when** structural edits preserve identity. Remove each duplicated remapping loop as its last caller migrates. Keep native readback as an explicit replacement boundary.

### Session 7 — Verify live recovery

**F9 · tests can start immediately, transition cleanup after S4–S6**

- [x] Extend [test_routing_editor.py L1281–1300][T1281-1300], [test_routing_editor.py L1336–1395][T1336-1395] and the [live backend tests](https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_zoib_live.py) using mocks. Smoke test with a backed-up disposable patch if hardware is available.
- [x] Consolidate only equivalent transitions. Keep LivePatch, ModuleResult and worker identity. Guard action entry points if direct calls bypass the incomplete-document protection.

| Event | Required evidence |
|---|---|
| Cancel full send | No put, local changes preserved, no false success |
| Timeout after possible write | One attempt, no optimistic commit, fresh read required |
| Wrong slot, revision or values | Reject stale edit, no adoption of unverified state |
| Busy capture, second edit, grid returns | One structural write, latest state used, defaults replaced once |
| Stop or disconnect during deferred readback | Timer stops, export/send stay unavailable until data is complete |
| Old worker finishes after reconnect | No mutation of new editor or session |
| Preset fails halfway and cleanup conflicts | No blind replay or unrelated delete, warn about partial insertion |

**Stop when** request counts, document, eligibility and history agree after each event. Remove repeated transition code only. Preserve backups, cancellation, confirmation and protocol guards.

### Session 8 — Retire legacy detection and prevent regressions

**F5, F10 · after all relevant writers migrate**

- [x] Inventory remaining writes to selected_modules, connections, nested config dicts, pending pages and stars. Include aliases and callbacks. Record the owning operation or load/reset exception.
- [x] Move pure helpers behind the document as needed. Test one complete edit → undo → redo without constructing Qt widgets. Leave presentation labels and rendering in the UI.
- [x] Remove timer, snapshot and comparison together only if no writer relies on them. Otherwise document remaining callers. Keep explicit snapshots for undo, cancellation and hardware recovery.
- [x] Gate changes on deterministic fixtures and equivalent operations through distinct UI entry points. Flag new direct writers against the inventory. Search results need human review because they miss aliases. Record intentional binary normalization beside each fixture.

**Stop when** adding a view requires no new mutation logic. Defer a general state machine, worker rewrite or file split unless a failing case justifies it.

## Session handoff

Suggested focused run from the repository root in the project environment. These commands were not executed during the audit. Use the project’s Qt setup if the offscreen plugin is unavailable.

~~~sh
git rev-parse HEAD
git status --short
QT_QPA_PLATFORM=offscreen python -m unittest zoia_lib.tests.test_routing_editor zoia_lib.tests.test_zoib_live
~~~

**Prompt for the next coding assistant**

> Work on the first unfinished checkbox in the selected session. Compare HEAD with the linked implementation and inspect its callers and tests first. If already fixed, show the covering test. Otherwise reproduce through the actual entry point, reuse the existing owner and make the smallest reversible change. Preserve unrelated behavior and fixtures. Report the old path removed, tests run, outstanding risks and next checkbox. Stop before unrelated cleanup.

| Session | Commit | Verification and remaining exceptions |
|---|---|---|
| S1 · Cable precision | Uncommitted | **Verified.** Classic gain dialog preserves bytes on Cancel and unchanged Apply. Changed gain undoes exactly. Legacy, duplicate and unknown wires retain row-specific handling. |
| S2 · CC and order | Uncommitted | **Verified.** Classic CC reassignment and unstar preserve other owners. Interleaved imported stars export identically under Python hash seeds 1–4. Star and CC controls preserve earlier Rack history. The [independent validation](ZOIA-2.3-Validation.md) exposed paste collisions. All eight new cases failed before the fix and passed under each of seeds 1–4 after insertion adopted the ordered export records. Classic and routing preserve existing owners through paste, undo and redo. |
| S3 · Options | Uncommitted | **Verified.** Shared validation rejects connected or starred jack changes in the inline combo and rolls back failed recalculation. Stock and custom options, Reset and inline color use shared history. Preference deletion remains outside patch undo. |
| S4 · History | Uncommitted | **Verified for migrated controls.** Classic cable add/remove preserve earlier Rack edits through undo, redo and discard. Duplicate and unresolved rows restore exactly. Module add/remove, duplication and reorder also preserve Rack history. See S8 for exceptions. |
| S5 · Pages | Uncommitted | **Verified.** Switching views, refreshing layouts and cancelling export preserve positions. Rename, add and remove through Pads and floating Classic controls preserve Rack history. Mixed discard restores page names and knob values. |
| S6 · Structure | Uncommitted | **Verified.** One remapper keeps raw and text endpoints aligned and gains exact across reorder, insert, delete and paste, including feedback and parallel wires. Native macOS mouse drags passed for single, contiguous and noncontiguous selections. Each drop added one undo step and preserved the earlier Rack edit. Group undo and redo restored both the selected modules and focus. See [native results](ZOIA-2.3-Validation.md#native-classic-reorder-verification). |
| S7 · Live recovery | Uncommitted | **Verified with mocks.** Cancellation, single-attempt writes, stale edits, deferred readback and export/send blocking after disconnect are covered. A queued completion from the previous connection leaves the new editor and Live session intact. A revision conflict after two confirmed preset inserts and a third timeout stops cleanup before any delete or replay and warns of partial insertion. Existing guards retained. Full offscreen suite passed 316 tests. No hardware run. |
| S8 · Cleanup | Uncommitted | **Classic writers migrated.** Actual controls preserve Rack history. Removed the delayed notification timer. Three tests failed without the snapshot comparison, so it remains for external writes. The ownership test covers direct view writes and simple aliases. Helper calls still require review. Eight Qt-free document tests and 323 offscreen suite tests passed on branch `2.3` at `0812f4c` plus working changes, Python 3.14.2 and PySide6/Qt 6.10.2. Independent clean baseline of 261 tests recorded retrospectively. |

The S6 remapper is in place. Its per-caller commit requirement remains unchecked because the work is uncommitted. Hardware behavior remains unverified. See the [validation follow-up](ZOIA-2.3-Validation.md) for evidence and scope.

[E2378-2427]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L2378-L2427
[D397-418]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L397-L418
[P164-189]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/backend/patch_encode.py#L164-L189
[R286-329]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L286-L329
[D340-358]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L340-L358
[E1431-1508]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1431-L1508
[E1510-1522]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1510-L1522
[E3094-3117]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L3094-L3117
[E2002-2032]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L2002-L2032
[E2033-2063]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L2033-L2063
[E1391-1429]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1391-L1429
[P212-237]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/backend/patch_encode.py#L212-L237
[E2882-2940]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L2882-L2940
[E2979-3002]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L2979-L3002
[E3154-3201]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L3154-L3201
[O81-167]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_options.py#L81-L167
[T641-675]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_routing_editor.py#L641-L675
[T675-695]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_routing_editor.py#L675-L695
[E3004-3025]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L3004-L3025
[E2952-2977]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L2952-L2977
[E2339-2427]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L2339-L2427
[E3339-3341]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L3339-L3341
[R546-595]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L546-L595
[D70-104]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L70-L104
[T1300-1307]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_routing_editor.py#L1300-L1307
[D108-128]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L108-L128
[O30-38]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_options.py#L30-L38
[E3303-3337]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L3303-L3337
[R747-756]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L747-L756
[R1204-1228]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1204-L1228
[D83-104]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L83-L104
[E1942-1987]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1942-L1987
[E2549-2583]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L2549-L2583
[E220-230]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L220-L230
[E1701-1728]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1701-L1728
[E647-693]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L647-L693
[E2133-2166]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L2133-L2166
[E969-992]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L969-L992
[D188-205]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L188-L205
[R1279-1332]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1279-L1332
[R1134-1168]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1134-L1168
[R1247-1277]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1247-L1277
[T1336-1363]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_routing_editor.py#L1336-L1363
[M774-790]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_midi.py#L774-L790
[D266-332]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L266-L332
[D379-418]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L379-L418
[E352-366]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L352-L366
[E518-540]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L518-L540
[R1102-1132]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1102-L1132
[E1895-1926]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1895-L1926
[E589-608]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L589-L608
[E773-809]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L773-L809
[E643-693]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L643-L693
[D259-282]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L259-L282
[E1329-1389]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1329-L1389
[R546-562]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L546-L562
[D320-332]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L320-L332
[O51-80]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_options.py#L51-L80
[E994-1056]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L994-L1056
[D379-396]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L379-L396
[R1061-1069]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1061-L1069
[R1279-1290]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1279-L1290
[R822-840]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L822-L840
[R877-895]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L877-L895
[L119-134]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/backend/zoib_live.py#L119-L134
[M80-145]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_midi.py#L80-L145
[M707-735]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_midi.py#L707-L735
[M475-504]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_midi.py#L475-L504
[M774-808]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_midi.py#L774-L808
[K650-667]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_rack.py#L650-L667
[K700-710]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_rack.py#L700-L710
[R1022-1068]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1022-L1068
[E3069-3091]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L3069-L3091
[B331-375]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_simple.py#L331-L375
[R1002-1024]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1002-L1024
[E1265-1275]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1265-L1275
[R664-745]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L664-L745
[D129-206]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L129-L206
[E3271-3301]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L3271-L3301
[R757-765]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L757-L765
[T1052-1062]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_routing_editor.py#L1052-L1062
[E915-992]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L915-L992
[D129-258]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_document.py#L129-L258
[L188-227]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/backend/zoib_live.py#L188-L227
[R1025-1068]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1025-L1068
[R1170-1188]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1170-L1188
[E1701-1766]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1701-L1766
[E1853-1875]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/ZOIALibrarian_editor.py#L1853-L1875
[Z703-739]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/backend/zoib.py#L703-L739
[R1204-1255]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_editor.py#L1204-L1255
[L326-384]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/backend/zoib_live.py#L326-L384
[L228-310]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/backend/zoib_live.py#L228-L310
[T862-899]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_routing_editor.py#L862-L899
[O124-146]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/interface/routing_options.py#L124-L146
[T780-844]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_routing_editor.py#L780-L844
[T1281-1300]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_routing_editor.py#L1281-L1300
[T1336-1395]: https://github.com/meanmedianmoge/zoia_lib/blob/0812f4c0a179d8a9057c5c73a73ec43aa7923c72/zoia_lib/tests/test_routing_editor.py#L1336-L1395
