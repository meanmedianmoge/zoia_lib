const encoder = new TextEncoder();

function writeFixedText(bytes, offset, value) {
  const encoded = encoder.encode(value.trim());
  if (encoded.length > 16) throw new Error(`“${value}” is longer than the ZOIA 16-byte name limit.`);
  bytes.fill(0, offset, offset + 16);
  bytes.set(encoded, offset);
}

export function editPatchNames(buffer, patch, { patchName, pages, modules }) {
  const output = buffer.slice(0);
  const bytes = new Uint8Array(output);
  if (patchName !== patch.name) writeFixedText(bytes, patch.nameOffset, patchName || "Untitled patch");
  patch.pages.forEach((page) => {
    if (Number.isInteger(page.nameOffset) && pages[page.number] !== undefined && pages[page.number] !== page.name) writeFixedText(bytes, page.nameOffset, pages[page.number]);
  });
  patch.modules.forEach((module) => {
    if (Number.isInteger(module.nameOffset) && modules[module.number] !== undefined && modules[module.number] !== module.customName) writeFixedText(bytes, module.nameOffset, modules[module.number]);
  });
  return output;
}

export function editModuleSettings(buffer, module, { colorId, parameters }) {
  if (!Number.isInteger(colorId) || colorId < 1 || colorId > 15) throw new Error("Choose a valid ZOIA module color.");
  if (!Array.isArray(parameters) || parameters.length !== module.parameters.length) throw new Error("The saved parameter list is incomplete.");
  const output = buffer.slice(0);
  const view = new DataView(output);
  if (colorId !== module.colorId) view.setInt32(module.headerColorOffset, colorId, true);
  if (Number.isInteger(module.colorOffset)) view.setInt32(module.colorOffset, colorId, true);
  parameters.forEach((value, index) => {
    const raw = Number(value);
    if (!Number.isInteger(raw) || raw < 0 || raw > 65535) throw new Error(`${module.parameters[index].name} must be a whole number from 0 to 65535.`);
    view.setInt32(module.parameters[index].offset, raw, true);
  });
  return output;
}

export function migrateLegacyIq(buffer, patch, index) {
  const offset = patch.modules[index]?.legacyIqIdOffset;
  if (!Number.isInteger(offset) || new Uint8Array(buffer)[offset] !== 17) {
    throw new Error("This record and its wiring do not match older I/Q.");
  }
  // I/Q's input and two outputs kept their jack numbers. The function ID
  // byte is the only field that changes, even with parallel or self cables.
  const output = buffer.slice(0);
  new Uint8Array(output)[offset] = 15;
  return output;
}

