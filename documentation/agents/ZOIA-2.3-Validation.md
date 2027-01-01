# ZOIA Librarian 2.3 editor validation

January 1, 2027 · Branch `2.3` · Base `0812f4c0a179d8a9057c5c73a73ec43aa7923c72` plus local changes

## Native Classic reorder verification

On macOS with Qt 6.10.2 and the Cocoa platform plugin, a temporary harness posted Core Graphics mouse events to the visible test editor. The Rack and Classic drags used the desktop mouse event path. The harness observed Qt drop events and model signals without replacing the drop handler or calling `moveRow`. The existing offscreen regression tests remain separate.

A Rack drag changed SV Filter frequency from raw 12345 to 18345. Each Classic gesture started from that same edited patch. The original zero-based IDs were Audio Input 0, Audio Output 1, LFO 2 and SV Filter 3.

| Mouse gesture | Resulting IDs | Qt row moves | Undo steps added | Decoded cable endpoints |
|---|---|---|---|---|
| Drag LFO below SV Filter | 0, 1, 3, 2 | 1 | 1 | 3.3 → 2.1 |
| Command-click Audio Input and LFO, drag both to the end | 1, 3, 0, 2 | 2 | 1 | 3.3 → 1.1 |
| Shift-select Audio Output through LFO, drag both to the top | 1, 2, 0, 3 | 2 | 1 | 1.3 → 3.1 |

Both parallel cables retained raw gains 9175 and 11200 in every case. The first Undo restored the patch with the Rack edit, the second restored the original, and two Redos reproduced both edits. Encoded bytes matched each saved state. The first run showed that undo and redo collapsed group selection to one row. The extended regression test reproduced this on undo, returning only row 0 instead of rows 0 and 2.

After the fix, a second native run verified all three drops. Command-click restored rows 0 and 2 on undo and rows 2 and 3 on redo, with Audio Input focused. Shift-click restored rows 1 and 2 on undo and rows 0 and 1 on redo, with LFO focused. These are zero-based rows. Both groups survived a second reorder undo. The run checked focus against the details panel and routing selector, including redo after undoing and redoing the Rack edit. The full offscreen suite passed 323 tests. The three focused offscreen reorder tests also passed. No hardware was involved.

## Follow-up on the working tree

**The supermodule CC finding is resolved in the working tree.** The independent report below describes the earlier 319-test checkout. The follow-up remains uncommitted on `2.3` at `0812f4c`.

- Before the fix, all eight cases in `test_supermodule_cc_reserves_all_exported_records` failed. The Classic Add button and routing insertion both reused occupied CCs. The cases covered existing unresolved records, earlier repeated records, incoming repeats with an unresolved jack, and all 128 CCs occupied.
- [RoutingDocument](../../zoia_lib/interface/routing_document.py) now stages assignments once at insertion, using the same ordered records as export. The two reported fixtures allocate CC 1. Decoded assignments match after paste, undo and redo. A full allocation leaves the new star unassigned. The saved group is unchanged. Classic duplication and older saved groups have separate coverage.
- All eight cases passed under each of Python hash seeds 1–4. The full offscreen run passed 323 tests. Eight document tests passed with PySide6 imports blocked.
- Removing the Classic snapshot comparison in an isolated probe broke three checks covering stale history, duplicate cables and legacy sequencer jacks. The comparison remains. Explicit external notifications now run synchronously, with no zero-delay timer. The [writer check](../../zoia_lib/tests/test_editor_ownership.py) flags direct view mutations and simple aliases. Indirect writes through helper calls still require review.
- The repository root points to the nested guidance. The focused command already had the corrected module names. This follow-up did not exercise native desktop drag or device hardware, change SDK files, or reconstruct a commit history.

## Original independent validation

**Verdict — keep the fixes and reopen supermodule CC allocation before sign-off.** The four priority regressions have convincing before-and-after evidence. The agent received useful technical guidance. The available history cannot establish how consistently the agent followed the requested sequence.

## Evidence and scope

