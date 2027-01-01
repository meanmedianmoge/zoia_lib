import { blockHasPosition, configuredBlocks, customBlocks, optionValues } from "./moduleconfig.js?v=0.19.7";

const LEGACY_FUNCTION_IDS = {
  15: [192], // Old Slope Filter, now I/Q.
  16: [193], // Old experimental Poly Pitch, now Sync Gate.
  17: [192, 15] // Slope Filter and I/Q used this ID before Buffer.
};

export const COLORS = {
  1: ["Blue", "#4f6dff"], 2: ["Green", "#56a55d"], 3: ["Red", "#ef4c4c"],
  4: ["Yellow", "#e2c72d"], 5: ["Aqua", "#35bfc1"], 6: ["Magenta", "#d04aa2"],
  7: ["White", "#d8d7cf"], 8: ["Orange", "#f07a35"], 9: ["Lima", "#b6dc42"],
  10: ["Surf", "#34a487"], 11: ["Sky", "#56a5e8"], 12: ["Purple", "#7856bb"],
  13: ["Pink", "#ec78a4"], 14: ["Peach", "#f3a477"], 15: ["Mango", "#f2a91c"]
};

function cleanText(bytes) {
  const end = bytes.indexOf(0);
  const slice = end === -1 ? bytes : bytes.slice(0, end);
  let text;
  try { text = new TextDecoder("utf-8", { fatal: true }).decode(slice); }
  catch { text = new TextDecoder("latin1").decode(slice); }
  return text.replace(/[\x00-\x1f]/g, "").trim();
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

export function parsePatch(buffer, moduleIndex, customLayouts = {}) {
  assert(buffer.byteLength >= 32 && buffer.byteLength % 4 === 0, "This does not look like a complete ZOIA patch file.");
  const bytes = new Uint8Array(buffer);
  const view = new DataView(buffer);
  const wordCount = buffer.byteLength / 4;
  const word = (index) => {
    assert(Number.isInteger(index) && index >= 0 && index < wordCount, "The patch ended unexpectedly while it was being decoded.");
    return view.getInt32(index * 4, true);
  };

  const patchName = cleanText(bytes.slice(4, 20)) || "Untitled patch";
  const patchSize = word(0);
  const moduleCount = word(5);
  assert(moduleCount >= 0 && moduleCount <= 512, "The module count is outside the supported range.");

  let cursor = 6;
  const modules = [];
  for (let number = 0; number < moduleCount; number += 1) {
    const size = word(cursor);
    const typeId = word(cursor + 1);
    const version = word(cursor + 2);
    const pageRaw = word(cursor + 3);
    const headerColorId = word(cursor + 4);
    const position = word(cursor + 5);
    const parameterCount = word(cursor + 6);
    // Some valid legacy patches report a compact module size even though their
    // fixed header continues into the following words, matching the desktop parser.
    assert(size >= 1 && cursor + size <= wordCount, `Module ${number + 1} has an invalid size.`);
    assert(parameterCount >= 0 && parameterCount <= 512 && cursor + 10 + parameterCount <= wordCount, `Module ${number + 1} has invalid parameter data.`);

    const definition = moduleIndex[String(typeId)] || {};
    const optionIndices = Array.from(bytes.slice((cursor + 8) * 4, (cursor + 10) * 4));
    let activeBlocks;
    try { activeBlocks = configuredBlocks(typeId, definition, optionIndices); } catch { activeBlocks = definition.blocks || []; }
    const activeParameterNames = activeBlocks.filter((block) => block.isParam).map((block) => block.name);
    const nameStart = (cursor + size - 4) * 4;
    const customName = cleanText(bytes.slice(nameStart, nameStart + 16));
    const rawParameters = Array.from({ length: parameterCount }, (_, i) => word(cursor + 10 + i));
    modules.push({
      number,
      typeId,
      type: definition.name || (typeId === 250 ? `ZoiB Custom #${optionIndices[7]}` : `Unknown module ${typeId}`),
      category: definition.category || (typeId === 250 ? "Custom" : "Unknown"),
      customName,
      displayName: customName || definition.name || `Unknown module ${typeId}`,
      description: definition.description || "No description is available for this module type.",
      footprint: Math.max(1, activeBlocks.length || Number(definition.defaultBlocks) || 1),
      blocks: activeBlocks.map((block) => ({
        ...block,
        label: block.name.replaceAll("_", " ")
      })),
      version,
      panel: pageRaw === 127,
      savedDataSize: word(cursor + 7),
      recordOffset: cursor * 4,
      recordLength: size * 4,
      page: Math.max(0, Math.min(63, pageRaw)),
      pageOffset: (cursor + 3) * 4,
      position,
      positionOffset: (cursor + 5) * 4,
      size,
      parameterCount,
      optionIndices,
      optionValues: optionValues(definition, optionIndices),
      parameters: rawParameters.map((raw, index) => ({
        name: activeParameterNames[index] || definition.parameters?.[index] || `Parameter ${index + 1}`,
        raw,
        normalized: Math.round((raw / 65535) * 1000) / 1000,
        offset: (cursor + 10 + index) * 4
      })),
      cpu: Number(definition.cpu) || 0,
      headerColorId,
      colorId: headerColorId,
      color: COLORS[headerColorId]?.[0] || "Unknown",
      colorHex: COLORS[headerColorId]?.[1] || "#8b887d",
      headerColorOffset: (cursor + 4) * 4,
      colorOffset: null,
      nameOffset: size >= 14 && nameStart >= (cursor + 10 + parameterCount) * 4 ? nameStart : null,
      savedDataOffset: (cursor + 10 + parameterCount) * 4,
      savedDataLength: Math.max(0, nameStart - (cursor + 10 + parameterCount) * 4)
    });
    cursor += size;
  }

  const connectionCountOffset = cursor * 4;
  const connectionCount = word(cursor);
  assert(connectionCount >= 0 && connectionCount <= 4096, "The connection count is outside the supported range.");
  const connections = [];
  for (let i = 0; i < connectionCount; i += 1) {
    const offset = cursor + 1 + i * 5;
    connections.push({
      sourceModule: word(offset), sourceBlock: word(offset + 1),
      destinationModule: word(offset + 2), destinationBlock: word(offset + 3),
      strengthRaw: word(offset + 4), strength: Math.round(word(offset + 4) / 100),
      strengthOffset: (offset + 4) * 4
    });
  }
  cursor += 1 + connectionCount * 5;
  const connectionsEndOffset = cursor * 4;

  const storedPageCount = word(cursor);
  assert(storedPageCount >= 0 && storedPageCount <= 256, "The page count is outside the supported range.");
  const pageNames = [];
  for (let i = 0; i < storedPageCount; i += 1) {
    const start = (cursor + 1 + i * 4) * 4;
    if (i < 64) pageNames.push(cleanText(bytes.slice(start, start + 16)));
  }
  cursor += 1 + storedPageCount * 4;

  const usedPageCount = Math.min(64, Math.max(1, storedPageCount, ...modules.filter((module) => !module.panel).map((module) => module.page + 1)));
  const pages = Array.from({ length: usedPageCount }, (_, index) => ({
    number: index,
    name: pageNames[index] || `Page ${index + 1}`,
    customName: pageNames[index] || "",
    moduleCount: modules.filter((module) => !module.panel && module.page === index).length,
    nameOffset: index < storedPageCount ? (cursor - storedPageCount * 4 + index * 4) * 4 : null
  }));

  const starredCount = cursor < wordCount ? word(cursor) : 0;
  const safeStarredCount = starredCount >= 0 && starredCount < 1024 && cursor + starredCount < wordCount ? starredCount : 0;
  const starred = Array.from({ length: safeStarredCount }, (_, index) => {
    const byteOffset = (cursor + 1 + index) * 4;
    const moduleNumber = view.getInt16(byteOffset, true);
    const encodedBlock = view.getInt16(byteOffset + 2, true);
    const blockNumber = encodedBlock % 128;
    const module = modules[moduleNumber];
    const block = module?.blocks.find((candidate) => candidate.position === blockNumber);
    return {
      module: moduleNumber,
      moduleName: module?.displayName || `Module ${moduleNumber + 1}`,
      block: blockNumber,
      blockName: block?.label || `Block ${blockNumber + 1}`,
      midiCc: encodedBlock >= 128 ? Math.floor(encodedBlock / 128) - 1 : null
    };
  });

  const colorStart = cursor + 1 + safeStarredCount;
  const trailingColors = colorStart + moduleCount <= Math.min(wordCount, patchSize)
    ? modules.map((_, index) => word(colorStart + index)) : [];
  const hasTrailingColors = trailingColors.length === moduleCount && trailingColors.every((colorId) => COLORS[colorId]);
  if (hasTrailingColors) {
    modules.forEach((module, index) => {
      module.colorId = trailingColors[index];
      module.color = COLORS[module.colorId][0];
      module.colorHex = COLORS[module.colorId][1];
      module.colorOffset = (colorStart + index) * 4;
    });
  }

  for (const module of modules) {
    if (module.typeId !== 250 || module.version !== 0 || module.savedDataSize || module.savedDataLength) continue;
    const functionId = module.optionIndices[7];
    // Match options, knob counts and wiring before interpreting a reused ID.
    const layouts = [];
    for (const candidate of [functionId, ...(LEGACY_FUNCTION_IDS[functionId] || [])]) {
      let layout = customLayouts[candidate];
      if (functionId === 16 && candidate === 193 && layout?.options[5]?.[1][3] === "Auto") {
        // The older Poly Pitch at ID 16 used detection values 0–2.
        layout = {
          ...layout,
          defaults: [...layout.defaults.slice(0, 5), 0],
          options: [...layout.options.slice(0, 5), ["detection", layout.options[5][1].slice(0, 3)]]
        };
      }
      if (!layout || module.optionIndices.slice(layout.options.length, 7).some(Boolean) ||
          layout.options.some(([, values], index) => module.optionIndices[index] >= values.length)) continue;
      const blocks = customBlocks(layout, module.optionIndices);
      const has = (position, type) => blocks.some((block) => block.position === position && block.type.endsWith(type));
      if (blocks.filter((block) => block.isParam).length !== module.parameterCount ||
          connections.some((route) => (route.sourceModule === module.number && !has(route.sourceBlock, "_out")) ||
            (route.destinationModule === module.number && !has(route.destinationBlock, "_in"))) ||
          starred.some((star) => star.module === module.number && !has(star.block, "cv_in"))) continue;
      layouts.push({ candidate, layout, blocks });
    }
    if (functionId === 17 && !module.panel && module.recordLength === 56 &&
        layouts.some(({ candidate, layout }) => candidate === 15 && layout.name === "I/Q")) {
      module.legacyIqIdOffset = module.recordOffset + 39;
    }
    // Buffer A at 100 ms and older I/Q can have identical option bytes and
    // knob counts. A cable from I/Q disambiguates them. Otherwise keep the
    // raw module editable without guessing a layout.
    if (layouts.length > 1) {
      module.ambiguousCustomLayout = true;
      module.footprint = Math.max(...layouts.map(({ blocks }) => blocks.length));
    }
    if (layouts.length !== 1) continue;
    const [{ candidate, layout, blocks }] = layouts;
    module.type = layout.name;
    module.displayName = module.customName || layout.name;
    module.blocks = blocks;
    module.customLayout = layout;
    module.legacyFunctionId = candidate !== functionId;
    module.footprint = Math.max(1, blocks.length);
    blocks.filter((block) => block.isParam).forEach((block, index) => { module.parameters[index].name = block.name; });
  }
  for (const star of starred) {
    const module = modules[star.module];
    star.moduleName = module?.displayName || star.moduleName;
    star.blockName = module?.blocks.find((block) => block.position === star.block)?.label || star.blockName;
  }

  connections.forEach((connection) => {
    const source = modules[connection.sourceModule];
    const destination = modules[connection.destinationModule];
    connection.sourceName = source?.displayName || `Module ${connection.sourceModule + 1}`;
    connection.destinationName = destination?.displayName || `Module ${connection.destinationModule + 1}`;
    connection.sourceBlockName = source?.blocks.find((block) => blockHasPosition(block, connection.sourceBlock))?.label || `Block ${connection.sourceBlock + 1}`;
    connection.destinationBlockName = destination?.blocks.find((block) => blockHasPosition(block, connection.destinationBlock))?.label || `Block ${connection.destinationBlock + 1}`;
  });
  const totalCpu = modules.reduce((sum, module) => sum + module.cpu, 0);
  const typeNames = modules.map((module) => module.type.toLowerCase());

  return {
    name: patchName,
    nameOffset: 4,
    size: patchSize,
    byteLength: buffer.byteLength,
    modules,
    connections,
    pages,
    starred,
    sections: { connectionCountOffset, connectionsEndOffset, storedPageCount, starredCountOffset: cursor * 4, starredCount: safeStarredCount, colorStartOffset: colorStart * 4, hasTrailingColors, dataEndOffset: Math.min(buffer.byteLength, patchSize * 4) },
    meta: {
      moduleCount: modules.length,
      connectionCount: connections.length,
      pageCount: pages.length,
      starredCount: starred.length,
      estimatedCpu: Math.round(totalCpu * 100) / 100,
      audioInputs: typeNames.filter((name) => name === "audio input").length,
      audioOutputs: typeNames.filter((name) => name === "audio output").length,
      midiModules: typeNames.filter((name) => name.includes("midi")).length
    }
  };
}