export function editModuleConfigurations(buffer, patch, configurations) {
  if (!Array.isArray(configurations) || configurations.length !== patch.modules.length) throw new Error("The module configuration list is incomplete.");
  const records = patch.modules.map((module, index) => {
    const config = configurations[index];
    if (!config) return buffer.slice(module.recordOffset, module.recordOffset + module.recordLength);
    if (config.colorId !== module.colorId && (!Number.isInteger(config.colorId) || config.colorId < 1 || config.colorId > 15)) throw new Error(`Module ${index + 1} has an invalid color.`);
    if (!module.panel && (!Number.isInteger(config.page) || config.page < 0 || config.page > 63 || !Number.isInteger(config.position) || config.position < 0 || config.position > 39)) throw new Error(`Module ${index + 1} has an invalid placement.`);
    if (!Array.isArray(config.parameters) || config.parameters.some((value) => !Number.isInteger(value) || value < 0 || value > 65535)) throw new Error(`Module ${index + 1} has invalid parameter values.`);
    const savedLength = module.savedDataLength || 0; const sizeWords = 14 + config.parameters.length + savedLength / 4;
    const record = new ArrayBuffer(sizeWords * 4); const bytes = new Uint8Array(record); const view = new DataView(record);
    bytes.set(new Uint8Array(buffer, module.recordOffset, Math.min(40, module.recordLength)), 0);
    view.setInt32(0, sizeWords, true); view.setInt32(12, module.panel ? 127 : config.page, true); view.setInt32(16, config.colorId === module.colorId ? module.headerColorId : config.colorId, true); view.setInt32(20, module.panel ? module.position : config.position, true); view.setInt32(24, config.parameters.length, true);
    bytes.fill(0, 32, 40); (config.optionIndices || []).slice(0, 8).forEach((value, optionIndex) => { bytes[32 + optionIndex] = Number(value) || 0; });
    config.parameters.forEach((value, parameterIndex) => view.setInt32((10 + parameterIndex) * 4, value, true));
    if (savedLength) bytes.set(new Uint8Array(buffer, module.savedDataOffset, savedLength), (10 + config.parameters.length) * 4);
    if (config.name === module.customName && Number.isInteger(module.nameOffset)) {
      bytes.set(new Uint8Array(buffer, module.nameOffset, 16), record.byteLength - 16);
    } else {
      writeFixedText(bytes, record.byteLength - 16, config.name);
    }
    return record;
  });
  const moduleBytes = records.reduce((sum, record) => sum + record.byteLength, 0);
  const oldModuleBytes = patch.sections.connectionCountOffset - 24; const delta = moduleBytes - oldModuleBytes;
  const newEnd = patch.sections.dataEndOffset + delta;
  if (newEnd > buffer.byteLength) throw new Error("This patch has no remaining binary space for those module options.");
  const output = new ArrayBuffer(buffer.byteLength); const bytes = new Uint8Array(output); const view = new DataView(output);
  bytes.set(new Uint8Array(buffer, 0, 24), 0); let cursor = 24;
  records.forEach((record) => { bytes.set(new Uint8Array(record), cursor); cursor += record.byteLength; });
  bytes.set(new Uint8Array(buffer, patch.sections.connectionCountOffset, patch.sections.dataEndOffset - patch.sections.connectionCountOffset), cursor);
  if (patch.sections.hasTrailingColors) configurations.forEach((config, index) => view.setInt32(patch.sections.colorStartOffset + delta + index * 4, (config?.colorId ?? patch.modules[index].colorId), true));
  view.setInt32(0, newEnd / 4, true);
  return output;
}

export function insertModule(buffer, patch, { typeId, definition, page, position, colorId = 1, optionIndices = [], blocks, parameters }) {
  if (!Number.isInteger(typeId) || typeId < 0) throw new Error("Choose a valid module type.");
  if (!definition || typeof definition !== "object") throw new Error("That module definition is unavailable.");
  if (!Number.isInteger(page) || page < 0 || page > 63 || !Number.isInteger(position) || position < 0 || position > 39) throw new Error("The new module needs a valid grid position.");
  if (!Number.isInteger(colorId) || colorId < 1 || colorId > 15) throw new Error("Choose a valid ZOIA module color.");
  const activeBlocks = blocks || (definition.blocks || []).filter((block) => block.isDefault);
  const parameterValues = parameters || activeBlocks.filter((block) => block.isParam).map(() => 0);
  const sizeWords = 14 + parameterValues.length;
  const record = new ArrayBuffer(sizeWords * 4); const view = new DataView(record);
  view.setInt32(0, sizeWords, true); view.setInt32(4, typeId, true); view.setInt32(8, 1, true);
  view.setInt32(12, page, true); view.setInt32(16, colorId, true); view.setInt32(20, position, true);
  view.setInt32(24, parameterValues.length, true); view.setInt32(28, 0, true);
  const recordBytes = new Uint8Array(record);
  optionIndices.slice(0, 8).forEach((value, index) => { recordBytes[32 + index] = Number(value) || 0; });
  parameterValues.forEach((value, index) => view.setInt32((10 + index) * 4, value, true));
  return appendModuleRecord(buffer, patch, record, colorId);
}

