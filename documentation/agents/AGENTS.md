# Working on ZOIA Librarian

Applies throughout this repository. The editor and ZoiB rules below apply when a change touches those paths. Keep unrelated work scoped to its own subsystem.

## Before changing behavior

1. Read the relevant section of [ARCHITECTURE.md](ARCHITECTURE.md). Check the current implementation and tests for changes since the documented baseline.
2. Search for the operation by UI label, handler, underlying field and test name. Trace one existing caller through validation, mutation, history and serialization. For Live, follow the acknowledgement and failure paths too.
3. Identify the existing owner and which callers can reuse it. If a new implementation is necessary, explain what the existing path cannot represent and how callers will converge. Avoid adding a second writer to keep views synchronized.
4. Check the working tree. Preserve unrelated edits. Keep fixes, migrations and broad formatting changes separate.

For a UI request, start by adapting the existing operation to the new control. A new presentation rarely needs new patch logic.

## Editor changes

- Prefer the existing change types, RoutingDocument and RoutingEditor submission path. Use `stage_options` for supported option changes. Preserve specialized handling for unknown layouts, duplicate cables and legacy patches until equivalent behavior is tested.
- Validate a proposed change before publishing it. Cancel, rejection, unchanged Apply, selection and redraw must leave patch data and history alone. Block Qt signals during programmatic updates when they could trigger mutations.
- Preserve native precision. Never derive stored values from rounded labels. Keep ordered records ordered across processes. Changing one assignment must preserve unrelated assignments.
- Use reset only at a deliberate replacement or invalidation boundary. It accepts a baseline and clears history. Do not use it as a generic refresh.
- Migrate one operation across its entry points at a time. Remove the superseded path when its callers and tests have moved. Retain Classic snapshot detection while untracked writers remain.

## Device changes

- Use the existing MIDI worker and backend. Preserve connection identity, capability checks, backup, confirmation and revision/value guards.
- Commit Live edits only after acknowledgement. Never automatically retry a mutation with an uncertain outcome. A deferred native readback may retry observation using the latest confirmed state.
- Keep export and full send disabled for incomplete module data, including after disconnect. A successful edit does not imply the pedal has saved the patch.
- Use mocks for routine tests. Keep real device writes, firmware installation and changes to the vendored SDK outside a cleanup unless explicitly in scope.

## Verification

For bug fixes, reproduce through the affected entry point and add focused regression coverage. A shared toolbar action exercised on several tabs does not cover independent Classic controls. For refactors, characterize intended behavior first.

Run relevant tests in the project's configured environment. A focused starting point from the repo root is

~~~sh
QT_QPA_PLATFORM=offscreen python -m unittest zoia_lib.tests.test_routing_editor zoia_lib.tests.test_zoib_live
~~~

Use the project's normal Qt setup if offscreen is unavailable. Expand coverage to encoding, custom modules, sending or the full suite as appropriate. See [regression cases](ARCHITECTURE.md#regression-cases). Investigate changed fixtures before updating expectations. Never weaken tests or regenerate goldens simply to get a pass.

## Hand off

Report the existing path reused, old logic removed or retained and why, tests run and any unverified behavior. Update ARCHITECTURE.md when ownership, contracts or verification instructions change. Leave unrelated audit items for separate work.