The [shared conversation](https://chatgpt.com/share/6b37a317-1abc-83e9-ae59-6c75bf34d524?ogimg=plain) returned preview metadata only, including at its canonical URL. I used the [local audit plan and session updates](ZOIA-2.3-Editor-Audit.md), [agent instructions](AGENTS.md) and [architecture notes](ARCHITECTURE.md). The plan's full commit ID matches HEAD. I could not verify the conversation wording, intervening prompts or any separate SDK authorization.

I ran the CI discovery command with the project virtual environment, Python 3.14.2, PySide6 and Qt 6.10.2, on macOS with offscreen Qt. I used a separate git archive of HEAD for the baseline and left the working code and tests unchanged.

| Independent check | Result |
|---|---|
| Clean HEAD before adding probes | 261 tests passed |
| Working tree including untracked modules and tests | 319 tests passed, a net increase of 58 across all work |
| Four current tests replayed against HEAD in the archive | All four failed by assertion, then passed in the working suite |
| Routing document with PySide6 imports blocked | All seven passed |
| Reorder, removal, undo and re-star in fresh processes with hash seeds 1–4 | All eight encoded outputs per run had matching digests across seeds |
| Extra supermodule insertion probes | Two new CC collisions reproduced through encode and decode |

The four replayed tests in [test_routing_editor.py](../../zoia_lib/tests/test_routing_editor.py) were `test_classic_gain_untouched_apply_and_cancel`, `test_classic_cc_change_and_unstar_leave_other_assignments_alone`, `test_interleaved_star_exports_match_across_hash_seeds` and `test_classic_inline_option_rejects_connected_and_starred_jack_changes`. Baseline failures involved the gain control and eligibility, A changing from 10 to 0, incorrect exported stars, and a rejected option changing from cv to tap. The replay establishes regression sensitivity. It cannot establish when those tests were written.

## Open finding — a pasted module can silently share a MIDI CC

**High priority for imported patches with unresolved or repeated stars.** The [architecture contract](ARCHITECTURE.md#classic-stars-and-cc-assignments) reserves their CCs. The [insertion allocator](../../zoia_lib/interface/ZOIALibrarian_editor.py#L991) checks only each existing module's visible `starred_cc` map. [Ordered export](../../zoia_lib/interface/routing_document.py#L156) also emits unresolved records and earlier records for the same parameter. These can hold CCs absent from the map. Both Classic and routing insertion call this allocator at lines 986 and 674. I exercised routing insertion directly.

1. Start with `interleaved_star_patch()` in the routing tests. Change the unresolved module 2, block 99 record to CC 0. For a second case, replace that record with a copy of the first sustain record at CC 7 and set the first sustain record to CC 0. Start each case from a fresh fixture.
2. Encode, parse and reopen. Build a supermodule from only `selected_modules[3:4]` as in `test_supermodule_stars_append_in_saved_order`. Submit `view.doc.add_module("super:0", 1)` through `view._submit`. Its requested CC 21 is already taken.
3. Encode and parse again. In both cases new module 5, block 2 gets CC 0. The existing owner remains module 2, block 99 or module 4, block 6 respectively. Undo removes the new collision and redo restores it.

Reserve all effective exported assignments outside the inserted range, preserving the existing owners. Use the same occupied set for both entry points. Cover these cases, incoming repeated records and full allocation. Assert CC 1 for this fixture and compare decoded assignments after paste, undo and redo. The existing insertion test checks the new module and block pairs without checking their CC values.

## Comparison with the eight sessions

| Session | Assessment |
|---|---|
| S1 · Gain | Pass. Real Classic dialog coverage includes 0, 9175, 10000, 11200, Cancel, unchanged Apply, changed gain, exact undo and legacy or ambiguous rows. |
| S2 · CC and order | Partial. Direct reassignment, unstar, −1, existing duplicates, exhaustion and deterministic ordering pass. The insertion issue above remains. |
| S3 · Options | Strong coverage. Shared staging, rejected connected or starred changes, recalculation rollback, reset, custom modules and sequencer size are exercised. Preference deletion remains separate from patch undo. |
| S4 · History | Pass for tested controls. Mixed Rack and Classic edits retain earlier history. Duplicate and unresolved cables have row-specific tests. |
| S5 · Pages | Pass for tested paths. Passive views and cancelled export preserve placement. Page history and mixed discard cover names and knob values. |
| S6 · Structure | Automated checks pass for endpoint identity, exact gain, feedback, parallel cables and structural history. Native mouse drag remains unverified. CC reservation during insertion is tracked under S2. |
| S7 · Live | Mock checks pass for cancellation, timeout, stale state, delayed readback, disconnect, obsolete workers and partial preset cleanup. Single-attempt sessions cover mutations. No pedal or firmware validation. |
| S8 · Ownership | Retaining the snapshot guard is justified by external writes. Widget-free tests pass. The ownership table helps review, but a complete inventory of aliases and enforcement against new writers is unproven. |

## How well the agent was guided

The plan gave concrete reproductions, named the existing owners, separated acknowledgement from completeness and set observable stop conditions. The code and tests reflect that direction. The changed review assertion checks both star and option differences, and the export test now exercises a Qt model move. I found no evidence in those changes of weakened expectations to force a pass.

The handoff is weaker. All eight sessions are marked uncommitted and the checklist remains unchecked. There is no contemporaneous clean baseline or per-session commit trail. This validation supplies a retrospective baseline. The tree also includes ZoiB 2.6.1 changes, SDK headers and packaging-related edits. Their authorship and authorization cannot be inferred from the diff. Review those separately. Include the untracked `patch_connections.py`, `test_routing_document.py` and any required SDK header when packaging the corresponding changes.

For future sessions, put repository-wide instructions where agents discover them at the root or explicitly reference the nested file. Remove the shell backticks around test module names in [AGENTS.md line 36](AGENTS.md#L36). Record the failing test, passing run, remaining exceptions and commit per session. Use the following commands from the repository root.

```sh
QT_QPA_PLATFORM=offscreen venv/bin/python -m unittest zoia_lib.tests.test_routing_editor zoia_lib.tests.test_zoib_live
QT_QPA_PLATFORM=offscreen venv/bin/python -m unittest discover zoia_lib/tests/ -v
```

Default `git diff --check` flagged four CRLF lines in `patch_encode.py`. Both the index and working copy use CRLF. The check passed with `git -c core.whitespace=cr-at-eol diff --check`. No line-ending rewrite is indicated.