function appendModuleRecord(buffer, patch, record, colorId) {
  if (patch.modules.length >= 512) throw new Error("A patch can hold up to 512 modules.");
  const extraColorBytes = patch.sections.hasTrailingColors ? 4 : 0;
  const addedBytes = record.byteLength + extraColorBytes;
  const oldEnd = patch.sections.dataEndOffset; const newEnd = oldEnd + addedBytes;
  if (newEnd > buffer.byteLength) throw new Error("This patch has no remaining binary space for that module.");
  const output = new ArrayBuffer(buffer.byteLength); const bytes = new Uint8Array(output); const outputView = new DataView(output);
  bytes.set(new Uint8Array(buffer, 0, patch.sections.connectionCountOffset), 0);
  bytes.set(new Uint8Array(record), patch.sections.connectionCountOffset);
  bytes.set(new Uint8Array(buffer, patch.sections.connectionCountOffset, oldEnd - patch.sections.connectionCountOffset), patch.sections.connectionCountOffset + record.byteLength);
  if (patch.sections.hasTrailingColors) {
    const colorEnd = patch.sections.colorStartOffset + patch.modules.length * 4;
    const at = colorEnd + record.byteLength;
    bytes.copyWithin(at + 4, at, oldEnd + record.byteLength);
    outputView.setInt32(at, colorId, true);
  }
  outputView.setInt32(20, patch.modules.length + 1, true);
  outputView.setInt32(0, newEnd / 4, true);
  return output;
}

export function nextFreeCc(starred) {
  const used = new Set(starred.map(({ midiCc }) => midiCc));
  for (let cc = 0; cc < 128; cc += 1) {
    if (!used.has(cc)) return cc;
  }
  return null;
}

export function duplicateModule(buffer, patch, index, placement, parse) {
  const source = patch.modules[index];
  if (!source || source.panel) throw new Error("Choose a module on an editable page.");
  if (source.nameOffset === null || source.ambiguousCustomLayout || (source.typeId === 250 && !source.customLayout)) {
    throw new Error("This module needs a known layout before it can be duplicated.");
  }
  const record = buffer.slice(source.recordOffset, source.recordOffset + source.recordLength);
  const view = new DataView(record);
  view.setInt32(12, placement.page, true);
  view.setInt32(20, placement.position, true);
  const extended = appendModuleRecord(buffer, patch, record, source.colorId);
  const parsed = parse(extended);
  const last = parsed.modules.length - 1;
  const order = parsed.modules.slice(0, last).map(({ number }) => number);
  order.splice(index + 1, 0, last);

  const stars = [...parsed.starred];
  for (const star of parsed.starred.filter(({ module }) => module === index)) {
    const named = source.blocks.some((block) => block.isParam && [block.position].flat().includes(star.block));
    stars.push({ ...star, module: last, midiCc: named ? nextFreeCc(stars) : null });
  }
  return editLayoutAndRoutes(extended, parsed, {
    modules: parsed.modules, connections: parsed.connections, starred: stars, order
  });
}

