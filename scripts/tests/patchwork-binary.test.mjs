import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { createEmptyPatch, duplicateModule, nextFreeCc, editLayoutAndRoutes, editModuleConfigurations, editModuleSettings, insertModule } from "../../web/editor.js";
import { parsePatch } from "../../web/parser.js";
import { customBlocks } from "../../web/moduleconfig.js";

const stock = JSON.parse(readFileSync(new URL("../../web/data/modules.json", import.meta.url)));
const layouts = JSON.parse(readFileSync(new URL("../../web/data/zoib-layouts.json", import.meta.url)));
const parse = (buffer) => parsePatch(buffer, stock, layouts);
const edit = (buffer, patch, updates = {}) => editLayoutAndRoutes(buffer, patch, {
  modules: patch.modules,
  connections: patch.connections,
  pages: patch.pages.map(({ customName }) => customName),
  ...updates
});

function insertStock(buffer, page) {
  return insertModule(buffer, parse(buffer), { typeId: 1, definition: stock[1], page, position: 0 });
}

function customFixture(functionId, options, parameters) {
  const buffer = createEmptyPatch();
  const patch = parse(buffer);
  const record = insertModule(buffer, patch, {
    typeId: 250, definition: {}, page: 0, position: 0, optionIndices: [...options, functionId], parameters
  });
  new DataView(record).setInt32(patch.sections.connectionCountOffset + 8, 0, true);
  return record;
}

test("round-trips sparse and explicitly blank page tables and extends them when named", () => {
  const empty = createEmptyPatch();
  const moduleOnLaterPage = insertStock(empty, 2);
  const patch = parse(moduleOnLaterPage);
  for (const count of [0, 1, 2, 3]) {
    const buffer = edit(moduleOnLaterPage, patch, { pages: ["", "", ""], pageNameCount: count });
    const parsed = parse(buffer);
    assert.equal(parsed.pages.length, 3);
    assert.equal(parsed.sections.storedPageCount, count);
    assert.deepEqual(new Uint8Array(edit(buffer, parsed)), new Uint8Array(buffer));

    const edited = parse(edit(buffer, parsed, { pages: ["", "", "Voices"] }));
    assert.equal(edited.sections.storedPageCount, 3);
    assert.equal(edited.pages[2].name, "Voices");
  }
  const added = parse(edit(moduleOnLaterPage, patch, { pages: ["", "", "", ""], pageNameCount: 4 }));
  assert.equal(added.pages.length, 4);
  assert.equal(added.sections.storedPageCount, 4);
});

test("retains independent header and trailing colors until a color edit", () => {
  const buffer = insertStock(createEmptyPatch(), 0);
  const patch = parse(buffer);
  const module = patch.modules[0];
  assert.ok(patch.sections.hasTrailingColors);
  new DataView(buffer).setInt32(module.headerColorOffset, 3, true);
  const withDeviceColors = parse(buffer);

  const rename = editModuleConfigurations(buffer, withDeviceColors, [{
    name: "Audio", page: 0, position: 0, colorId: 1, parameters: [], optionIndices: module.optionIndices
  }]);
  assert.equal(parse(rename).modules[0].headerColorId, 3);
  assert.equal(parse(rename).modules[0].colorId, 1);
  assert.deepEqual(new Uint8Array(editModuleSettings(buffer, withDeviceColors.modules[0], {
    colorId: 1, parameters: []
  })), new Uint8Array(buffer));

  const recolor = editModuleSettings(rename, parse(rename).modules[0], { colorId: 2, parameters: [] });
  assert.equal(parse(recolor).modules[0].headerColorId, 2);
  assert.equal(parse(recolor).modules[0].colorId, 2);
});

test("recognizes Sync Gate options and jack directions at ID 16", () => {
  const options = [15, 7, 6, 9, 0, 0, 0];
  const buffer = customFixture(16, options, [12345]);
  const patch = parse(buffer);
  const module = patch.modules[0];
  assert.equal(module.type, "Sync Gate");
  assert.deepEqual(module.optionIndices, [...options, 16]);
  assert.deepEqual(module.blocks.map(({ label, type }) => [label, type]), [
    ["request", "cv_in"], ["gate", "cv_out"], ["start", "cv_out"], ["end", "cv_out"]
  ]);
  assert.equal(module.parameters[0].raw, 12345);
  assert.deepEqual(new Uint8Array(edit(buffer, patch)), new Uint8Array(buffer));
});

test("matches every editable ZoiB layout to the 2.6.2 function ID registry", () => {
  const expected = {
    2: "Repitch", 3: "Transport", 4: "Sync LFO", 15: "I/Q", 16: "Sync Gate",
    17: "Buffer", 18: "Head", 192: "Slope Filter", 193: "Poly Pitch"
  };
  assert.deepEqual(Object.fromEntries(Object.entries(layouts).map(([id, { name }]) => [id, name])), expected);
  for (const [id, name] of Object.entries(expected)) {
    const layout = layouts[id];
    const options = [...layout.defaults, ...Array(7 - layout.defaults.length).fill(0)];
    const parameters = customBlocks(layout, options).filter(({ isParam }) => isParam).map(({ default: raw }) => raw);
    const buffer = customFixture(Number(id), options, parameters);
    const patch = parse(buffer);
    assert.equal(patch.modules[0].type, name);
    assert.deepEqual(new Uint8Array(edit(buffer, patch)), new Uint8Array(buffer));
  }

  // Retired IDs plus registry IDs 9 (IR Room) and 14 (NAM) without browser layouts.
  for (const id of [0, 1, 6, 7, 8, 9, 13, 14]) {
    const buffer = customFixture(id, Array(7).fill(0), []);
    const patch = parse(buffer);
    assert.equal(patch.modules[0].type, `ZoiB Custom #${id}`);
    assert.deepEqual(new Uint8Array(edit(buffer, patch)), new Uint8Array(buffer));
  }
});

test("recognizes Poly Pitch conditional gate and pitch outputs at ID 193", () => {
  for (const [options, count] of [
    [[5, 3, 6, 0, 0, 1, 0], 13],
    [[1, 2, 0, 1, 1, 2, 0], 3],
    [[0, 3, 0, 0, 0, 0, 0], 2]
  ]) {
    const buffer = customFixture(193, options, []);
    const patch = parse(buffer);
    assert.equal(patch.modules[0].type, "Poly Pitch");
    assert.equal(patch.modules[0].blocks.length, count);
    assert.deepEqual(new Uint8Array(edit(buffer, patch)), new Uint8Array(buffer));
  }
});

test("does not assign obsolete Slope Filter or Poly Pitch layouts to active IDs", () => {
  for (const [id, options, parameters] of [
    [15, [0, 1, 0, 0, 0, 0, 0], [36988]],
    [16, [5, 3, 6, 0, 0, 1, 0], []],
    [17, [0, 1, 0, 0, 0, 0, 0], [36988]]
  ]) {
    const buffer = customFixture(id, options, parameters);
    const patch = parse(buffer);
    assert.equal(patch.modules[0].type, `ZoiB Custom #${id}`);
    assert.equal(patch.modules[0].customLayout, undefined);
    assert.deepEqual(new Uint8Array(edit(buffer, patch)), new Uint8Array(buffer));
  }
});

test("leaves reused IDs unresolved when neither layout matches", () => {
  const buffer = customFixture(16, Array(7).fill(0), [1, 2]);
  const patch = parse(buffer);
  assert.equal(patch.modules[0].type, "ZoiB Custom #16");
  assert.deepEqual(new Uint8Array(edit(buffer, patch)), new Uint8Array(buffer));
});

test("round-trips original and enabled Transport CV outputs, preserving input values and routes", () => {
  const raw = [13093, 65535, 0];
  const original = customFixture(3, [3, 1, 0, 0, 0, 0, 0], raw);
  const before = parse(original);
  const module = before.modules[0];
  assert.equal(module.type, "Transport");
  assert.equal(module.blocks.length, 3);
  assert.deepEqual(new Uint8Array(edit(original, before)), new Uint8Array(original));

  const enabled = editModuleConfigurations(original, before, [{
    name: "", page: 0, position: 0, colorId: 1, parameters: raw, optionIndices: [3, 1, 0, 0, 1, 0, 0, 3]
  }]);
  const configured = parse(enabled);
  const buffer = edit(enabled, configured, { connections: [{
    sourceModule: 0, sourceBlock: 6, destinationModule: 0, destinationBlock: 2, strengthRaw: 10000
  }] });
  const reparsed = parse(buffer);
  assert.deepEqual(reparsed.modules[0].blocks.filter(({ type }) => type === "cv_out").map(({ label }) => label),
    ["running", "start", "stop", "reset out"]);
  assert.deepEqual(reparsed.modules[0].parameters.map(({ raw }) => raw), raw);
  assert.equal(reparsed.connections[0].sourceBlockName, "reset out");
  assert.deepEqual(new Uint8Array(edit(buffer, reparsed)), new Uint8Array(buffer));
});