export function editLayoutAndRoutes(buffer, patch, {
  modules, connections, pages, pageNameCount = patch.sections.storedPageCount, starred, order
}) {
  if (!Array.isArray(modules) || modules.length !== patch.modules.length) throw new Error("The module layout is incomplete.");
  if (!Array.isArray(connections) || connections.length > 4096) throw new Error("The routing list is invalid.");
  const occupied = new Set();
  modules.forEach(({ page, position }, index) => {
    if (patch.modules[index].panel) return;
    if (!Number.isInteger(page) || page < 0 || page > 63) throw new Error(`Module ${index + 1} must use a page from 1 to 64.`);
    if (!Number.isInteger(position) || position < 0 || position > 39) throw new Error(`Module ${index + 1} must use a grid position from 1 to 40.`);
    const key = `${page}:${position}`;
    if (occupied.has(key)) throw new Error(`Two modules cannot start at page ${page + 1}, position ${position + 1}.`);
    occupied.add(key);
  });
  connections.forEach((connection, index) => {
    for (const key of ["sourceModule", "sourceBlock", "destinationModule", "destinationBlock", "strengthRaw"]) if (!Number.isInteger(connection[key])) throw new Error(`Route ${index + 1} is incomplete.`);
    if (!patch.modules[connection.sourceModule] || !patch.modules[connection.destinationModule]) throw new Error(`Route ${index + 1} references a missing module.`);
    if (connection.sourceBlock < 0 || connection.sourceBlock > 255 || connection.destinationBlock < 0 || connection.destinationBlock > 255) throw new Error(`Route ${index + 1} has an invalid block.`);
    if (connection.strengthRaw < -20000 || connection.strengthRaw > 20000) throw new Error(`Route ${index + 1} must be between -200% and 200%.`);
  });
  const placed = buffer.slice(0);
  const placedView = new DataView(placed);
  modules.forEach(({ page, position }, index) => {
    if (patch.modules[index].panel) return;
    placedView.setInt32(patch.modules[index].pageOffset, page, true);
    placedView.setInt32(patch.modules[index].positionOffset, position, true);
  });

  const { connectionCountOffset, connectionsEndOffset, starredCountOffset, colorStartOffset, dataEndOffset, hasTrailingColors } = patch.sections;
  const chosen = order || patch.modules.map((module) => module.number);
  if (new Set(chosen).size !== chosen.length || chosen.some((number) => !patch.modules[number])) throw new Error("Invalid module order.");
  const indices = new Map(chosen.map((number, index) => [number, index]));
  const routes = connections.filter((route) => indices.has(route.sourceModule) && indices.has(route.destinationModule));
  const stars = (starred ?? patch.starred).filter((star) => indices.has(star.module));
  if (stars.length >= 1024) throw new Error("A patch can hold up to 1023 starred parameter records.");
  const colorEnd = hasTrailingColors ? colorStartOffset + patch.modules.length * 4 : colorStartOffset;
  const tail = new Uint8Array(placed, colorEnd, Math.max(0, dataEndOffset - colorEnd));
  const output = new ArrayBuffer(placed.byteLength);
  const bytes = new Uint8Array(output);
  const view = new DataView(output);
  let cursor = 0;
  function append(data) {
    if (cursor + data.length > output.byteLength) throw new Error("The patch has no remaining binary space.");
    bytes.set(data, cursor);
    cursor += data.length;
  }
  function word(value) {
    if (cursor + 4 > output.byteLength) throw new Error("The patch has no remaining binary space.");
    view.setInt32(cursor, value, true);
    cursor += 4;
  }
  append(new Uint8Array(placed, 0, 24));
  view.setInt32(20, chosen.length, true);
  if (!order) append(new Uint8Array(placed, 24, connectionCountOffset - 24));
  else for (const number of chosen) {
    const module = patch.modules[number];
    append(new Uint8Array(placed, module.recordOffset, module.recordLength));
  }
  word(routes.length);
  for (const route of routes) {
    for (const value of [indices.get(route.sourceModule), route.sourceBlock, indices.get(route.destinationModule), route.destinationBlock, route.strengthRaw]) word(value);
  }
  if (!pages) append(new Uint8Array(placed, connectionsEndOffset, starredCountOffset - connectionsEndOffset));
  else {
    if (pages.length < 1 || pages.length > 64 || chosen.some((number) => !patch.modules[number].panel && modules[number].page >= pages.length)) {
      throw new Error("The page list must cover all module placements.");
    }
    // Modules can occupy pages beyond the stored name table. Keep explicit
    // blank records and extend the table only for names or newly added pages.
    let storedCount = pages.length;
    while (storedCount > pageNameCount && !pages[storedCount - 1]) storedCount -= 1;
    word(storedCount);
    pages.slice(0, storedCount).forEach((name, index) => {
      const previous = patch.pages[index];
      if (previous?.customName === name && Number.isInteger(previous.nameOffset)) append(new Uint8Array(placed, previous.nameOffset, 16));
      else {
        const field = new Uint8Array(16);
        writeFixedText(field, 0, name);
        append(field);
      }
    });
  }
  if (!starred && !order) append(new Uint8Array(placed, starredCountOffset, colorStartOffset - starredCountOffset));
  else {
    word(stars.length);
    for (const star of stars) {
      const cc = star.midiCc;
      if (!Number.isInteger(star.block) || star.block < 0 || star.block >= 128 ||
          (cc !== null && (!Number.isInteger(cc) || cc < 0 || cc > 127))) throw new Error("Invalid starred parameter.");
      const encoded = star.block + (cc === null ? 0 : (cc + 1) * 128);
      word(indices.get(star.module) + encoded * 65536);
    }
  }
  if (hasTrailingColors) for (const number of chosen) word(patch.modules[number].colorId);
  append(tail);
  view.setInt32(0, cursor / 4, true);
  return output;
}

export function createEmptyPatch() {
  const buffer = new ArrayBuffer(32768);
  const view = new DataView(buffer);
  view.setInt32(0, 13, true);
  view.setInt32(28, 1, true);
  writeFixedText(new Uint8Array(buffer), 4, "Untitled patch");
  return buffer;
}