test("preserves Poly Pitch detection indices and scopes Auto to the current function ID", () => {
  assert.equal(layouts[193].defaults[5], 3);
  for (const detection of [0, 1, 2, 3]) {
    const current = customFixture(193, [1, 3, 0, 0, 0, detection, 0], []);
    const patch = parse(current);
    assert.equal(patch.modules[0].customLayout.options[5][1][detection], ["Fundamental", "Direct", "Phase", "Auto"][detection]);
    assert.deepEqual(new Uint8Array(edit(current, patch)), new Uint8Array(current));
  }
  const legacy = parse(customFixture(16, [1, 3, 0, 0, 0, 2, 0], [])).modules[0];
  assert.equal(legacy.type, "ZoiB Custom #16");
  const unknown = parse(customFixture(16, [1, 3, 0, 0, 0, 3, 0], [])).modules[0];
  assert.equal(unknown.type, "ZoiB Custom #16");
});

test("recognizes Sync LFO phase and swing inputs without changing older records", () => {
  for (const [phase, swing, params] of [[0, 0, []], [1, 0, [7919]], [0, 1, [32768]], [1, 1, [7919, 32768]]]) {
    const buffer = customFixture(4, [0, 0, 0, 0, 0, phase, swing], params);
    const patch = parse(buffer);
    const module = patch.modules[0];
    assert.equal(module.type, "Sync LFO");
    assert.deepEqual(module.blocks.map(({ label }) => label), ["out", ...(phase ? ["phase"] : []), ...(swing ? ["swing"] : [])]);
    assert.deepEqual(module.parameters.map(({ raw }) => raw), params);
    assert.deepEqual(new Uint8Array(edit(buffer, patch)), new Uint8Array(buffer));
  }
});

test("pins I/Q to ID 15 and Buffer to ID 17 without changing saved IDs", () => {
  assert.equal(layouts[15].name, "I/Q");
  assert.equal(layouts[17].name, "Buffer");
  for (const [id, name] of [[15, "I/Q"], [17, "Buffer"]]) {
    const buffer = customFixture(id, Array(7).fill(0), []);
    const patch = parse(buffer);
    assert.equal(patch.modules[0].type, name);
    assert.deepEqual(new Uint8Array(edit(buffer, patch)), new Uint8Array(buffer));
  }

  const buffer = customFixture(17, Array(7).fill(0), []);
  const routed = edit(buffer, parse(buffer), {
    connections: [{ sourceModule: 0, sourceBlock: 1, destinationModule: 0, destinationBlock: 0, strengthRaw: 9175 }]
  });
  const unresolved = parse(routed);
  assert.equal(unresolved.modules[0].type, "ZoiB Custom #17");
  assert.equal(unresolved.connections[0].strengthRaw, 9175);
  assert.deepEqual(new Uint8Array(edit(routed, unresolved)), new Uint8Array(routed));
});

test("recognizes Head's optional knobs and keeps their raw values", () => {
  const buffer = customFixture(18, [0, 0, 7, 0, 0, 0, 0], [12345, 23456, 34567]);
  const patch = parse(buffer);
  const module = patch.modules[0];
  assert.equal(module.type, "Head");
  assert.deepEqual(module.blocks.map(({ label }) => label), ["time", "spread", "audio out", "gain shape"]);
  assert.deepEqual(module.parameters.map(({ raw }) => raw), [12345, 23456, 34567]);
  assert.deepEqual(new Uint8Array(edit(buffer, patch)), new Uint8Array(buffer));
});

test("duplication preserves native values and earlier star owners without copying cables", () => {
  const original = customFixture(4, [0, 0, 0, 0, 0, 1, 1], [8910, 1112]);
  const base = parse(original);
  const buffer = edit(original, base, {
    connections: [{ sourceModule: 0, sourceBlock: 0, destinationModule: 0, destinationBlock: 2, strengthRaw: 9175 }],
    starred: [{ module: 0, block: 1, midiCc: 0 }, { module: 0, block: 1, midiCc: 9 }, { module: 0, block: 2, midiCc: 127 }]
  });
  const copy = parse(duplicateModule(buffer, parse(buffer), 0, { page: 0, position: 8 }, parse));
  assert.deepEqual(copy.modules.map((module) => module.parameters.map(({ raw }) => raw)), [[8910, 1112], [8910, 1112]]);
  assert.equal(copy.modules[1].position, 8);
  assert.equal(copy.connections.length, 1);
  assert.equal(copy.connections[0].strengthRaw, 9175);
  assert.deepEqual(copy.starred.map(({ module, block, midiCc }) => [module, block, midiCc]),
    [[0, 1, 0], [0, 1, 9], [0, 2, 127], [1, 1, 1], [1, 1, 2], [1, 2, 3]]);
  assert.equal(nextFreeCc(Array.from({ length: 128 }, (_, midiCc) => ({ midiCc }))), null);
});
