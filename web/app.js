import { COLORS, parsePatch as decodePatch } from "./parser.js?v=0.19.7";
import { createEmptyPatch, duplicateModule, nextFreeCc, editLayoutAndRoutes, editModuleConfigurations, editModuleSettings, editPatchNames, insertModule, migrateLegacyIq } from "./editor.js?v=0.19.7";
import { getPatch, getRevision, listBanks, listPatches, listRevisions, patchId, removeBank, removePatch, removeRevision, saveBank, savePatch, saveRevision } from "./library.js?v=0.19.7";
import { configuredBlocks, customBlocks, defaultParameterRaw } from "./moduleconfig.js?v=0.19.7";
import { browsePatches, downloadPatchFile, getPatchDetails } from "./patchstorage.js?v=0.19.7";
import { createZip, readZip } from "./zip.js?v=0.19.7";

import { patchPoints, renderEditorView, routeKey } from "./editorviews.js?v=0.19.7";

const ASSET_VERSION = "0.19.7";

const $ = (selector) => document.querySelector(selector);
const elements = {
  hero: $("#hero"), workspace: $("#workspace"), error: $("#error-card"), errorMessage: $("#error-message"),
  dropZone: $("#drop-zone"), input: $("#file-input"), choose: $("#choose-button"), demo: $("#demo-button"),
  reset: $("#new-file-button"), errorReset: $("#error-reset"), export: $("#export-button"), search: $("#module-search"),
  patchName: $("#patch-name"), fileName: $("#file-name"), modules: $("#module-list"), pages: $("#page-list"),
  chart: $("#strength-chart"), emptyFilter: $("#empty-filter"), graph: $("#graph-canvas"),
  graphModules: $("#graph-modules"), connectionLayer: $("#connection-layer"), pageFilters: $("#page-filters"),
  dialog: $("#module-dialog"), library: $("#library"), libraryList: $("#library-list"),
  libraryEmpty: $("#library-empty"), libraryInput: $("#library-file-input"), librarySearch: $("#library-search"),
  librarySort: $("#library-sort"), libraryStatus: $("#library-status"), browse: $("#browse"),
  patchGrid: $("#patch-grid"), browseMessage: $("#browse-message"), patchDialog: $("#patch-dialog"),
  banks: $("#banks"), bankList: $("#bank-list"), bankSlots: $("#bank-slots"), bankPatchList: $("#bank-patch-list"),
  metadataDialog: $("#metadata-dialog"), versionsDialog: $("#versions-dialog"), patchEditor: $("#patch-editor-page")
};

let moduleIndex;
let customLayouts;
let currentPatch;
let currentFileName = "patch.bin";
let currentBuffer;
let libraryRecords = [];
let browsePage = 1;
let browseTotalPages = 1;
let browseQuery = "";
let selectedCommunityPatch;
let bankRecords = [];
let activeBank;
let selectedBankPatchId;
let bankNameTimer;
let currentLibraryRecordId;
let metadataRecord;
let metadataRating = 0;
let versionPatchRecord;
let revisionRecords = [];
let selectedRevisionIds = new Set();
let editorModule;
let fullEditorDraft;
let fullEditorSelected = 0;
let fullEditorOriginal;
let pendingModuleInsert;
let editorView;
let editorUndo = [];
let editorRedo = [];
let editorBaseline;
let editorNextModuleId;
let editorBusy = false;

function parsePatch(buffer, index) {
  return decodePatch(buffer, index, customLayouts);
}

async function getModuleIndex() {
  if (!moduleIndex) {
    const [response, layouts] = await Promise.all([
      fetch(`./data/modules.json?v=${ASSET_VERSION}`),
      fetch(`./data/zoib-layouts.json?v=${ASSET_VERSION}`)
    ]);
    if (!response.ok || !layouts.ok) throw new Error("The module catalog could not be loaded.");
    customLayouts = await layouts.json();
    moduleIndex = await response.json();
  }
  return moduleIndex;
}

async function inspectBuffer(buffer, fileName, { persist = false, lastModified = 0, recordId, displayTitle } = {}) {
  try {
    currentPatch = parsePatch(buffer, await getModuleIndex());
    currentFileName = fileName;
    currentBuffer = buffer;
    currentLibraryRecordId = recordId;
    render(currentPatch);
    if (displayTitle) elements.patchName.textContent = displayTitle;
    elements.hero.hidden = true;
    elements.library.hidden = true;
    elements.browse.hidden = true;
    elements.banks.hidden = true;
    elements.patchEditor.hidden = true;
    elements.error.hidden = true;
    elements.workspace.hidden = false;
    if (persist) {
      try {
        const record = makeLibraryRecord(currentPatch, buffer, fileName, lastModified);
        await savePatch(record);
        currentLibraryRecordId = record.id;
        await refreshLibrary();
      } catch (storageError) {
        console.warn("Patch opened, but could not be saved to the local library.", storageError);
      }
    }
    $("#edit-metadata-button").disabled = !currentLibraryRecordId;
    $("#versions-button").disabled = !currentLibraryRecordId;
    window.scrollTo({ top: 0, behavior: "smooth" });
  } catch (error) {
    elements.hero.hidden = true;
    elements.workspace.hidden = true;
    elements.error.hidden = false;
    elements.errorMessage.textContent = error instanceof Error ? error.message : "An unknown decoding error occurred.";
  }
}

async function inspectFile(file) {
  if (!file) return;
  const extension = file.name.toLowerCase().split(".").pop();
  if (!isAllowedPatchFile(file.name)) {
    elements.hero.hidden = true;
    elements.error.hidden = false;
    elements.errorMessage.textContent = "Please choose a ZOIA .bin patch or a .zip archive.";
    return;
  }
  if (extension === "zip") {
    try {
      const count = await importZipBuffer(await file.arrayBuffer(), { lastModified: file.lastModified });
      showLibrary();
      elements.libraryStatus.textContent = `Imported ${count} patch${count === 1 ? "" : "es"} from ${file.name}`;
    } catch (error) {
      elements.hero.hidden = true; elements.error.hidden = false; elements.errorMessage.textContent = error.message;
    }
    return;
  }
  await inspectBuffer(await file.arrayBuffer(), file.name, { persist: true, lastModified: file.lastModified });
}

function isAllowedPatchFile(fileName) {
  const lower = fileName.toLowerCase();
  return lower.endsWith(".bin") || lower.endsWith(".zip");
}

async function saveBinToLibrary(buffer, fileName, { lastModified = 0, metadata = {} } = {}) {
  const patch = parsePatch(buffer, await getModuleIndex());
  await savePatch(makeLibraryRecord(patch, buffer, fileName, lastModified, metadata));
  return patch;
}

async function importZipBuffer(buffer, { lastModified = 0, metadata = {}, refresh = true } = {}) {
  const entries = await readZip(buffer, { extensions: [".bin"] });
  let imported = 0;
  const failures = [];
  for (const entry of entries) {
    try {
      await saveBinToLibrary(entry.data.buffer, entry.name, { lastModified, metadata });
      imported += 1;
    } catch (error) {
      failures.push(`${entry.name}: ${error.message}`);
    }
  }
  if (!imported) throw new Error(`No valid ZOIA binaries were found in the ZIP. ${failures.join(" ")}`);
  if (refresh) await refreshLibrary();
  return imported;
}

function makeLibraryRecord(patch, buffer, fileName, lastModified = 0, metadata = {}) {
  const now = new Date().toISOString();
  const details = {
    title: metadata.title || patch.name,
    content: metadata.content || "",
    author: typeof metadata.author === "string" ? metadata.author : metadata.author?.name || "",
    revision: String(metadata.revision || "1"),
    rating: Number(metadata.rating) || 0,
    categories: (metadata.categories || []).map((item) => typeof item === "string" ? item : item.name).filter(Boolean),
    tags: (metadata.tags || []).map((item) => typeof item === "string" ? item : item.name).filter(Boolean),
    link: metadata.link || metadata.url || "",
    created_at: metadata.created_at || now,
    updated_at: metadata.updated_at || now,
    remote_id: metadata.id || null
  };
  return {
    id: patchId(fileName, buffer.byteLength, lastModified),
    fileName,
    title: details.title,
    addedAt: Date.now(),
    lastModified,
    byteLength: buffer.byteLength,
    buffer,
    summary: { ...patch.meta },
    metadata: details
  };
}

async function refreshLibrary() {
  try {
    libraryRecords = await listPatches();
    $("#library-count").textContent = String(libraryRecords.length);
    renderLibrary();
  } catch (error) {
    libraryRecords = [];
    elements.libraryStatus.textContent = "Storage unavailable";
    elements.libraryEmpty.querySelector("strong").textContent = "Browser storage is unavailable";
    elements.libraryEmpty.querySelector("p").textContent = "Your browser may be blocking IndexedDB in this context.";
    elements.libraryEmpty.hidden = false;
  }
}

function renderLibrary() {
  const query = elements.librarySearch.value.trim().toLowerCase();
  const sort = elements.librarySort.value;
  const records = libraryRecords.filter((record) => `${record.title} ${record.fileName}`.toLowerCase().includes(query));
  records.sort((a, b) => {
    if (sort === "title-asc") return a.title.localeCompare(b.title);
    if (sort === "modules-desc") return b.summary.moduleCount - a.summary.moduleCount;
    if (sort === "cpu-desc") return b.summary.estimatedCpu - a.summary.estimatedCpu;
    return b.addedAt - a.addedAt;
  });
  elements.libraryStatus.textContent = `${records.length} patch${records.length === 1 ? "" : "es"}`;
  elements.libraryEmpty.hidden = libraryRecords.length > 0;
  elements.libraryList.replaceChildren(...records.map((record) => {
    const row = document.createElement("article");
    row.className = "library-row";
    row.innerHTML = `
      <button class="library-title" type="button"><span class="library-patch-icon"><i></i><i></i><i></i><i></i></span><span><strong></strong><small></small></span></button>
      <span class="library-stat"></span><span class="library-stat"></span><span class="library-stat"></span><span class="library-date"></span>
      <span class="library-actions"><button type="button" data-action="edit" title="Edit patch details">✎</button><button type="button" data-action="export" title="Download original binary">↓</button><button type="button" data-action="remove" title="Remove from library">×</button></span>`;
    row.querySelector(".library-title strong").textContent = record.title;
    row.querySelector(".library-title small").textContent = record.fileName;
    const stats = row.querySelectorAll(".library-stat");
    stats[0].textContent = record.summary.moduleCount;
    stats[1].textContent = record.summary.pageCount;
    stats[2].textContent = `${record.summary.estimatedCpu}%`;
    row.querySelector(".library-date").textContent = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(record.addedAt);
    row.querySelector(".library-title").addEventListener("click", () => openLibraryPatch(record.id));
    row.querySelector('[data-action="edit"]').addEventListener("click", () => openMetadataEditor(record));
    row.querySelector('[data-action="export"]').addEventListener("click", () => downloadBinary(record));
    row.querySelector('[data-action="remove"]').addEventListener("click", () => deleteLibraryPatch(record));
    return row;
  }));
  if (libraryRecords.length && !records.length) {
    const noResults = document.createElement("p");
    noResults.className = "library-no-results";
    noResults.textContent = "No patches match that search.";
    elements.libraryList.append(noResults);
  }
}

async function openLibraryPatch(id) {
  const record = await getPatch(id);
  if (record) await inspectBuffer(record.buffer, record.fileName, { recordId: record.id, displayTitle: record.title });
}

function downloadBinary(record) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([record.buffer], { type: "application/octet-stream" }));
  link.download = record.fileName;
  link.click();
  URL.revokeObjectURL(link.href);
}

async function deleteLibraryPatch(record) {
  if (!window.confirm(`Remove “${record.title}” from this browser library? The original file on your device will not be affected.`)) return;
  const revisions = await listRevisions(record.id);
  await Promise.all(revisions.map((revision) => removeRevision(revision.id)));
  await removePatch(record.id);
  await refreshLibrary();
}

function metadataFor(record) {
  const now = new Date().toISOString();
  return record.metadata || {
    title: record.title, content: "", author: "", revision: "1", rating: 0,
    categories: [], tags: [], link: "", created_at: now, updated_at: now, remote_id: null
  };
}

function openMetadataEditor(record) {
  metadataRecord = record;
  const metadata = metadataFor(record);
  $("#metadata-binary-name").textContent = `Binary: ${record.fileName}`;
  $("#metadata-title").value = metadata.title || record.title;
  $("#metadata-author").value = typeof metadata.author === "string" ? metadata.author : metadata.author?.name || "";
  $("#metadata-revision").value = metadata.revision || "";
  $("#metadata-source").value = metadata.link || "";
  $("#metadata-categories").value = (metadata.categories || []).map((item) => typeof item === "string" ? item : item.name).join(", ");
  $("#metadata-tags").value = (metadata.tags || []).map((item) => typeof item === "string" ? item : item.name).join(", ");
  $("#metadata-notes").value = metadata.content || "";
  metadataRating = Math.max(0, Math.min(5, Number(metadata.rating) || 0));
  renderRating();
  $("#metadata-save-status").textContent = "Stored only in this browser";
  if (!elements.metadataDialog.open) elements.metadataDialog.showModal();
}

function renderRating() {
  $("#metadata-rating").replaceChildren(...Array.from({ length: 5 }, (_, index) => {
    const value = index + 1;
    const button = document.createElement("button");
    button.type = "button";
    button.className = value <= metadataRating ? "active" : "";
    button.textContent = "★";
    button.setAttribute("aria-label", `${value} star${value === 1 ? "" : "s"}`);
    button.addEventListener("click", () => { metadataRating = metadataRating === value ? 0 : value; renderRating(); });
    return button;
  }));
}

function splitMetadataList(value) {
  return [...new Set(value.split(",").map((item) => item.trim()).filter(Boolean))];
}

function collectMetadata() {
  const previous = metadataFor(metadataRecord);
  return {
    ...previous,
    title: $("#metadata-title").value.trim(),
    author: $("#metadata-author").value.trim(),
    revision: $("#metadata-revision").value.trim(),
    rating: metadataRating,
    link: $("#metadata-source").value.trim(),
    categories: splitMetadataList($("#metadata-categories").value),
    tags: splitMetadataList($("#metadata-tags").value),
    content: $("#metadata-notes").value,
    updated_at: new Date().toISOString()
  };
}

function sidecarJson(record, metadata = metadataFor(record)) {
  return {
    id: metadata.remote_id || 0,
    link: metadata.link || "",
    created_at: metadata.created_at,
    updated_at: metadata.updated_at,
    title: metadata.title,
    content: metadata.content,
    revision: metadata.revision,
    rating: metadata.rating,
    author: { name: metadata.author || "" },
    categories: metadata.categories.map((name) => ({ name })),
    tags: metadata.tags.map((name) => ({ name })),
    files: [{ id: 0, filesize: record.byteLength, filename: record.fileName }]
  };
}

function downloadJson(data, fileName) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  link.download = fileName;
  link.click(); URL.revokeObjectURL(link.href);
}

async function saveMetadata(event) {
  event.preventDefault();
  if (!metadataRecord) return;
  const metadata = collectMetadata();
  if (!metadata.title) return;
  metadataRecord = { ...metadataRecord, title: metadata.title, metadata };
  await savePatch(metadataRecord);
  if (currentLibraryRecordId === metadataRecord.id) elements.patchName.textContent = metadata.title;
  $("#metadata-save-status").textContent = "Saved ✓";
  await refreshLibrary();
  setTimeout(() => elements.metadataDialog.close(), 350);
}

async function importMetadataFile(file) {
  if (!file || !metadataRecord) return;
  try {
    const data = JSON.parse(await file.text());
    if (!data || typeof data !== "object") throw new Error("Expected a JSON object.");
    const merged = { ...metadataFor(metadataRecord), ...data };
    merged.author = typeof data.author === "string" ? data.author : data.author?.name || "";
    merged.categories = (data.categories || []).map((item) => typeof item === "string" ? item : item.name).filter(Boolean);
    merged.tags = (data.tags || []).map((item) => typeof item === "string" ? item : item.name).filter(Boolean);
    merged.remote_id = data.remote_id || data.id || null;
    metadataRecord = { ...metadataRecord, metadata: merged };
    openMetadataEditor(metadataRecord);
    $("#metadata-save-status").textContent = "Imported—review and save";
  } catch (error) {
    $("#metadata-save-status").textContent = `Import failed: ${error.message}`;
  } finally {
    $("#metadata-import-input").value = "";
  }
}

async function bufferHash(buffer) {
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

function compactAnalysis(patch) {
  return {
    name: patch.name,
    meta: { ...patch.meta },
    pages: patch.pages.map((page) => ({ ...page })),
    modules: patch.modules.map((module) => ({
      number: module.number, typeId: module.typeId, displayName: module.displayName,
      type: module.type, page: module.page, position: module.position, version: module.version, colorId: module.colorId,
      parameters: module.parameters.map((parameter) => parameter.raw)
    })),
    connections: patch.connections.map((connection) => ({
      sourceModule: connection.sourceModule, sourceBlock: connection.sourceBlock,
      destinationModule: connection.destinationModule, destinationBlock: connection.destinationBlock,
      strengthRaw: connection.strengthRaw
    }))
  };
}

async function openVersionHistory(recordId = currentLibraryRecordId) {
  if (!recordId) return;
  versionPatchRecord = await getPatch(recordId);
  if (!versionPatchRecord) return;
  $("#versions-patch-name").textContent = `${versionPatchRecord.title} · ${versionPatchRecord.fileName}`;
  selectedRevisionIds = new Set();
  $("#comparison-results").hidden = true;
  $("#comparison-empty").hidden = false;
  await refreshRevisions();
  elements.versionsDialog.showModal();
}

async function refreshRevisions() {
  revisionRecords = (await listRevisions(versionPatchRecord.id)).sort((a, b) => b.createdAt - a.createdAt);
  $("#versions-count").textContent = `${revisionRecords.length} snapshot${revisionRecords.length === 1 ? "" : "s"}`;
  $("#compare-versions").disabled = selectedRevisionIds.size !== 2;
  const timeline = $("#revision-timeline");
  timeline.replaceChildren(...revisionRecords.map((revision) => {
    const item = document.createElement("article");
    item.className = `revision-item${selectedRevisionIds.has(revision.id) ? " selected" : ""}`;
    item.innerHTML = `
      <label class="revision-select"><input type="checkbox"><i></i></label>
      <div class="revision-copy"><strong></strong><time></time><p></p><div class="revision-metrics"></div></div>
      <div class="revision-actions"><button type="button" data-action="binary" title="Export binary">.bin</button><button type="button" data-action="json" title="Export metadata">.json</button><button type="button" data-action="restore">Restore</button><button type="button" data-action="delete" title="Delete snapshot">×</button></div>`;
    const checkbox = item.querySelector("input"); checkbox.checked = selectedRevisionIds.has(revision.id);
    item.querySelector("strong").textContent = revision.label;
    item.querySelector("time").textContent = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(revision.createdAt);
    item.querySelector("p").textContent = revision.note || "No snapshot note.";
    item.querySelector(".revision-metrics").textContent = `${revision.analysis.meta.moduleCount} modules · ${revision.analysis.meta.connectionCount} routes · ${revision.analysis.meta.estimatedCpu}% CPU`;
    checkbox.addEventListener("change", () => toggleRevisionSelection(revision.id, checkbox.checked));
    item.querySelector('[data-action="binary"]').addEventListener("click", () => downloadRevisionBinary(revision));
    item.querySelector('[data-action="json"]').addEventListener("click", () => downloadJson(sidecarJson(versionPatchRecord, revision.metadata), `${versionPatchRecord.fileName.replace(/\.bin$/i, "")}_${safeBankName(revision.label)}.json`));
    item.querySelector('[data-action="restore"]').addEventListener("click", () => restoreRevision(revision));
    item.querySelector('[data-action="delete"]').addEventListener("click", () => deleteRevision(revision));
    return item;
  }));
  if (!revisionRecords.length) {
    const empty = document.createElement("div"); empty.className = "revision-empty";
    empty.innerHTML = "<strong>No snapshots yet</strong><p>Save the current binary above to begin its history.</p>";
    timeline.append(empty);
  }
}

function toggleRevisionSelection(id, checked) {
  if (checked && selectedRevisionIds.size >= 2) return refreshRevisions();
  if (checked) selectedRevisionIds.add(id); else selectedRevisionIds.delete(id);
  refreshRevisions();
}

async function createSnapshot(event) {
  event.preventDefault();
  if (!versionPatchRecord) return;
  const hash = await bufferHash(versionPatchRecord.buffer);
  const revision = {
    id: `${versionPatchRecord.id}::${hash}`,
    patchId: versionPatchRecord.id,
    hash,
    label: $("#snapshot-label").value.trim(),
    note: $("#snapshot-note").value.trim(),
    createdAt: Date.now(),
    buffer: versionPatchRecord.buffer,
    metadata: structuredClone(metadataFor(versionPatchRecord)),
    analysis: compactAnalysis(parsePatch(versionPatchRecord.buffer, await getModuleIndex()))
  };
  if (revisionRecords.some((existing) => existing.hash === hash)) {
    $("#versions-status").textContent = "That binary is already in this patch’s history.";
    return;
  }
  try {
    await saveRevision(revision);
    $("#snapshot-form").reset();
    $("#versions-status").textContent = `Saved “${revision.label}” ✓`;
    await refreshRevisions();
  } catch (error) {
    $("#versions-status").textContent = error.name === "ConstraintError" ? "That binary is already in this patch’s history." : `Snapshot failed: ${error.message}`;
  }
}

function downloadRevisionBinary(revision) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([revision.buffer], { type: "application/octet-stream" }));
  link.download = versionPatchRecord.fileName.replace(/\.bin$/i, `_${safeBankName(revision.label)}.bin`);
  link.click(); URL.revokeObjectURL(link.href);
}

function openNameEditor() {
  if (!currentPatch || !currentBuffer) return;
  $("#editor-patch-name").value = currentPatch.name;
  $("#editor-page-count").textContent = `${currentPatch.pages.length} pages`;
  $("#editor-module-count").textContent = `${currentPatch.modules.length} modules`;
  $("#editor-pages").replaceChildren(...currentPatch.pages.map((page) => {
    const label = document.createElement("label"); label.className = "name-editor-item";
    label.innerHTML = `<span></span><input maxlength="16"><small></small>`;
    label.querySelector("span").textContent = `Page ${String(page.number + 1).padStart(2, "0")}`;
    label.querySelector("input").value = page.name;
    label.querySelector("input").dataset.index = String(page.number);
    label.querySelector("input").disabled = !Number.isInteger(page.nameOffset);
    label.querySelector("small").textContent = Number.isInteger(page.nameOffset) ? `${page.moduleCount} module${page.moduleCount === 1 ? "" : "s"}` : "Generated page · name field unavailable";
    return label;
  }));
  $("#editor-modules").replaceChildren(...currentPatch.modules.map((module) => {
    const label = document.createElement("label"); label.className = "name-editor-item";
    label.innerHTML = `<span></span><input maxlength="16"><small></small>`;
    label.querySelector("span").textContent = `Module ${String(module.number + 1).padStart(2, "0")}`;
    label.querySelector("input").value = module.customName;
    label.querySelector("input").placeholder = module.type;
    label.querySelector("input").dataset.index = String(module.number);
    label.querySelector("input").disabled = !Number.isInteger(module.nameOffset);
    label.querySelector("small").textContent = Number.isInteger(module.nameOffset) ? `${module.type} · Page ${module.page + 1}` : "Legacy module · name field unavailable";
    return label;
  }));
  $("#name-editor-status").textContent = currentLibraryRecordId
    ? "Applying an edit creates a snapshot of the original."
    : "Open files can be edited and exported; library files also receive a snapshot.";
  $("#name-editor-dialog").showModal();
}

function openEditorHub() {
  if (!currentPatch) return;
  $("#hub-module-select").replaceChildren(...currentPatch.modules.map((module) => {
    const option = document.createElement("option"); option.value = String(module.number); option.textContent = `${String(module.number + 1).padStart(2, "0")} · ${module.displayName}`; return option;
  }));
  $("#editor-hub-dialog").showModal();
}

async function snapshotBeforeEdit(record, label, note) {
  const hash = await bufferHash(record.buffer);
  if ((await listRevisions(record.id)).some((revision) => revision.hash === hash)) return;
  await saveRevision({
    id: `${record.id}::${hash}`, patchId: record.id, hash,
    label, note,
    createdAt: Date.now(), buffer: record.buffer,
    metadata: structuredClone(metadataFor(record)), analysis: compactAnalysis(parsePatch(record.buffer, await getModuleIndex()))
  });
}

async function applyNameEdits(event) {
  event.preventDefault();
  const pages = []; const modules = [];
  $("#editor-pages").querySelectorAll("input").forEach((input) => { pages[Number(input.dataset.index)] = input.value; });
  $("#editor-modules").querySelectorAll("input").forEach((input) => { modules[Number(input.dataset.index)] = input.value; });
  const status = $("#name-editor-status"); status.textContent = "Validating edits…";
  try {
    const editedBuffer = editPatchNames(currentBuffer, currentPatch, { patchName: $("#editor-patch-name").value, pages, modules });
    const editedPatch = parsePatch(editedBuffer, await getModuleIndex());
    let displayTitle;
    if (currentLibraryRecordId) {
      const record = await getPatch(currentLibraryRecordId);
      if (record) {
        await snapshotBeforeEdit(record, "Before name edit", "Automatic snapshot created by the safe name editor.");
        const followsInternalName = record.title === currentPatch.name;
        const metadata = structuredClone(metadataFor(record));
        if (metadata.title === currentPatch.name) metadata.title = editedPatch.name;
        const updated = { ...record, buffer: editedBuffer, byteLength: editedBuffer.byteLength, summary: { ...editedPatch.meta }, metadata };
        if (followsInternalName) updated.title = editedPatch.name;
        await savePatch(updated); displayTitle = updated.title;
      }
    }
    await inspectBuffer(editedBuffer, currentFileName, { recordId: currentLibraryRecordId, displayTitle });
    status.textContent = "Names applied and original snapshot saved ✓";
    $("#name-editor-dialog").close();
  } catch (error) {
    status.textContent = error.message;
  }
}

function exportCurrentPatch() {
  if (!currentBuffer) return;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([currentBuffer], { type: "application/octet-stream" }));
  link.download = currentFileName.replace(/\.bin$/i, "_edited.bin");
  link.click(); URL.revokeObjectURL(link.href);
}

const EDITOR_COLORS = Object.entries(COLORS).map(([id, [name]]) => [Number(id), name]);

function createFullEditorDraft(moduleIds = currentPatch.modules.map(({ number }) => number)) {
  return {
    patchName: currentPatch.name,
    moduleIds,
    pages: currentPatch.pages.map((page) => page.customName),
    pageNameCount: Math.min(64, currentPatch.sections.storedPageCount),
    starred: currentPatch.starred.map(({ module, block, midiCc }) => ({ module, block, midiCc })),
    names: currentPatch.modules.map((module) => module.customName),
    settings: currentPatch.modules.map((module) => ({ colorId: module.colorId, optionIndices: [...module.optionIndices], parameterValues: Object.fromEntries(module.parameters.map((parameter) => [parameter.name, parameter.raw])) })),
    layouts: currentPatch.modules.map((module) => ({ page: module.page, position: module.position })),
    connections: currentPatch.connections.map(({ sourceModule, sourceBlock, destinationModule, destinationBlock, strengthRaw }) => ({ sourceModule, sourceBlock, destinationModule, destinationBlock, strengthRaw }))
  };
}

async function showFullEditor() {
  if (!currentPatch) return;
  fullEditorOriginal = { patch: currentPatch, buffer: currentBuffer };
  fullEditorDraft = createFullEditorDraft();
  editorUndo = [];
  editorRedo = [];
  editorNextModuleId = currentPatch.modules.length;
  editorBaseline = editorModel();
  editorView = { view: "classic", routing: "Matrix", page: 0, padModule: null, blockSignal: "all",
    blockConnections: false, routeIndex: null, matrixSignal: "cv", matrixQuery: "", matrixRow: 0, matrixColumn: 0, source: "", target: "", strength: 100 };
  fullEditorSelected = Math.max(0, Math.min(fullEditorSelected, currentPatch.modules.length - 1));
  elements.workspace.hidden = true;
  elements.patchEditor.hidden = false;
  $("#patch-editor-title").textContent = currentFileName;
  renderFullCatalog();
  renderEditor();
  $("#full-editor-status").textContent = "Changes stay in a draft until you save.";
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function renderFullCatalog() {
  const query = $("#full-editor-catalog-search").value.trim().toLowerCase();
  const items = Object.entries(moduleIndex || {}).filter(([, module]) => `${module.name} ${module.category}`.toLowerCase().includes(query));
  const categories = new Map();
  for (const item of items) {
    const category = item[1].category;
    if (!categories.has(category)) categories.set(category, []);
    categories.get(category).push(item);
  }
  const rows = ([id, module]) => {
    const row = document.createElement("button"); row.type = "button"; row.className = "catalog-item";
    row.innerHTML = `<i></i><span><strong></strong><small></small></span><small></small>`;
    row.querySelector("strong").textContent = module.name; row.querySelector("span small").textContent = module.category;
    row.querySelector(":scope > small").textContent = "+ Add"; row.title = `Add ${module.name} to this patch`;
    row.addEventListener("click", () => openModuleInsert(Number(id), module));
    return row;
  };
  $("#full-editor-catalog").replaceChildren(...[...categories.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([category, modules]) => {
    const group = document.createElement("details");
    group.open = Boolean(query);
    const title = document.createElement("summary");
    title.textContent = category;
    group.append(title, ...modules.map(rows));
    return group;
  }));
}

function readInsertOptions() {
  return [...$("#insert-module-options").querySelectorAll("select")].map((select) => Number(select.value));
}

function refreshInsertSummary() {
  if (!pendingModuleInsert) return;
  try {
    const blocks = configuredBlocks(pendingModuleInsert.typeId, pendingModuleInsert.definition, readInsertOptions());
    $("#insert-block-count").textContent = blocks.length;
    $("#insert-parameter-count").textContent = blocks.filter((block) => block.isParam).length;
    $("#insert-module-status").textContent = "The module will use the next open grid position.";
  } catch (error) { $("#insert-module-status").textContent = error.message; }
}

function openModuleInsert(typeId, definition) {
  pendingModuleInsert = { typeId, definition };
  $("#insert-module-name").textContent = definition.name;
  $("#insert-module-description").textContent = definition.description || definition.category;
  $("#insert-cpu").textContent = `${definition.cpu}%`;
  const optionRows = Object.entries(definition.options || {}).map(([name, values], optionIndex) => {
    const label = document.createElement("label"); label.className = "insert-option-field";
    label.innerHTML = `<span></span><select></select>`; label.querySelector("span").textContent = name.replaceAll("_", " ");
    const select = label.querySelector("select"); select.dataset.optionIndex = optionIndex;
    select.replaceChildren(...values.map((value, index) => { const option = document.createElement("option"); option.value = index; option.textContent = String(value).replaceAll("_", " "); return option; }));
    select.addEventListener("change", refreshInsertSummary); return label;
  });
  if (!optionRows.length) { const empty = document.createElement("p"); empty.className = "insert-options-empty"; empty.textContent = "This module has no configurable creation options."; optionRows.push(empty); }
  $("#insert-module-options").replaceChildren(...optionRows); refreshInsertSummary(); $("#insert-module-dialog").showModal();
}

function editorDefinition(module) {
  return module.customLayout ? { options: Object.fromEntries(module.customLayout.options) } : moduleIndex[String(module.typeId)] || {};
}

function editorBlocks(module, options) {
  if (module.customLayout) return customBlocks(module.customLayout, options);
  return moduleIndex[String(module.typeId)] ? configuredBlocks(module.typeId, editorDefinition(module), options) : module.blocks;
}

function editorFootprint(module, blocks) {
  return Math.max(1, new Set(blocks.flatMap((block) => block.position)).size || module.footprint);
}

function materializeFullEditorDraft() {
  const renamed = editPatchNames(currentBuffer, currentPatch, { patchName: fullEditorDraft.patchName, pages: [], modules: [] });
  const configurations = currentPatch.modules.map((module, index) => {
    const setting = fullEditorDraft.settings[index];
    const layout = fullEditorDraft.layouts[index];
    const name = fullEditorDraft.names[index];
    const optionsChanged = setting.optionIndices.some((value, offset) => value !== module.optionIndices[offset]);
    const parametersChanged = module.parameters.some((parameter) => setting.parameterValues[parameter.name] !== parameter.raw);
    if (!optionsChanged && !parametersChanged && setting.colorId === module.colorId && name === module.customName &&
        layout.page === module.page && layout.position === module.position) return null;
    const blocks = editorBlocks(module, setting.optionIndices).filter((block) => block.isParam);
    const defaults = module.customLayout ? blocks.map((block) => block.default) : defaultParameterRaw(editorDefinition(module), blocks);
    const parameters = optionsChanged ? blocks.map((block, i) => setting.parameterValues[block.name] ?? defaults[i])
      : module.parameters.map((parameter) => setting.parameterValues[parameter.name] ?? parameter.raw);
    return { name, colorId: setting.colorId, optionIndices: setting.optionIndices, ...layout, parameters };
  });
  const configured = configurations.some(Boolean) ? editModuleConfigurations(renamed, currentPatch, configurations) : renamed;
  const patch = configured === renamed ? currentPatch : parsePatch(configured, moduleIndex);
  return editLayoutAndRoutes(configured, patch, { modules: fullEditorDraft.layouts, connections: fullEditorDraft.connections,
    pages: fullEditorDraft.pages, pageNameCount: fullEditorDraft.pageNameCount, starred: fullEditorDraft.starred });
}

function editorModel() {
  const modules = currentPatch.modules.map((module, index) => {
    const setting = fullEditorDraft.settings[index];
    const blocks = editorBlocks(module, setting.optionIndices);
    const defaults = module.customLayout ? blocks.filter((block) => block.isParam).map((block) => block.default)
      : defaultParameterRaw(editorDefinition(module), blocks);
    const parameters = { ...setting.parameterValues };
    blocks.filter((block) => block.isParam).forEach((block, i) => { parameters[block.name] ??= defaults[i]; });
    return { id: fullEditorDraft.moduleIds[index], functionId: module.typeId === 250 ? setting.optionIndices[7] : null, name: fullEditorDraft.names[index] || module.type, type: module.type, panel: module.panel, blocks, parameters,
      footprint: editorFootprint(module, blocks), ...fullEditorDraft.layouts[index], colorId: setting.colorId,
      configuration: setting.optionIndices };
  });
  const points = patchPoints(modules);
  const lookup = new Map(points.map((point) => [point.key, point]));
  const label = (index, block, point) => `${index + 1} · ${modules[index]?.name || "Missing module"} / ${point?.name || `Block ${block}`}`;
  const routes = fullEditorDraft.connections.map((route, index) => {
    const source = lookup.get(`${route.sourceModule}:${route.sourceBlock}:out`);
    const target = lookup.get(`${route.destinationModule}:${route.destinationBlock}:in`);
    return { ...route, index, sourceLabel: label(route.sourceModule, route.sourceBlock, source),
      targetLabel: label(route.destinationModule, route.destinationBlock, target),
      signal: source && source.signal === target?.signal ? source.signal : "unknown" };
  });
  return { modules, points, routes, pages: [...fullEditorDraft.pages], pageNameCount: fullEditorDraft.pageNameCount,
    starred: structuredClone(fullEditorDraft.starred), name: fullEditorDraft.patchName };
}

function editorSnapshot() {
  return { patch: currentPatch, buffer: currentBuffer, draft: structuredClone(fullEditorDraft), selected: fullEditorSelected };
}

function restoreEditor(snapshot) {
  currentPatch = snapshot.patch;
  currentBuffer = snapshot.buffer;
  fullEditorDraft = snapshot.draft;
  fullEditorSelected = snapshot.selected;
}

function editorChange(change, message, { onError, redraw = true } = {}) {
  const before = editorSnapshot();
  const status = $("#full-editor-status");
  try {
    change();
    if (currentBuffer !== before.buffer || JSON.stringify(fullEditorDraft) !== JSON.stringify(before.draft)) {
      editorUndo.push(before);
      editorRedo = [];
      status.textContent = message;
    }
  } catch (error) {
    restoreEditor(before);
    status.textContent = error.message;
    if (onError) onError.textContent = error.message;
  }
  if (redraw) renderEditor();
  else {
    $("#full-editor-patch-name").value = fullEditorDraft.patchName;
    updateEditorHistory();
  }
}

function updateEditorHistory() {
  $("#editor-undo").disabled = !editorUndo.length;
  $("#editor-redo").disabled = !editorRedo.length;
}

function shiftEditorHistory(from, to, message) {
  if (!from.length || editorBusy) return;
  const previous = editorSnapshot();
  to.push(previous);
  restoreEditor(from.pop());
  editorView.padModule = null;
  editorView.routeIndex = null;
  if (editorView.view !== "block" || previous.patch !== currentPatch) editorView.source = editorView.target = "";
  $("#full-editor-status").textContent = message;
  renderEditor();
}

function editorViewState(values, redraw = true) {
  Object.assign(editorView, values);
  if (redraw) renderEditor();
}

function focusEditorModule(index) {
  fullEditorSelected = index;
  editorViewState({ view: "classic" });
}

function renderEditor() {
  const model = editorModel();
  editorView.page = Math.min(editorView.page, model.pages.length - 1);
  editorView.matrixRow = Math.min(editorView.matrixRow, Math.max(0,
    Math.floor((model.points.filter((point) => point.direction === "out" && point.signal === editorView.matrixSignal).length - 1) / 16) * 16));
  editorView.matrixColumn = Math.min(editorView.matrixColumn, Math.max(0,
    Math.floor((model.points.filter((point) => point.direction === "in" && point.signal === editorView.matrixSignal &&
      `${point.module + 1} · ${model.modules[point.module].name} / ${point.name}`.toLowerCase().includes(editorView.matrixQuery.toLowerCase())).length - 1) / 8) * 8));
  $("#full-editor-patch-name").value = fullEditorDraft.patchName;
  $("#full-editor-module-count").textContent = `${model.modules.length} modules`;
  $("#editor-custom-notice").hidden = !currentPatch.modules.some((module) => module.typeId === 250);
  $("#editor-legacy-notice").hidden = !currentPatch.modules.some((module) => module.legacyFunctionId);
  $("#editor-ambiguous-notice").hidden = !currentPatch.modules.some((module) => module.ambiguousCustomLayout);
  document.querySelectorAll("[data-editor-view]").forEach((tab) => tab.setAttribute("aria-pressed", String(tab.dataset.editorView === editorView.view)));
  const classic = editorView.view === "classic";
  $("#editor-classic").hidden = !classic;
  $("#editor-alternate").hidden = classic;
  $("#editor-module-up").disabled = fullEditorSelected < 1;
  $("#editor-module-down").disabled = fullEditorSelected >= model.modules.length - 1;
  $("#editor-module-remove").disabled = !model.modules.length;
  $("#editor-module-duplicate").disabled = !canDuplicate(currentPatch.modules[fullEditorSelected]);
  if (classic) {
    renderFullModuleList();
    renderFullInspector();
  } else renderEditorView($("#editor-alternate"), model, editorView, editorActions);
  updateEditorHistory();
}

function positionIsFree(model, page, position, footprint, ignore = -1) {
  return Number.isInteger(page) && page >= 0 && page < 64 && Number.isInteger(position) && position >= 0 && position + footprint <= 40 &&
    model.modules.every((module, index) => index === ignore || module.panel || module.page !== page ||
      position >= module.position + module.footprint || position + footprint <= module.position);
}

function updateModulePlacement(index, page, position) {
  const model = editorModel();
  if (model.modules[index].panel) throw new Error("This Zebu module is fixed to its panel.");
  if (!positionIsFree(model, page, position, model.modules[index].footprint, index)) throw new Error("The module does not fit at that pad.");
  while (fullEditorDraft.pages.length <= page) fullEditorDraft.pages.push("");
  fullEditorDraft.layouts[index] = { page, position };
}

function nextModulePlacement(footprint, preferredPage = 0) {
  const model = editorModel();
  for (let offset = 0; offset < 64; offset += 1) {
    const page = (preferredPage + offset) % 64;
    for (let position = 0; position <= 40 - footprint; position += 1) {
      if (positionIsFree(model, page, position, footprint)) return { page, position };
    }
  }
  throw new Error("No open grid space remains for that module.");
}

function addCatalogModule(typeId, definition, optionIndices = []) {
  editorChange(() => {
    const blocks = configuredBlocks(typeId, definition, optionIndices);
    const footprint = Math.max(1, new Set(blocks.flatMap((block) => block.position)).size);
    const placement = nextModulePlacement(footprint);
    while (fullEditorDraft.pages.length <= placement.page) fullEditorDraft.pages.push("");
    const materialized = materializeFullEditorDraft();
    currentBuffer = insertModule(materialized, parsePatch(materialized, moduleIndex),
      { typeId, definition, optionIndices, blocks, parameters: defaultParameterRaw(definition, blocks), ...placement });
    currentPatch = parsePatch(currentBuffer, moduleIndex);
    fullEditorDraft = createFullEditorDraft([...fullEditorDraft.moduleIds, editorNextModuleId++]);
    fullEditorSelected = currentPatch.modules.length - 1;
    $("#insert-module-dialog").close();
  }, `${definition.name} added to the draft.`, { onError: $("#insert-module-status") });
}

function changeModuleOrder(remove, shift) {
  const index = fullEditorSelected;
  const order = currentPatch.modules.map((module) => module.number);
  if (!order.includes(index) || (!remove && !order.includes(index + shift))) return;
  editorChange(() => {
    order.splice(index, 1);
    if (!remove) order.splice(index + shift, 0, index);
    const materialized = materializeFullEditorDraft();
    const parsed = parsePatch(materialized, moduleIndex);
    currentBuffer = editLayoutAndRoutes(materialized, parsed, { modules: fullEditorDraft.layouts,
      connections: fullEditorDraft.connections, order });
    currentPatch = parsePatch(currentBuffer, moduleIndex);
    fullEditorDraft = createFullEditorDraft(order.map((row) => fullEditorDraft.moduleIds[row]));
    fullEditorSelected = Math.max(0, Math.min(order.length - 1, index + shift));
    editorView.padModule = null;
    editorView.source = editorView.target = "";
  }, remove ? "Module, its routes, and its starred parameters removed from the draft." : "Module order updated.");
}

function canDuplicate(module) {
  return module && !module.panel && Number.isInteger(module.nameOffset) && (module.typeId !== 250 || module.customLayout);
}

function duplicateEditorModule() {
  const index = fullEditorSelected;
  if (!canDuplicate(currentPatch.modules[index])) return;
  editorChange(() => {
    const module = editorModel().modules[index];
    const placement = nextModulePlacement(module.footprint, module.page);
    const materialized = materializeFullEditorDraft();
    const decode = (buffer) => parsePatch(buffer, moduleIndex);
    currentBuffer = duplicateModule(materialized, decode(materialized), index, placement, decode);
    currentPatch = decode(currentBuffer);
    const ids = [...fullEditorDraft.moduleIds];
    ids.splice(index + 1, 0, editorNextModuleId++);
    fullEditorDraft = createFullEditorDraft(ids);
    fullEditorSelected = index + 1;
    editorView.source = editorView.target = "";
    editorView.routeIndex = null;
  }, "Module duplicated.");
}

function connectEditorPoints(source, target, strength) {
  if (!source || !target || source.signal !== target.signal || source.direction !== "out" || target.direction !== "in") return;
  const route = { sourceModule: source.module, sourceBlock: source.position, destinationModule: target.module,
    destinationBlock: target.position, strengthRaw: Math.round(strength * 100) };
  editorChange(() => {
    if (fullEditorDraft.connections.some((item) => routeKey(item) === routeKey(route))) throw new Error("Those jacks are already connected.");
    if (!Number.isFinite(strength) || strength < -200 || strength > 200) throw new Error("Strength must be between -200% and 200%.");
    fullEditorDraft.connections.push(route);
  }, "Connection added.");
}

const editorActions = {
  set: editorViewState,
  focus: focusEditorModule,
  render: renderEditor,
  connect: connectEditorPoints,
  move: (index, page, position) => editorChange(() => {
    updateModulePlacement(index, page, position);
    editorView.padModule = null;
  }, "Module moved."),
  namePage: (page, name) => editorChange(() => {
    if (new TextEncoder().encode(name.trim()).length > 16) throw new Error("Page names can use up to 16 bytes.");
    fullEditorDraft.pages[page] = name.trim();
  }, "Page renamed."),
  addPage: () => editorChange(() => {
    fullEditorDraft.pages.push("");
    fullEditorDraft.pageNameCount = fullEditorDraft.pages.length;
    editorView.page = fullEditorDraft.pages.length - 1;
  }, "Page added."),
  removePage: () => editorChange(() => {
    fullEditorDraft.pages.pop();
    fullEditorDraft.pageNameCount = Math.min(fullEditorDraft.pageNameCount, fullEditorDraft.pages.length);
  }, "Empty page removed."),
  parameter: (index, name, value) => editorChange(() => {
    fullEditorDraft.settings[index].parameterValues[name] = value;
  }, "Base value updated.", { redraw: false }),
  removeRoute: (index) => editorChange(() => {
    fullEditorDraft.connections.splice(index, 1);
    editorView.routeIndex = null;
  }, "Connection removed."),
  strength: (index, value, options) => editorChange(() => {
    fullEditorDraft.connections[index].strengthRaw = Math.round(value * 100);
  }, "Connection strength updated.", options),
  jack: (point) => {
    const own = point.direction === "out" ? "source" : "target";
    const other = editorModel().points.find((candidate) => candidate.key === editorView[own === "source" ? "target" : "source"]);
    if (!other || other.signal !== point.signal) {
      editorViewState({ [own]: editorView[own] === point.key ? "" : point.key, [own === "source" ? "target" : "source"]: "" });
    } else editorViewState({ [own]: editorView[own] === point.key ? "" : point.key });
  }
};

function renderFullModuleList() {
  const query = $("#full-editor-module-search").value.trim().toLowerCase();
  $("#full-editor-modules").replaceChildren(...currentPatch.modules.map((module, index) => {
    const row = document.createElement("button"); row.type = "button"; row.className = `patch-module-item${index === fullEditorSelected ? " active" : ""}`;
    row.dataset.search = `${fullEditorDraft.names[index]} ${module.type} ${module.page + 1}`.toLowerCase(); row.hidden = !row.dataset.search.includes(query);
    row.innerHTML = `<i></i><span><strong></strong><small></small></span><small></small>`;
    row.querySelector("i").style.background = COLORS[fullEditorDraft.settings[index].colorId]?.[1] || "#7892ff";
    row.querySelector("strong").textContent = fullEditorDraft.names[index] || module.type;
    row.querySelector("span small").textContent = module.type; row.querySelector(":scope > small").textContent = `P${fullEditorDraft.layouts[index].page + 1}`;
    row.addEventListener("click", () => focusEditorModule(index));
    return row;
  }));
}

function setOptions(select, options, selected = select.value) {
  select.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
  if (options.some(([value]) => String(value) === String(selected))) select.value = selected;
}

function stageModuleOptions(index, updated, reset = false) {
  const module = currentPatch.modules[index];
  const settings = fullEditorDraft.settings[index];
  const previous = editorBlocks(module, settings.optionIndices);
  const blocks = editorBlocks(module, updated);
  const relevant = (items, position, direction) => items.find((block) =>
    [block.position].flat().includes(position) && block.type?.endsWith(direction));
  const migrate = (position, direction) => {
    const old = relevant(previous, position, direction);
    const at = relevant(blocks, position, direction);
    if ((at && old?.type === at.type && (old.name === at.name || (module.customLayout && old.label === at.label))) || (!old && !at)) return position;
    if (module.customLayout && old) {
      const matches = blocks.filter((block) => block.label === old.label && block.type === old.type);
      if (matches.length === 1 && previous.filter((block) => block.label === old.label && block.type === old.type).length === 1) return matches[0].position;
    }
    throw new Error(`Disconnect ${old?.label || old?.name || "the affected jack"} before changing this option.`);
  };
  for (const star of fullEditorDraft.starred.filter((item) => item.module === index)) {
    const was = relevant(previous, star.block, "_in");
    const now = relevant(blocks, star.block, "_in");
    if (was && (!now?.isParam || now.name !== was.name)) throw new Error(`Unstar ${was.label || was.name} before changing options.`);
  }
  const connections = fullEditorDraft.connections.map((route) => ({
    ...route,
    sourceBlock: route.sourceModule === index ? migrate(route.sourceBlock, "_out") : route.sourceBlock,
    destinationBlock: route.destinationModule === index ? migrate(route.destinationBlock, "_in") : route.destinationBlock
  }));
  const layout = fullEditorDraft.layouts[index];
  const footprint = editorFootprint(module, blocks);
  if (!module.panel && footprint > editorFootprint(module, previous) && !positionIsFree(editorModel(), layout.page, layout.position, footprint, index)) {
    throw new Error("Move this module to a larger free area before expanding its options.");
  }
  if (reset) {
    const knobs = blocks.filter((block) => block.isParam);
    const defaults = module.customLayout ? knobs.map((block) => block.default) : defaultParameterRaw(editorDefinition(module), knobs);
    knobs.forEach((block, i) => { settings.parameterValues[block.name] = defaults[i]; });
    settings.colorId = 1;
  }
  settings.optionIndices = updated;
  fullEditorDraft.connections = connections;
}

function resetEditorModule() {
  const index = fullEditorSelected;
  const module = currentPatch.modules[index];
  if (!module || !(module.customLayout || moduleIndex[String(module.typeId)])) return;
  const updated = [...fullEditorDraft.settings[index].optionIndices];
  const defaults = module.customLayout?.defaults || Object.keys(editorDefinition(module).options || {}).map(() => 0);
  updated.splice(0, defaults.length, ...defaults);
  editorChange(() => stageModuleOptions(index, updated, true), "Module defaults restored.");
}

function openIqMigration() {
  const module = currentPatch.modules[fullEditorSelected];
  if (!Number.isInteger(module?.legacyIqIdOffset)) return;
  const name = fullEditorDraft.names[fullEditorSelected] || module.type;
  $("#editor-iq-target").textContent = `Module ${fullEditorSelected + 1} · ${name}`;
  $("#editor-iq-dialog").showModal();
}

function applyIqMigration(event) {
  event.preventDefault();
  const index = fullEditorSelected;
  const dialog = $("#editor-iq-dialog");
  dialog.close();
  editorChange(() => {
    const buffer = materializeFullEditorDraft();
    const candidate = parsePatch(buffer, moduleIndex);
    const migrated = migrateLegacyIq(buffer, candidate, index);
    const patch = parsePatch(migrated, moduleIndex);
    if (patch.modules[index]?.type !== "I/Q" || patch.modules[index]?.optionIndices[7] !== 15) {
      throw new Error("The migrated module could not be verified as I/Q.");
    }
    currentBuffer = migrated;
    currentPatch = patch;
    fullEditorDraft = createFullEditorDraft(fullEditorDraft.moduleIds);
  }, "I/Q migrated to ID 15. Wiring preserved.");
}

function renderFullInspector() {
  const module = currentPatch.modules[fullEditorSelected];
  $("#full-editor-empty").hidden = Boolean(module);
  $("#full-editor-details").hidden = !module;
  $("#full-editor-module-title").textContent = module ? `${module.number + 1} · ${module.type}` : "Select a module";
  if (!module) return;

  $("#full-editor-iq").hidden = !Number.isInteger(module.legacyIqIdOffset);
  const setting = fullEditorDraft.settings[fullEditorSelected];
  const layout = fullEditorDraft.layouts[fullEditorSelected];
  const definition = editorDefinition(module);
  $("#full-editor-module-name").value = fullEditorDraft.names[fullEditorSelected];
  $("#full-editor-module-name").disabled = !Number.isInteger(module.nameOffset);
  const colors = EDITOR_COLORS.map(([id, name]) => [id, name]);
  if (!colors.some(([id]) => id === setting.colorId)) colors.unshift([setting.colorId, "Saved color"]);
  setOptions($("#full-editor-color"), colors, setting.colorId);
  $("#full-editor-page").value = layout.page + 1;
  $("#full-editor-position").value = layout.position + 1;
  $("#full-editor-page").disabled = $("#full-editor-position").disabled = module.panel;

  const optionRows = Object.entries(definition.options || {}).map(([name, values], offset) => {
    const label = document.createElement("label");
    label.className = "insert-option-field";
    const select = document.createElement("select");
    label.append(name.replaceAll("_", " "), select);
    const choices = values.map((value, index) => [index, String(value).replaceAll("_", " ")]);
    if (setting.optionIndices[offset] >= choices.length) choices.unshift([setting.optionIndices[offset], "Saved option"]);
    setOptions(select, choices, setting.optionIndices[offset]);
    select.addEventListener("change", () => editorChange(() => {
      const updated = [...setting.optionIndices];
      updated[offset] = Number(select.value);
      stageModuleOptions(fullEditorSelected, updated);
    }, "Module options updated."));
    return label;
  });
  $("#full-editor-options").replaceChildren(...optionRows);
  $("#full-editor-reset").disabled = !(module.customLayout || moduleIndex[String(module.typeId)]);
  $("#full-editor-option-count").textContent = optionRows.length ? `${optionRows.length} options` : "No options";
  const optionsChanged = setting.optionIndices.some((value, offset) => value !== module.optionIndices[offset]);
  const model = editorModel();
  const active = model.modules[fullEditorSelected];
  const parameterBlocks = active.blocks.filter((block) => block.isParam);
  const parameterNames = optionsChanged ? parameterBlocks.map((block) => block.name) : module.parameters.map((parameter) => parameter.name);
  const rows = parameterNames.map((name) => {
    const row = document.createElement("div");
    row.className = "module-parameter-control";
    row.innerHTML = '<span></span><input type="range" min="0" max="65535"><input type="number" min="0" max="65535" step="1"><output></output>';
    const label = parameterBlocks.find((block) => block.name === name)?.label || name.replaceAll("_", " ");
    row.querySelector("span").textContent = label;
    const [slider, raw] = row.querySelectorAll("input");
    const output = row.querySelector("output");
    const value = active.parameters[name];
    slider.setAttribute("aria-label", label);
    raw.setAttribute("aria-label", `${label} raw value`);
    const sync = (number) => {
      slider.value = raw.value = number;
      output.value = (number / 65535).toFixed(3);
    };
    sync(value);
    slider.addEventListener("input", () => sync(slider.value));
    slider.addEventListener("change", () => editorActions.parameter(fullEditorSelected, name, Number(slider.value)));
    raw.addEventListener("change", () => {
      if (raw.value === "" || !raw.validity.valid) { sync(fullEditorDraft.settings[fullEditorSelected].parameterValues[name]); return; }
      sync(raw.value);
      editorActions.parameter(fullEditorSelected, name, Number(raw.value));
    });
    const block = parameterBlocks.find((item) => item.name === name);
    const position = [block?.position].flat()[0];
    if (Number.isInteger(position) && position >= 0 && position < 128) {
      const moduleNumber = fullEditorSelected;
      const getStar = (star) => star.module === moduleNumber && star.block === position;
      const star = fullEditorDraft.starred.findLast(getStar);
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.textContent = star ? "★" : "☆";
      toggle.setAttribute("aria-label", `${star ? "Unstar" : "Star"} ${label}`);
      toggle.setAttribute("aria-pressed", String(Boolean(star)));
      toggle.addEventListener("click", () => editorChange(() => {
        if (star) fullEditorDraft.starred = fullEditorDraft.starred.filter((entry) => !getStar(entry));
        else {
          if (fullEditorDraft.starred.length >= 1023) throw new Error("A patch can hold up to 1023 starred parameter records.");
          fullEditorDraft.starred.push({ module: moduleNumber, block: position, midiCc: nextFreeCc(fullEditorDraft.starred) });
        }
      }, star ? "Parameter unstarred." : "Parameter starred."));
      row.append(toggle);
      if (star) {
        const cc = document.createElement("input");
        Object.assign(cc, { type: "number", min: 0, max: 127, step: 1, value: star.midiCc ?? "", placeholder: "CC" });
        cc.setAttribute("aria-label", `${label} MIDI CC`);
        cc.addEventListener("change", () => editorChange(() => {
          if (!cc.validity.valid) throw new Error("MIDI CC must be between 0 and 127.");
          const value = cc.value === "" ? null : Number(cc.value);
          if (value === star.midiCc) return;
          if (value !== null && fullEditorDraft.starred.some((other) => other !== star && other.midiCc === value)) throw new Error("That MIDI CC is already assigned.");
          star.midiCc = value;
        }, "MIDI CC assignment updated."));
        row.append(cc);
      }
    }
    return row;
  });
  $("#full-editor-parameters").replaceChildren(...rows);
  $("#full-editor-parameter-count").textContent = rows.length ? `${rows.length} values` : "No saved parameters";

  setOptions($("#full-route-other"), model.modules.map((item, index) => [index, `${index + 1} · ${item.name}`]));
  renderClassicRouteChoices(model);
  renderFullRoutes(model);
}

function classicRoutePoints(model) {
  const other = Number($("#full-route-other").value);
  const outward = $("#full-route-direction").value === "out";
  return [model.points.filter((point) => point.direction === "out" && point.module === (outward ? fullEditorSelected : other)),
    model.points.filter((point) => point.direction === "in" && point.module === (outward ? other : fullEditorSelected))];
}

function renderClassicRouteChoices(model = editorModel()) {
  const [sources, targets] = classicRoutePoints(model);
  const sourceSelect = $("#full-route-source-block");
  const targetSelect = $("#full-route-destination-block");
  setOptions(sourceSelect, sources.map((point) => [point.key, point.name]));
  const source = sources.find((point) => point.key === sourceSelect.value);
  setOptions(targetSelect, targets.filter((point) => point.signal === source?.signal).map((point) => [point.key, point.name]));
  $("#full-add-route").disabled = !source || !targetSelect.value;
}

function renderFullRoutes(model) {
  const relevant = model.routes.filter((route) => route.sourceModule === fullEditorSelected || route.destinationModule === fullEditorSelected);
  $("#full-editor-route-count").textContent = `${relevant.length} routes`;
  $("#full-editor-routes").replaceChildren(...relevant.map((route) => {
    const row = document.createElement("div");
    row.className = "full-route-row";
    row.innerHTML = '<span><strong></strong><small></small></span><input type="number" min="-200" max="200" step="0.01" aria-label="Connection strength"><button type="button" aria-label="Remove route">×</button>';
    row.querySelector("strong").textContent = `${route.sourceLabel} → ${route.targetLabel}`;
    row.querySelector("small").textContent = route.signal.toUpperCase();
    const strength = row.querySelector("input");
    strength.value = (route.strengthRaw / 100).toFixed(2);
    strength.addEventListener("change", () => {
      if (strength.value !== "" && strength.validity.valid) editorActions.strength(route.index, Number(strength.value));
      else strength.value = route.strengthRaw / 100;
    });
    row.querySelector("button").addEventListener("click", () => editorActions.removeRoute(route.index));
    return row;
  }));
}

function addFullEditorRoute() {
  const [sources, targets] = classicRoutePoints(editorModel());
  const strength = $("#full-route-strength");
  if (strength.value === "" || !strength.reportValidity()) return;
  connectEditorPoints(sources.find((point) => point.key === $("#full-route-source-block").value),
    targets.find((point) => point.key === $("#full-route-destination-block").value), Number(strength.value));
}

function reviewEditorChanges() {
  const before = editorBaseline;
  const after = editorModel();
  const messages = [];
  if (before.name !== after.name) messages.push(`Patch renamed from “${before.name}” to “${after.name}”.`);
  if (before.pageNameCount !== after.pageNameCount || JSON.stringify(before.pages) !== JSON.stringify(after.pages)) messages.push(`Page layout updated · ${after.pages.length} pages.`);
  if (JSON.stringify(before.modules) !== JSON.stringify(after.modules)) {
    messages.push(`Module list, placement, or settings updated · ${before.modules.length} → ${after.modules.length} modules.`);
  }
  const originalModules = new Map(before.modules.map((module) => [module.id, module]));
  for (const module of after.modules) {
    if (originalModules.get(module.id)?.functionId === 17 && module.functionId === 15 && module.type === "I/Q") {
      messages.push(`“${module.name}” migrated from function ID 17 to 15.`);
    }
  }
  const starRecords = ({ modules, starred }) => starred.map(({ module, block, midiCc }) => [modules[module]?.id, block, midiCc]);
  if (JSON.stringify(starRecords(before)) !== JSON.stringify(starRecords(after))) messages.push("Starred parameters or MIDI CC assignments updated.");
  const routeGains = ({ routes, modules }) => {
    const gains = new Map();
    for (const route of routes) {
      const key = routeKey({ ...route, sourceModule: modules[route.sourceModule]?.id,
        destinationModule: modules[route.destinationModule]?.id });
      if (!gains.has(key)) gains.set(key, []);
      gains.get(key).push(route.strengthRaw);
    }
    return gains;
  };
  const beforeRoutes = routeGains(before);
  const afterRoutes = routeGains(after);
  let added = 0;
  let removed = 0;
  let adjusted = 0;
  for (const key of new Set([...beforeRoutes.keys(), ...afterRoutes.keys()])) {
    const old = beforeRoutes.get(key) || [];
    const now = afterRoutes.get(key) || [];
    added += Math.max(0, now.length - old.length);
    removed += Math.max(0, old.length - now.length);
    for (let i = 0; i < Math.min(old.length, now.length); i += 1) {
      if (old[i] !== now[i]) adjusted += 1;
    }
  }
  if (added || removed || adjusted) messages.push(`Connections · ${added} added, ${removed} removed, ${adjusted} strength changes.`);
  $("#editor-discard").disabled = !messages.length;
  $("#editor-review-list").replaceChildren(...(messages.length ? messages : ["No unsaved changes."]).map((message) => {
    const item = document.createElement("li");
    item.textContent = message;
    return item;
  }));
  $("#editor-review-dialog").showModal();
}

function discardEditorDraft() {
  currentPatch = fullEditorOriginal.patch;
  currentBuffer = fullEditorOriginal.buffer;
  fullEditorDraft = createFullEditorDraft();
  editorNextModuleId = currentPatch.modules.length;
  editorUndo = [];
  editorRedo = [];
  fullEditorSelected = Math.max(0, Math.min(fullEditorSelected, currentPatch.modules.length - 1));
  Object.assign(editorView, { source: "", target: "", padModule: null, routeIndex: null });
  $("#editor-review-dialog").close();
  $("#full-editor-status").textContent = "Draft changes discarded.";
  renderEditor();
}

function exportEditorDraft() {
  try {
    const buffer = materializeFullEditorDraft();
    const blob = new Blob([buffer], { type: "application/octet-stream" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${currentFileName.replace(/\.bin$/i, "")}_edited.bin`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    $("#full-editor-status").textContent = "Draft binary exported.";
  } catch (error) {
    $("#full-editor-status").textContent = error.message;
  }
}

async function saveFullEditor() {
  if (editorBusy) return;
  const view = editorView.view;
  const status = $("#full-editor-status");
  editorBusy = true;
  elements.patchEditor.inert = true;
  status.textContent = "Validating and writing one combined edit…";
  try {
    const editedBuffer = materializeFullEditorDraft();
    const editedPatch = parsePatch(editedBuffer, await getModuleIndex()); let displayTitle;
    if (currentLibraryRecordId) {
      const record = await getPatch(currentLibraryRecordId);
      if (record) {
        await snapshotBeforeEdit(record, "Before full editor changes", "Automatic snapshot created by the unified patch editor.");
        const followsInternalName = record.title === currentPatch.name; const metadata = structuredClone(metadataFor(record));
        if (metadata.title === currentPatch.name) metadata.title = editedPatch.name;
        const updated = { ...record, buffer: editedBuffer, byteLength: editedBuffer.byteLength, summary: { ...editedPatch.meta }, metadata };
        if (followsInternalName) updated.title = editedPatch.name; await savePatch(updated); displayTitle = updated.title;
      }
    }
    const hadRecord = Boolean(currentLibraryRecordId);
    await inspectBuffer(editedBuffer, currentFileName, { recordId: currentLibraryRecordId, displayTitle, persist: !hadRecord });
    await refreshLibrary();
    await showFullEditor();
    editorViewState({ view });
    status.textContent = currentLibraryRecordId ? "Saved to the local library." : "Saved in this session. Export the binary to keep a copy.";
  } catch (error) { status.textContent = error.message; }
  finally {
    editorBusy = false;
    elements.patchEditor.inert = false;
  }
}

function openModuleEditor() {
  if (!editorModule) return;
  elements.dialog.close();
  $("#module-editor-name").textContent = editorModule.displayName;
  $("#module-editor-type").textContent = `${editorModule.type} · Module ${editorModule.number + 1} · Page ${editorModule.page + 1}`;
  $("#module-editor-color").replaceChildren(...EDITOR_COLORS.map(([id, name]) => {
    const option = document.createElement("option"); option.value = String(id); option.textContent = name; option.selected = id === editorModule.colorId; return option;
  }));
  const rows = editorModule.parameters.map((parameter, index) => {
    const row = document.createElement("label"); row.className = "module-parameter-control";
    row.innerHTML = `<span></span><input class="parameter-slider" type="range" min="0" max="65535"><input class="parameter-raw" type="number" min="0" max="65535" step="1"><output></output>`;
    row.querySelector("span").textContent = parameter.name.replaceAll("_", " ");
    const slider = row.querySelector(".parameter-slider"); const raw = row.querySelector(".parameter-raw"); const output = row.querySelector("output");
    slider.value = raw.value = String(parameter.raw); raw.dataset.index = String(index);
    const sync = (value) => { const safe = Math.max(0, Math.min(65535, Number(value) || 0)); slider.value = raw.value = String(Math.round(safe)); output.value = (safe / 65535).toFixed(3); };
    slider.addEventListener("input", () => sync(slider.value)); raw.addEventListener("input", () => sync(raw.value)); sync(parameter.raw);
    return row;
  });
  if (!rows.length) { const empty = document.createElement("p"); empty.className = "no-parameters"; empty.textContent = "This module has no saved parameter values; its color can still be changed."; rows.push(empty); }
  $("#module-parameter-editor").replaceChildren(...rows);
  $("#module-editor-status").textContent = currentLibraryRecordId ? "The original is snapshotted before changes are applied." : "Open files can be edited and exported; library files also receive a snapshot.";
  $("#module-editor-dialog").showModal();
}

async function applyModuleEdits(event) {
  event.preventDefault();
  if (!editorModule) return;
  const parameters = [...$("#module-parameter-editor").querySelectorAll(".parameter-raw")].map((input) => Number(input.value));
  const status = $("#module-editor-status"); status.textContent = "Validating module values…";
  try {
    const editedBuffer = editModuleSettings(currentBuffer, editorModule, { colorId: Number($("#module-editor-color").value), parameters });
    const editedPatch = parsePatch(editedBuffer, await getModuleIndex());
    let displayTitle;
    if (currentLibraryRecordId) {
      const record = await getPatch(currentLibraryRecordId);
      if (record) {
        await snapshotBeforeEdit(record, `Before editing ${editorModule.displayName}`, "Automatic snapshot created by the module editor.");
        const updated = { ...record, buffer: editedBuffer, byteLength: editedBuffer.byteLength, summary: { ...editedPatch.meta } };
        await savePatch(updated); displayTitle = updated.title;
      }
    }
    await inspectBuffer(editedBuffer, currentFileName, { recordId: currentLibraryRecordId, displayTitle });
    $("#module-editor-dialog").close();
  } catch (error) {
    status.textContent = error.message;
  }
}

function readLayoutModules() {
  return [...$("#layout-module-list").querySelectorAll(".layout-module-row")].map((row) => ({
    page: Number(row.querySelector('[data-field="page"]').value) - 1,
    position: Number(row.querySelector('[data-field="position"]').value) - 1
  }));
}

function validateLayoutAnchors() {
  const rows = [...$("#layout-module-list").querySelectorAll(".layout-module-row")];
  const groups = new Map();
  rows.forEach((row) => {
    row.classList.remove("conflict");
    const key = `${row.querySelector('[data-field="page"]').value}:${row.querySelector('[data-field="position"]').value}`;
    groups.set(key, [...(groups.get(key) || []), row]);
  });
  let collisions = 0;
  groups.forEach((group) => { if (group.length > 1) { collisions += group.length; group.forEach((row) => row.classList.add("conflict")); } });
  $("#layout-editor-status").textContent = collisions ? `${collisions} module anchors overlap. Resolve highlighted rows before saving.` : "Layout is clear · applying changes will snapshot the original.";
  return collisions === 0;
}

function openLayoutEditor() {
  if (!currentPatch) return;
  $("#layout-module-list").replaceChildren(...currentPatch.modules.map((module) => {
    const row = document.createElement("div"); row.className = "layout-module-row";
    row.innerHTML = `<span><strong></strong><small></small></span><label>Page<input data-field="page" type="number" min="1" max="64"></label><label>Position<input data-field="position" type="number" min="1" max="40"></label>`;
    row.querySelector("strong").textContent = module.displayName; row.querySelector("small").textContent = module.type;
    row.querySelector('[data-field="page"]').value = String(module.page + 1); row.querySelector('[data-field="position"]').value = String(module.position + 1);
    row.querySelectorAll("input").forEach((input) => input.addEventListener("input", validateLayoutAnchors)); return row;
  }));
  $("#layout-route-list").replaceChildren(...currentPatch.connections.map(routeEditorRow));
  const moduleOptions = currentPatch.modules.map((module) => { const option = document.createElement("option"); option.value = String(module.number); option.textContent = `${module.number + 1} · ${module.displayName}`; return option; });
  $("#route-source-module").replaceChildren(...moduleOptions.map((option) => option.cloneNode(true)));
  $("#route-destination-module").replaceChildren(...moduleOptions.map((option) => option.cloneNode(true)));
  validateLayoutAnchors(); $("#layout-editor-dialog").showModal();
}

function routeEditorRow(connection) {
  const row = document.createElement("div"); row.className = "layout-route-row";
  row.dataset.sourceModule = String(connection.sourceModule); row.dataset.sourceBlock = String(connection.sourceBlock);
  row.dataset.destinationModule = String(connection.destinationModule); row.dataset.destinationBlock = String(connection.destinationBlock);
  row.innerHTML = `<span><strong></strong><small></small></span><input type="number" min="-200" max="200" step="0.01"><output>%</output><button type="button" aria-label="Remove connection">×</button>`;
  const source = currentPatch.modules[connection.sourceModule]; const destination = currentPatch.modules[connection.destinationModule];
  row.querySelector("strong").textContent = `${source?.displayName || "Module"} → ${destination?.displayName || "Module"}`;
  row.querySelector("small").textContent = `Block ${connection.sourceBlock} → Block ${connection.destinationBlock}`;
  row.querySelector("input").value = (connection.strengthRaw / 100).toFixed(2);
  row.querySelector("button").addEventListener("click", () => row.remove()); return row;
}

function addRouteFromBuilder() {
  const connection = {
    sourceModule: Number($("#route-source-module").value), sourceBlock: Number($("#route-source-block").value),
    destinationModule: Number($("#route-destination-module").value), destinationBlock: Number($("#route-destination-block").value),
    strengthRaw: Math.round(Number($("#route-new-strength").value) * 100)
  };
  $("#layout-route-list").prepend(routeEditorRow(connection));
}

async function applyLayoutEdits(event) {
  event.preventDefault();
  if (!validateLayoutAnchors()) return;
  const connections = [...$("#layout-route-list").querySelectorAll(".layout-route-row")].map((row) => ({
    sourceModule: Number(row.dataset.sourceModule), sourceBlock: Number(row.dataset.sourceBlock), destinationModule: Number(row.dataset.destinationModule), destinationBlock: Number(row.dataset.destinationBlock), strengthRaw: Math.round(Number(row.querySelector("input").value) * 100)
  }));
  const status = $("#layout-editor-status"); status.textContent = "Validating layout and routes…";
  try {
    const editedBuffer = editLayoutAndRoutes(currentBuffer, currentPatch, { modules: readLayoutModules(), connections });
    const editedPatch = parsePatch(editedBuffer, await getModuleIndex()); let displayTitle;
    if (currentLibraryRecordId) {
      const record = await getPatch(currentLibraryRecordId);
      if (record) {
        await snapshotBeforeEdit(record, "Before layout edit", "Automatic snapshot created by the layout and routing editor.");
        const updated = { ...record, buffer: editedBuffer, byteLength: editedBuffer.byteLength, summary: { ...editedPatch.meta } };
        await savePatch(updated); displayTitle = updated.title;
      }
    }
    await inspectBuffer(editedBuffer, currentFileName, { recordId: currentLibraryRecordId, displayTitle });
    $("#layout-editor-dialog").close();
  } catch (error) { status.textContent = error.message; }
}

async function restoreRevision(revision) {
  if (!window.confirm(`Restore “${revision.label}” as the current binary? The existing snapshots will remain available.`)) return;
  const parsed = parsePatch(revision.buffer, await getModuleIndex());
  versionPatchRecord = {
    ...versionPatchRecord,
    buffer: revision.buffer,
    byteLength: revision.buffer.byteLength,
    summary: { ...parsed.meta },
    metadata: structuredClone(revision.metadata),
    title: revision.metadata.title || versionPatchRecord.title
  };
  await savePatch(versionPatchRecord);
  await refreshLibrary();
  if (currentLibraryRecordId === versionPatchRecord.id) await inspectBuffer(revision.buffer, versionPatchRecord.fileName, { recordId: versionPatchRecord.id, displayTitle: versionPatchRecord.title });
  $("#versions-status").textContent = `Restored “${revision.label}” ✓`;
}

async function deleteRevision(revision) {
  if (!window.confirm(`Delete snapshot “${revision.label}”? This cannot be undone.`)) return;
  await removeRevision(revision.id); selectedRevisionIds.delete(revision.id); await refreshRevisions();
  $("#versions-status").textContent = "Snapshot deleted.";
}

function connectionKey(connection) {
  return `${connection.sourceModule}.${connection.sourceBlock}>${connection.destinationModule}.${connection.destinationBlock}@${connection.strengthRaw}`;
}

function compareSelectedRevisions() {
  const selected = revisionRecords.filter((revision) => selectedRevisionIds.has(revision.id)).sort((a, b) => a.createdAt - b.createdAt);
  if (selected.length !== 2) return;
  const [from, to] = selected;
  const before = new Map(from.analysis.modules.map((module) => [module.number, module]));
  const after = new Map(to.analysis.modules.map((module) => [module.number, module]));
  const added = [...after.keys()].filter((number) => !before.has(number)).map((number) => after.get(number));
  const removed = [...before.keys()].filter((number) => !after.has(number)).map((number) => before.get(number));
  const changed = [...after.keys()].filter((number) => {
    if (!before.has(number)) return false;
    const a = before.get(number); const b = after.get(number);
    return a.typeId !== b.typeId || a.page !== b.page || a.position !== b.position || a.version !== b.version || a.colorId !== b.colorId || JSON.stringify(a.parameters) !== JSON.stringify(b.parameters);
  }).map((number) => ({ before: before.get(number), after: after.get(number) }));
  const fromRoutes = new Set(from.analysis.connections.map(connectionKey));
  const toRoutes = new Set(to.analysis.connections.map(connectionKey));
  const routesAdded = [...toRoutes].filter((route) => !fromRoutes.has(route)).length;
  const routesRemoved = [...fromRoutes].filter((route) => !toRoutes.has(route)).length;
  $("#comparison-from").textContent = from.label; $("#comparison-to").textContent = to.label;
  const summary = [
    [to.analysis.meta.moduleCount - from.analysis.meta.moduleCount, "Modules"],
    [to.analysis.meta.connectionCount - from.analysis.meta.connectionCount, "Routes"],
    [Math.round((to.analysis.meta.estimatedCpu - from.analysis.meta.estimatedCpu) * 100) / 100, "CPU"],
    [to.analysis.meta.pageCount - from.analysis.meta.pageCount, "Pages"]
  ];
  $("#comparison-summary").replaceChildren(...summary.map(([delta, label]) => {
    const item = document.createElement("span"); item.className = delta > 0 ? "positive" : delta < 0 ? "negative" : "";
    item.innerHTML = `<strong></strong><small></small>`; item.querySelector("strong").textContent = `${delta > 0 ? "+" : ""}${delta}${label === "CPU" ? "%" : ""}`; item.querySelector("small").textContent = label; return item;
  }));
  const groups = [
    ["Added modules", added.map((module) => module.displayName)],
    ["Removed modules", removed.map((module) => module.displayName)],
    ["Changed modules", changed.map(({ after: module }) => module.displayName)],
    ["Routing", [`${routesAdded} added`, `${routesRemoved} removed`]]
  ];
  $("#comparison-changes").replaceChildren(...groups.map(([title, items]) => {
    const group = document.createElement("section"); group.innerHTML = `<h4></h4><div></div>`; group.querySelector("h4").textContent = title;
    group.querySelector("div").replaceChildren(...(items.length ? items : ["None"]).map((value) => { const item = document.createElement("span"); item.textContent = value; return item; })); return group;
  }));
  $("#comparison-empty").hidden = true; $("#comparison-results").hidden = false;
}

async function refreshBanks() {
  try {
    bankRecords = (await listBanks()).sort((a, b) => b.updatedAt - a.updatedAt);
    $("#bank-count").textContent = String(bankRecords.length);
    if (activeBank) activeBank = bankRecords.find((bank) => bank.id === activeBank.id);
    renderBankList();
    renderActiveBank();
  } catch (error) {
    $("#bank-save-status").textContent = "Bank storage unavailable";
  }
}

async function showBanks() {
  if (!leaveEditor()) return;
  elements.hero.hidden = true;
  elements.library.hidden = true;
  elements.browse.hidden = true;
  elements.workspace.hidden = true;
  elements.patchEditor.hidden = true;
  elements.error.hidden = true;
  elements.banks.hidden = false;
  await refreshLibrary();
  await refreshBanks();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function createBank() {
  const name = window.prompt("Name this ZOIA bank:", `Bank ${bankRecords.length + 1}`)?.trim();
  if (!name) return;
  const now = Date.now();
  activeBank = { id: crypto.randomUUID(), name, createdAt: now, updatedAt: now, slots: Array(64).fill(null) };
  await saveBank(activeBank);
  await refreshBanks();
}

function renderBankList() {
  elements.bankList.replaceChildren(...bankRecords.map((bank) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `bank-list-item${activeBank?.id === bank.id ? " active" : ""}`;
    const filled = bank.slots.filter(Boolean).length;
    button.innerHTML = `<span class="bank-mini-grid"></span><span><strong></strong><small></small></span>`;
    button.querySelector("strong").textContent = bank.name;
    button.querySelector("small").textContent = `${filled} of 64 slots`;
    button.querySelector(".bank-mini-grid").replaceChildren(...Array.from({ length: 4 }, (_, index) => {
      const dot = document.createElement("i");
      dot.classList.toggle("filled", index < Math.ceil(filled / 16));
      return dot;
    }));
    button.addEventListener("click", () => { activeBank = bank; selectedBankPatchId = undefined; renderBankList(); renderActiveBank(); });
    return button;
  }));
}

function renderActiveBank() {
  const hasBank = Boolean(activeBank);
  $("#bank-empty").hidden = hasBank;
  $("#bank-content").hidden = !hasBank;
  if (!hasBank) return;
  $("#bank-name").value = activeBank.name;
  renderBankSlots();
  renderBankPalette();
  renderBankHealth();
}

function renderBankSlots() {
  const patches = new Map(libraryRecords.map((record) => [record.id, record]));
  const duplicateIds = new Set(activeBank.slots.filter((id, index, slots) => id && slots.indexOf(id) !== index));
  elements.bankSlots.replaceChildren(...activeBank.slots.map((patchRecordId, index) => {
    const record = patches.get(patchRecordId);
    const row = document.createElement("div");
    row.className = `bank-slot${record ? " filled" : ""}${patchRecordId && !record ? " missing" : ""}${duplicateIds.has(patchRecordId) ? " duplicate" : ""}`;
    row.dataset.slot = String(index);
    row.innerHTML = `<span class="slot-number"></span><button class="slot-patch" type="button"><strong></strong><small></small></button><span class="slot-state"></span><button class="slot-clear" type="button" aria-label="Clear slot">×</button>`;
    row.querySelector(".slot-number").textContent = String(index).padStart(3, "0");
    row.querySelector(".slot-patch strong").textContent = record?.title || (patchRecordId ? "Missing library patch" : "Empty slot");
    row.querySelector(".slot-patch small").textContent = record ? bankFileName(index, record) : "Drop or select a patch";
    row.querySelector(".slot-state").textContent = duplicateIds.has(patchRecordId) ? "Duplicate" : record ? "Ready" : patchRecordId ? "Missing" : "Empty";
    row.querySelector(".slot-clear").hidden = !patchRecordId;
    row.querySelector(".slot-clear").addEventListener("click", () => assignBankSlot(index, null));
    row.querySelector(".slot-patch").addEventListener("click", () => {
      if (selectedBankPatchId) assignBankSlot(index, selectedBankPatchId);
      else if (record) inspectBuffer(record.buffer, record.fileName);
    });
    if (record) {
      row.draggable = true;
      row.addEventListener("dragstart", (event) => event.dataTransfer.setData("application/x-zoia-slot", String(index)));
    }
    row.addEventListener("dragover", (event) => { event.preventDefault(); row.classList.add("drag-over"); });
    row.addEventListener("dragleave", () => row.classList.remove("drag-over"));
    row.addEventListener("drop", (event) => {
      event.preventDefault(); row.classList.remove("drag-over");
      const sourceSlot = event.dataTransfer.getData("application/x-zoia-slot");
      const patchIdValue = event.dataTransfer.getData("application/x-zoia-patch");
      if (sourceSlot !== "") moveBankSlot(Number(sourceSlot), index);
      else if (patchIdValue) assignBankSlot(index, patchIdValue);
    });
    return row;
  }));
}

function renderBankPalette() {
  const query = $("#bank-patch-search").value.trim().toLowerCase();
  const matches = libraryRecords.filter((record) => `${record.title} ${record.fileName}`.toLowerCase().includes(query));
  elements.bankPatchList.replaceChildren(...matches.map((record) => {
    const button = document.createElement("button");
    button.type = "button";
    button.draggable = true;
    button.className = `bank-patch${selectedBankPatchId === record.id ? " selected" : ""}`;
    button.innerHTML = `<span class="library-patch-icon"><i></i><i></i><i></i><i></i></span><span><strong></strong><small></small></span>`;
    button.querySelector("strong").textContent = record.title;
    button.querySelector("small").textContent = `${record.summary.moduleCount} modules · ${record.summary.estimatedCpu}% CPU`;
    button.addEventListener("click", () => {
      selectedBankPatchId = selectedBankPatchId === record.id ? undefined : record.id;
      $("#selected-bank-patch").textContent = selectedBankPatchId ? `${record.title} selected` : "No patch selected";
      renderBankPalette();
    });
    button.addEventListener("dragstart", (event) => event.dataTransfer.setData("application/x-zoia-patch", record.id));
    return button;
  }));
  if (!matches.length) {
    const empty = document.createElement("p"); empty.className = "palette-empty";
    empty.textContent = libraryRecords.length ? "No matching patches." : "Import patches into your local library first.";
    elements.bankPatchList.append(empty);
  }
}

async function persistActiveBank(message = "Saved locally") {
  if (!activeBank) return;
  activeBank.updatedAt = Date.now();
  await saveBank(activeBank);
  $("#bank-save-status").textContent = message;
  bankRecords = (await listBanks()).sort((a, b) => b.updatedAt - a.updatedAt);
  renderBankList();
}

async function assignBankSlot(index, patchRecordId) {
  activeBank.slots[index] = patchRecordId;
  renderBankSlots(); renderBankHealth();
  await persistActiveBank(`Slot ${String(index).padStart(3, "0")} saved`);
}

async function moveBankSlot(source, destination) {
  if (source === destination) return;
  [activeBank.slots[source], activeBank.slots[destination]] = [activeBank.slots[destination], activeBank.slots[source]];
  renderBankSlots(); renderBankHealth();
  await persistActiveBank(`Moved slot ${String(source).padStart(3, "0")} → ${String(destination).padStart(3, "0")}`);
}

function renderBankHealth() {
  const filled = activeBank.slots.filter(Boolean);
  const duplicates = filled.length - new Set(filled).size;
  const missing = filled.filter((id) => !libraryRecords.some((record) => record.id === id)).length;
  $("#bank-health").innerHTML = `<span class="health-ready"><b>${filled.length}</b> ready</span><span><b>${64 - filled.length}</b> empty</span><span class="${duplicates ? "health-warning" : ""}"><b>${duplicates}</b> duplicates</span><span class="${missing ? "health-error" : ""}"><b>${missing}</b> missing</span>`;
}

function safeBankName(value) {
  return value.normalize("NFKD").replace(/[^a-zA-Z0-9 _-]/g, "").trim().replace(/\s+/g, "_").slice(0, 32) || "zoia_bank";
}

function bankFileName(slot, record) {
  const title = safeBankName(record.title).toLowerCase().slice(0, 20);
  return `${String(slot).padStart(3, "0")}_zoia_${title}.bin`;
}

function bankFiles() {
  const patches = new Map(libraryRecords.map((record) => [record.id, record]));
  return activeBank.slots.flatMap((id, slot) => {
    const record = patches.get(id);
    return record ? [{ name: bankFileName(slot, record), data: new Uint8Array(record.buffer) }] : [];
  });
}

async function importBankZip(file) {
  if (!file?.name.toLowerCase().endsWith(".zip")) throw new Error("Choose a .zip bank archive.");
  const entries = await readZip(await file.arrayBuffer(), { extensions: [".bin"] });
  const name = file.name.replace(/\.zip$/i, "").replace(/[_-]+/g, " ").trim();
  await importBankEntries(entries, name, file.lastModified, "ZIP");
}

async function importBankFolder(files) {
  const bins = [...files].filter((file) => file.name.toLowerCase().endsWith(".bin"));
  if (!bins.length) throw new Error("The selected folder does not contain any .bin patches.");
  const entries = await Promise.all(bins.map(async (file) => ({ name: file.name, data: new Uint8Array(await file.arrayBuffer()) })));
  const relativePath = bins[0].webkitRelativePath || "";
  const name = relativePath.split("/")[0].replace(/[_-]+/g, " ").trim();
  await importBankEntries(entries, name, Math.max(...bins.map((file) => file.lastModified || 0)), "folder");
}

async function importBankEntries(entries, bankName, lastModified, sourceLabel) {
  const catalog = await getModuleIndex();
  const slots = Array(64).fill(null);
  const failures = [];
  let imported = 0;

  for (const entry of entries) {
    const match = entry.name.match(/^(\d{3})_/);
    const slot = match ? Number(match[1]) : -1;
    if (slot < 0 || slot > 63) { failures.push(`${entry.name}: no 000–063 slot prefix`); continue; }
    if (slots[slot]) { failures.push(`${entry.name}: slot ${match[1]} is already filled`); continue; }
    try {
      const buffer = entry.data.buffer.slice(entry.data.byteOffset, entry.data.byteOffset + entry.data.byteLength);
      const patch = parsePatch(buffer, catalog);
      const record = makeLibraryRecord(patch, buffer, entry.name, lastModified);
      await savePatch(record);
      slots[slot] = record.id;
      imported += 1;
    } catch (error) {
      failures.push(`${entry.name}: ${error.message}`);
    }
  }

  if (!imported) throw new Error("No valid numbered ZOIA patches were found. Bank filenames must begin with slots 000 through 063.");
  const now = Date.now();
  const name = bankName || `Imported bank ${bankRecords.length + 1}`;
  activeBank = { id: crypto.randomUUID(), name, createdAt: now, updatedAt: now, slots };
  await saveBank(activeBank);
  await refreshLibrary();
  await refreshBanks();
  $("#bank-save-status").textContent = failures.length
    ? `Imported ${imported} patches · skipped ${failures.length}`
    : `Imported ${imported} patches from ${sourceLabel}`;
}

function exportBankZip() {
  const files = bankFiles();
  if (!files.length) { window.alert("Add at least one patch before exporting this bank."); return; }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(createZip(files));
  link.download = `${safeBankName(activeBank.name)}.zip`;
  link.click(); URL.revokeObjectURL(link.href);
  $("#bank-save-status").textContent = `Exported ${files.length} patches as ZIP`;
}

async function exportBankFolder() {
  if (!("showDirectoryPicker" in window)) { window.alert("Direct folder export is not supported in this browser. Use Export ZIP instead."); return; }
  const files = bankFiles();
  if (!files.length) { window.alert("Add at least one patch before exporting this bank."); return; }
  try {
    const root = await window.showDirectoryPicker({ mode: "readwrite" });
    const folder = await root.getDirectoryHandle(safeBankName(activeBank.name), { create: true });
    for (const file of files) {
      const handle = await folder.getFileHandle(file.name, { create: true });
      const writable = await handle.createWritable(); await writable.write(file.data); await writable.close();
    }
    $("#bank-save-status").textContent = `Wrote ${files.length} patches to folder`;
  } catch (error) {
    if (error.name !== "AbortError") $("#bank-save-status").textContent = `Folder export failed: ${error.message}`;
  }
}

function showLibrary() {
  if (!leaveEditor()) return;
  elements.hero.hidden = true;
  elements.browse.hidden = true;
  elements.banks.hidden = true;
  elements.workspace.hidden = true;
  elements.patchEditor.hidden = true;
  elements.error.hidden = true;
  elements.library.hidden = false;
  refreshLibrary();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function showBrowse() {
  if (!leaveEditor()) return;
  elements.hero.hidden = true;
  elements.library.hidden = true;
  elements.banks.hidden = true;
  elements.workspace.hidden = true;
  elements.patchEditor.hidden = true;
  elements.error.hidden = true;
  elements.browse.hidden = false;
  if (!elements.patchGrid.children.length) loadBrowseResults();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function loadBrowseResults() {
  elements.browseMessage.hidden = false;
  elements.browseMessage.className = "browse-message loading";
  elements.browseMessage.textContent = "Loading community patches…";
  elements.patchGrid.setAttribute("aria-busy", "true");
  try {
    const result = await browsePatches({ page: browsePage, search: browseQuery });
    browseTotalPages = result.totalPages;
    $("#browse-result-count").textContent = `${result.total.toLocaleString()} result${result.total === 1 ? "" : "s"}`;
    $("#browse-page-label").textContent = `Page ${browsePage} of ${browseTotalPages}`;
    $("#browse-previous").disabled = browsePage <= 1;
    $("#browse-next").disabled = browsePage >= browseTotalPages;
    elements.patchGrid.replaceChildren(...result.patches.map(renderCommunityCard));
    elements.browseMessage.hidden = result.patches.length > 0;
    if (!result.patches.length) {
      elements.browseMessage.className = "browse-message";
      elements.browseMessage.textContent = "No patches matched that search.";
    }
  } catch (error) {
    elements.patchGrid.replaceChildren();
    elements.browseMessage.hidden = false;
    elements.browseMessage.className = "browse-message error";
    elements.browseMessage.textContent = `PatchStorage could not be reached. ${error.message}`;
  } finally {
    elements.patchGrid.removeAttribute("aria-busy");
  }
}

function renderCommunityCard(patch) {
  const card = document.createElement("article");
  card.className = "community-card";
  card.innerHTML = `
    <button class="community-art" type="button" aria-label="View patch details"></button>
    <div class="community-body">
      <div class="community-category"></div>
      <button class="community-title" type="button"></button>
      <p class="community-author"></p>
      <p class="community-excerpt"></p>
      <div class="community-footer"><span></span><span></span><span></span></div>
    </div>`;
  const art = card.querySelector(".community-art");
  if (patch.artwork?.thumbnail_url) {
    const image = document.createElement("img");
    image.src = patch.artwork.thumbnail_url;
    image.alt = "";
    image.loading = "lazy";
    art.append(image);
  } else {
    art.classList.add("art-placeholder");
    art.textContent = "ZOIA";
  }
  card.querySelector(".community-category").textContent = patch.categories?.[0]?.name || "Patch";
  card.querySelector(".community-title").textContent = patch.title;
  card.querySelector(".community-author").textContent = `by ${patch.author?.name || "Unknown"}`;
  card.querySelector(".community-excerpt").textContent = patch.excerpt || "No description provided.";
  const stats = card.querySelectorAll(".community-footer span");
  stats[0].textContent = `↓ ${Number(patch.download_count || 0).toLocaleString()}`;
  stats[1].textContent = `♡ ${Number(patch.like_count || 0).toLocaleString()}`;
  stats[2].textContent = `v${patch.revision || "—"}`;
  [art, card.querySelector(".community-title")].forEach((button) => button.addEventListener("click", () => openCommunityPatch(patch.id)));
  return card;
}

async function openCommunityPatch(id) {
  selectedCommunityPatch = undefined;
  $("#download-status").textContent = "Loading patch details…";
  $("#patch-dialog-title").textContent = "Loading…";
  $("#patch-dialog-save").disabled = true;
  elements.patchDialog.showModal();
  try {
    const patch = await getPatchDetails(id);
    selectedCommunityPatch = patch;
    $("#patch-dialog-title").textContent = patch.title;
    $("#patch-dialog-category").textContent = patch.categories?.[0]?.name || "Community patch";
    $("#patch-dialog-byline").textContent = `by ${patch.author?.name || "Unknown"} · Revision ${patch.revision || "—"}`;
    $("#patch-dialog-content").textContent = patch.content || patch.excerpt || "No description provided.";
    $("#patch-dialog-external").href = patch.url;
    $("#patch-dialog-stats").replaceChildren(...[
      [`${Number(patch.download_count || 0).toLocaleString()}`, "Downloads"],
      [`${Number(patch.like_count || 0).toLocaleString()}`, "Likes"],
      [`${Number(patch.view_count || 0).toLocaleString()}`, "Views"]
    ].map(([value, label]) => {
      const item = document.createElement("span"); item.innerHTML = `<strong></strong><small></small>`;
      item.querySelector("strong").textContent = value; item.querySelector("small").textContent = label;
      return item;
    }));
    $("#patch-dialog-tags").replaceChildren(...(patch.tags || []).slice(0, 10).map((tag) => {
      const item = document.createElement("span"); item.textContent = tag.name; return item;
    }));
    const art = $("#patch-dialog-art");
    art.replaceChildren();
    if (patch.artwork?.url) {
      const image = document.createElement("img"); image.src = patch.artwork.url; image.alt = ""; art.append(image);
    } else {
      art.textContent = "ZOIA"; art.classList.add("art-placeholder");
    }
    $("#patch-dialog-save").disabled = false;
    $("#download-status").textContent = "";
  } catch (error) {
    $("#download-status").textContent = `Could not load details. ${error.message}`;
  }
}

async function saveCommunityPatch() {
  if (!selectedCommunityPatch) return;
  const button = $("#patch-dialog-save");
  const file = selectedCommunityPatch.files?.find((candidate) => isAllowedPatchFile(candidate.filename || ""));
  if (!file) {
    $("#download-status").textContent = "This upload does not include a compatible .bin or .zip file.";
    return;
  }
  button.disabled = true;
  button.textContent = "Downloading…";
  try {
    const buffer = await downloadPatchFile(file.url);
    const modified = Date.parse(selectedCommunityPatch.updated_at) || 0;
    let count = 1;
    let patch;
    if (file.filename.toLowerCase().endsWith(".zip")) {
      count = await importZipBuffer(buffer, { lastModified: modified, metadata: selectedCommunityPatch });
    } else {
      patch = await saveBinToLibrary(buffer, file.filename, { lastModified: modified, metadata: selectedCommunityPatch });
      await refreshLibrary();
    }
    button.textContent = "Saved to library ✓";
    $("#download-status").textContent = file.filename.toLowerCase().endsWith(".zip") ? `${count} patches from the ZIP are ready in your local library.` : `${patch.name} is ready in your local library.`;
  } catch (error) {
    button.disabled = false;
    button.textContent = "Try again";
    $("#download-status").textContent = `The patch could not be saved. ${error.message}`;
  }
}

async function importLibraryFiles(files) {
  const validFiles = [...files].filter((file) => isAllowedPatchFile(file.name));
  if (!validFiles.length) return;
  elements.libraryStatus.textContent = `Importing 0 of ${validFiles.length}…`;
  const catalog = await getModuleIndex();
  let imported = 0;
  let processed = 0;
  for (const file of validFiles) {
    try {
      const buffer = await file.arrayBuffer();
      if (file.name.toLowerCase().endsWith(".zip")) imported += await importZipBuffer(buffer, { lastModified: file.lastModified, refresh: false });
      else {
        const patch = parsePatch(buffer, catalog);
        await savePatch(makeLibraryRecord(patch, buffer, file.name, file.lastModified));
        imported += 1;
      }
    } catch (error) {
      console.warn(`Could not import ${file.name}`, error);
    }
    processed += 1;
    elements.libraryStatus.textContent = `Processing ${processed} of ${validFiles.length}…`;
  }
  elements.libraryInput.value = "";
  await refreshLibrary();
  elements.libraryStatus.textContent = `Imported ${imported} patch${imported === 1 ? "" : "es"}.`;
}

function render(patch) {
  elements.patchName.textContent = patch.name;
  elements.fileName.textContent = currentFileName;
  $("#module-count").textContent = patch.meta.moduleCount;
  $("#connection-count").textContent = patch.meta.connectionCount;
  $("#page-count").textContent = patch.meta.pageCount;
  $("#cpu-total").textContent = `${patch.meta.estimatedCpu}%`;
  elements.search.value = "";
  renderModules(patch.modules);
  elements.pages.replaceChildren(...patch.pages.map((page) => {
    const row = document.createElement("div");
    row.className = "page-item";
    row.innerHTML = `<span class="page-index">${String(page.number + 1).padStart(2, "0")}</span><b></b><span>${page.moduleCount} mod${page.moduleCount === 1 ? "" : "s"}</span>`;
    row.querySelector("b").textContent = page.name;
    return row;
  }));
  renderChart(patch.connections);
  renderVisualizer(patch);
  renderInspector(patch);
}

function renderModules(modules) {
  elements.modules.replaceChildren(...modules.map((module) => {
    const row = document.createElement("div");
    row.className = "module-row";
    row.dataset.search = `${module.displayName} ${module.type} ${module.category}`.toLowerCase();
    row.innerHTML = `
      <span class="module-number">${String(module.number + 1).padStart(2, "0")}</span>
      <span class="module-name"><strong></strong><span></span></span>
      <span class="category"></span>
      <span class="page-num">PG ${module.page + 1}</span>
      <span class="cpu"><i class="color-dot"></i>${module.cpu}%</span>`;
    row.querySelector("strong").textContent = module.displayName;
    row.querySelector(".module-name span").textContent = module.customName ? module.type : `v${module.version}`;
    row.querySelector(".category").textContent = module.category;
    row.querySelector(".color-dot").style.background = module.colorHex;
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-label", `View details for ${module.displayName}`);
    row.addEventListener("click", () => showModuleDetails(module));
    row.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") showModuleDetails(module); });
    return row;
  }));
  elements.emptyFilter.hidden = modules.length > 0;
}

function renderVisualizer(patch) {
  const pageWidth = 910;
  const canvasWidth = Math.max(1080, patch.pages.length * pageWidth);
  const canvasHeight = 560;
  elements.graph.style.width = `${canvasWidth}px`;
  elements.graph.style.height = `${canvasHeight}px`;
  elements.connectionLayer.setAttribute("viewBox", `0 0 ${canvasWidth} ${canvasHeight}`);

  const positions = new Map();
  const cards = patch.modules.map((module) => {
    const gridPosition = Math.max(0, module.position);
    const column = gridPosition % 8;
    const row = Math.min(4, Math.floor(gridPosition / 8));
    const x = module.page * pageWidth + 34 + column * 108;
    const y = 62 + row * 96;
    positions.set(module.number, { x: x + 47, y: y + 31 });
    const card = document.createElement("button");
    card.type = "button";
    card.className = "graph-module";
    card.dataset.page = String(module.page);
    card.style.cssText = `left:${x}px;top:${y}px;--module-color:${module.colorHex}`;
    card.innerHTML = `<span class="graph-index"></span><strong></strong><small></small><span class="footprint" aria-label="Default module footprint"></span>`;
    card.querySelector(".graph-index").textContent = String(module.number + 1).padStart(2, "0");
    card.querySelector("strong").textContent = module.displayName;
    card.querySelector("small").textContent = module.category;
    card.querySelector(".footprint").replaceChildren(...Array.from({ length: Math.min(8, module.footprint) }, () => document.createElement("i")));
    card.addEventListener("click", () => showModuleDetails(module));
    return card;
  });
  elements.graphModules.replaceChildren(...cards);

  const namespace = "http://www.w3.org/2000/svg";
  const pageGuides = patch.pages.map((page) => {
    const group = document.createElementNS(namespace, "g");
    group.classList.add("page-guide");
    group.dataset.page = String(page.number);
    const rect = document.createElementNS(namespace, "rect");
    rect.setAttribute("x", String(page.number * pageWidth + 12));
    rect.setAttribute("y", "18");
    rect.setAttribute("width", String(pageWidth - 24));
    rect.setAttribute("height", "520");
    const label = document.createElementNS(namespace, "text");
    label.setAttribute("x", String(page.number * pageWidth + 32));
    label.setAttribute("y", "43");
    label.textContent = `${String(page.number + 1).padStart(2, "0")}  ${page.name}`;
    group.append(rect, label);
    return group;
  });
  const paths = patch.connections.map((connection, index) => {
    const source = positions.get(connection.sourceModule);
    const destination = positions.get(connection.destinationModule);
    if (!source || !destination) return null;
    const path = document.createElementNS(namespace, "path");
    const bend = Math.max(42, Math.abs(destination.x - source.x) * .42);
    path.setAttribute("d", `M ${source.x} ${source.y} C ${source.x + bend} ${source.y}, ${destination.x - bend} ${destination.y}, ${destination.x} ${destination.y}`);
    path.setAttribute("class", "connection-path");
    path.dataset.sourcePage = String(patch.modules[connection.sourceModule]?.page ?? -1);
    path.dataset.destinationPage = String(patch.modules[connection.destinationModule]?.page ?? -1);
    path.style.setProperty("--route-delay", `${(index % 12) * 35}ms`);
    path.tabIndex = 0;
    path.setAttribute("role", "button");
    const title = document.createElementNS(namespace, "title");
    title.textContent = `${patch.modules[connection.sourceModule]?.displayName || "Module"} → ${patch.modules[connection.destinationModule]?.displayName || "Module"} · ${connection.strength}%`;
    path.append(title);
    path.addEventListener("click", () => selectRoute(path, connection));
    path.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") selectRoute(path, connection); });
    return path;
  }).filter(Boolean);
  elements.connectionLayer.replaceChildren(...pageGuides, ...paths);

  const filterButtons = [{ number: -1, name: "All pages" }, ...patch.pages].map((page, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `page-filter${index === 0 ? " active" : ""}`;
    button.textContent = page.number === -1 ? page.name : String(page.number + 1).padStart(2, "0");
    button.title = page.name;
    button.addEventListener("click", () => filterGraph(page.number, button));
    return button;
  });
  elements.pageFilters.replaceChildren(...filterButtons);
  $("#visible-module-count").textContent = `${patch.modules.length} modules`;
}

function renderInspector(patch) {
  const metadata = [
    ["File size", `${(patch.byteLength / 1024).toFixed(0)} KB`],
    ["Audio I/O", `${patch.meta.audioInputs} in · ${patch.meta.audioOutputs} out`],
    ["MIDI modules", patch.meta.midiModules],
    ["Starred", patch.meta.starredCount]
  ];
  $("#patch-metadata").replaceChildren(...metadata.flatMap(([label, value]) => {
    const term = document.createElement("dt"); term.textContent = label;
    const detail = document.createElement("dd"); detail.textContent = String(value);
    return [term, detail];
  }));
  const stars = patch.starred.slice(0, 8).map((star) => {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "starred-item";
    item.innerHTML = `<span>★</span><b></b><small></small>`;
    item.querySelector("b").textContent = star.moduleName;
    item.querySelector("small").textContent = `${star.blockName}${star.midiCc === null ? "" : ` · CC ${star.midiCc}`}`;
    item.addEventListener("click", () => {
      const module = patch.modules[star.module];
      if (module) showModuleDetails(module);
    });
    return item;
  });
  if (!stars.length) {
    const empty = document.createElement("p");
    empty.className = "inspector-empty";
    empty.textContent = "No starred parameters in this patch.";
    stars.push(empty);
  }
  $("#starred-list").replaceChildren(...stars);
  $("#route-title").textContent = "Select a connection line";
  $("#route-blocks").textContent = "Its source, destination, and strength will appear here.";
}

function selectRoute(path, connection) {
  elements.connectionLayer.querySelectorAll(".connection-path").forEach((item) => item.classList.toggle("selected", item === path));
  $("#route-title").textContent = `${connection.sourceName} → ${connection.destinationName}`;
  $("#route-blocks").textContent = `${connection.sourceBlockName} → ${connection.destinationBlockName} · ${connection.strength}% strength`;
  $("#route-inspector").classList.add("has-route");
}

function filterGraph(pageNumber, activeButton) {
  elements.pageFilters.querySelectorAll("button").forEach((button) => button.classList.toggle("active", button === activeButton));
  elements.graphModules.querySelectorAll(".graph-module").forEach((module) => {
    module.hidden = pageNumber >= 0 && Number(module.dataset.page) !== pageNumber;
  });
  elements.connectionLayer.querySelectorAll(".connection-path").forEach((path) => {
    path.hidden = pageNumber >= 0 && Number(path.dataset.sourcePage) !== pageNumber && Number(path.dataset.destinationPage) !== pageNumber;
  });
  elements.connectionLayer.querySelectorAll(".page-guide").forEach((guide) => {
    guide.classList.toggle("muted", pageNumber >= 0 && Number(guide.dataset.page) !== pageNumber);
  });
  const visible = pageNumber < 0 ? currentPatch.modules.length : currentPatch.modules.filter((module) => module.page === pageNumber).length;
  $("#visible-module-count").textContent = `${visible} module${visible === 1 ? "" : "s"}`;
  if (pageNumber >= 0) document.querySelector(".graph-scroll").scrollTo({ left: pageNumber * 910, behavior: "smooth" });
}

function showModuleDetails(module) {
  editorModule = module;
  $("#dialog-color").style.background = module.colorHex;
  $("#dialog-category").textContent = module.category;
  $("#dialog-name").textContent = module.displayName;
  $("#dialog-type").textContent = module.customName ? `${module.type} · Custom label` : `Module ${module.number + 1} · ${module.color}`;
  $("#dialog-description").textContent = module.description;
  const facts = [
    ["Page", `${module.page + 1}`], ["Grid position", `${module.position + 1}`],
    ["Version", `${module.version}`], ["Estimated CPU", `${module.cpu}%`]
  ];
  $("#module-facts").replaceChildren(...facts.flatMap(([label, value]) => {
    const term = document.createElement("dt"); term.textContent = label;
    const detail = document.createElement("dd"); detail.textContent = value;
    return [term, detail];
  }));
  $("#parameter-count").textContent = `${module.parameters.length} saved`;
  $("#parameter-list").replaceChildren(...module.parameters.map((parameter) => {
    const row = document.createElement("div");
    row.className = "parameter-row";
    row.innerHTML = `<span></span><div class="parameter-meter"><i></i></div><code></code>`;
    row.querySelector("span").textContent = parameter.name.replaceAll("_", " ");
    row.querySelector("i").style.width = `${Math.max(0, Math.min(100, parameter.normalized * 100))}%`;
    row.querySelector("code").textContent = parameter.normalized.toFixed(3);
    return row;
  }));
  if (!module.parameters.length) {
    const empty = document.createElement("p"); empty.className = "no-parameters"; empty.textContent = "This module has no saved parameters.";
    $("#parameter-list").append(empty);
  }
  $("#block-count").textContent = `${module.blocks.length} available`;
  $("#block-list").replaceChildren(...module.blocks.map((block) => {
    const item = document.createElement("div");
    item.className = `block-item ${block.type || "block"}`;
    item.innerHTML = `<i></i><span></span><small></small>`;
    item.querySelector("span").textContent = block.label;
    item.querySelector("small").textContent = block.type?.replaceAll("_", " ") || "block";
    return item;
  }));
  elements.dialog.showModal();
}

function renderChart(connections) {
  const buckets = Array(10).fill(0);
  connections.forEach(({ strength }) => {
    const bucket = Math.max(0, Math.min(9, Math.floor(Math.abs(strength) / 10)));
    buckets[bucket] += 1;
  });
  const max = Math.max(1, ...buckets);
  elements.chart.replaceChildren(...buckets.map((count, index) => {
    const item = document.createElement("div");
    item.className = "bar-wrap";
    item.title = `${count} connection${count === 1 ? "" : "s"} between ${index * 10}% and ${index === 9 ? "100+" : (index + 1) * 10 + "%"}`;
    item.innerHTML = `<div class="bar" style="height:${Math.max(2, count / max * 100)}%"></div><small>${index * 10}</small>`;
    return item;
  }));
}

function leaveEditor() {
  if (elements.patchEditor.hidden) return true;
  if (editorBusy || (editorUndo.length && !window.confirm("Discard unsaved patch edits?"))) return false;
  currentPatch = fullEditorOriginal.patch;
  currentBuffer = fullEditorOriginal.buffer;
  return true;
}

function reset() {
  if (!leaveEditor()) return;
  currentPatch = undefined;
  elements.input.value = "";
  elements.workspace.hidden = true;
  elements.patchEditor.hidden = true;
  elements.library.hidden = true;
  elements.browse.hidden = true;
  elements.banks.hidden = true;
  elements.error.hidden = true;
  elements.hero.hidden = false;
  window.scrollTo({ top: 0, behavior: "smooth" });
}

elements.choose.addEventListener("click", () => elements.input.click());
elements.dropZone.addEventListener("click", (event) => { if (!event.target.closest("button")) elements.input.click(); });
elements.input.addEventListener("change", () => inspectFile(elements.input.files?.[0]));
elements.demo.addEventListener("click", async () => {
  try {
    const response = await fetch(`./sample/demo.bin?v=${ASSET_VERSION}`);
    if (!response.ok) throw new Error("The demo patch could not be loaded.");
    await inspectBuffer(await response.arrayBuffer(), "000_zoia_Juniper.bin");
  } catch (error) {
    elements.hero.hidden = true;
    elements.error.hidden = false;
    elements.errorMessage.textContent = error.message;
  }
});
[elements.reset, elements.errorReset].forEach((button) => button.addEventListener("click", reset));
["dragenter", "dragover"].forEach((name) => elements.dropZone.addEventListener(name, (event) => {
  event.preventDefault(); elements.dropZone.classList.add("dragging");
}));
["dragleave", "drop"].forEach((name) => elements.dropZone.addEventListener(name, (event) => {
  event.preventDefault(); elements.dropZone.classList.remove("dragging");
}));
elements.dropZone.addEventListener("drop", (event) => inspectFile(event.dataTransfer?.files?.[0]));
elements.search.addEventListener("input", () => {
  const query = elements.search.value.trim().toLowerCase();
  let visible = 0;
  elements.modules.querySelectorAll(".module-row").forEach((row) => {
    row.hidden = !row.dataset.search.includes(query);
    if (!row.hidden) visible += 1;
  });
  elements.emptyFilter.hidden = visible > 0;
});
elements.export.addEventListener("click", () => {
  if (!currentPatch) return;
  const blob = new Blob([JSON.stringify(currentPatch, null, 2)], { type: "application/json" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${currentFileName.replace(/\.bin$/i, "")}.json`;
  link.click();
  URL.revokeObjectURL(link.href);
});
document.querySelectorAll(".view-tab").forEach((tab) => tab.addEventListener("click", () => {
  document.querySelectorAll(".view-tab").forEach((item) => item.classList.toggle("active", item === tab));
  $("#inventory-view").hidden = tab.dataset.view !== "inventory";
  $("#visualizer-view").hidden = tab.dataset.view !== "visualizer";
}));
$("#dialog-close").addEventListener("click", () => elements.dialog.close());
$("#edit-module-button").addEventListener("click", () => {
  if (!editorModule) return;
  fullEditorSelected = editorModule.number;
  elements.dialog.close();
  showFullEditor();
});
$("#module-editor-close").addEventListener("click", () => $("#module-editor-dialog").close());
$("#module-editor-form").addEventListener("submit", applyModuleEdits);
$("#layout-editor-close").addEventListener("click", () => $("#layout-editor-dialog").close());
$("#layout-editor-form").addEventListener("submit", applyLayoutEdits);
$("#add-route").addEventListener("click", addRouteFromBuilder);
elements.dialog.addEventListener("click", (event) => {
  const rect = elements.dialog.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) elements.dialog.close();
});
$("#library-nav").addEventListener("click", showLibrary);
$("#browse-nav").addEventListener("click", showBrowse);
$("#banks-nav").addEventListener("click", showBanks);
$("#library-home").addEventListener("click", reset);
$("#browse-home").addEventListener("click", reset);
$("#banks-home").addEventListener("click", reset);
[$("#library-import"), $("#library-empty-import")].forEach((button) => button.addEventListener("click", () => elements.libraryInput.click()));
elements.libraryInput.addEventListener("change", () => importLibraryFiles(elements.libraryInput.files || []));
elements.librarySearch.addEventListener("input", renderLibrary);
elements.librarySort.addEventListener("change", renderLibrary);
$("#browse-form").addEventListener("submit", (event) => {
  event.preventDefault(); browseQuery = $("#browse-search").value.trim(); browsePage = 1; loadBrowseResults();
});
$("#browse-previous").addEventListener("click", () => { if (browsePage > 1) { browsePage -= 1; loadBrowseResults(); window.scrollTo({ top: 180, behavior: "smooth" }); } });
$("#browse-next").addEventListener("click", () => { if (browsePage < browseTotalPages) { browsePage += 1; loadBrowseResults(); window.scrollTo({ top: 180, behavior: "smooth" }); } });
$("#patch-dialog-close").addEventListener("click", () => elements.patchDialog.close());
$("#patch-dialog-save").addEventListener("click", saveCommunityPatch);
elements.patchDialog.addEventListener("close", () => { $("#patch-dialog-save").textContent = "Add to local library"; $("#patch-dialog-art").classList.remove("art-placeholder"); });
$("#edit-metadata-button").addEventListener("click", async () => {
  if (!currentLibraryRecordId) return;
  const record = await getPatch(currentLibraryRecordId);
  if (record) openMetadataEditor(record);
});
$("#versions-button").addEventListener("click", () => openVersionHistory());
$(".brand").addEventListener("click", (event) => {
  if (elements.patchEditor.hidden) return;
  event.preventDefault();
  reset();
});
$("#editor-hub-button").addEventListener("click", showFullEditor);
$("#new-patch-button").addEventListener("click", async () => {
  await inspectBuffer(createEmptyPatch(), "untitled.bin");
  if (!elements.workspace.hidden) await showFullEditor();
});
$("#patch-editor-back").addEventListener("click", () => {
  if (!leaveEditor()) return;
  elements.patchEditor.hidden = true;
  elements.workspace.hidden = false;
  window.scrollTo({ top: 0, behavior: "smooth" });
});
$("#editor-tabs").addEventListener("click", (event) => {
  const tab = event.target.closest("[data-editor-view]");
  if (tab) editorViewState({ view: tab.dataset.editorView });
});
$("#editor-undo").addEventListener("click", () => shiftEditorHistory(editorUndo, editorRedo, "Edit undone."));
$("#editor-redo").addEventListener("click", () => shiftEditorHistory(editorRedo, editorUndo, "Edit restored."));
$("#editor-review").addEventListener("click", reviewEditorChanges);
$("#editor-discard").addEventListener("click", discardEditorDraft);
$("#full-editor-iq").addEventListener("click", openIqMigration);
$("#editor-iq-cancel").addEventListener("click", () => $("#editor-iq-dialog").close());
$("#editor-iq-form").addEventListener("submit", applyIqMigration);
$("#editor-module-duplicate").addEventListener("click", duplicateEditorModule);
$("#full-editor-reset").addEventListener("click", resetEditorModule);
$("#editor-module-up").addEventListener("click", () => changeModuleOrder(false, -1));
$("#editor-module-down").addEventListener("click", () => changeModuleOrder(false, 1));
$("#editor-module-remove").addEventListener("click", () => changeModuleOrder(true, 0));
$("#full-editor-catalog-search").addEventListener("input", renderFullCatalog);
$("#full-editor-module-search").addEventListener("input", renderFullModuleList);
$("#full-editor-patch-name").addEventListener("change", (event) => editorChange(() => {
  const value = event.target.value.trim() || "Untitled patch";
  if (new TextEncoder().encode(value).length > 16) throw new Error("Patch names can use up to 16 bytes.");
  fullEditorDraft.patchName = value;
}, "Patch renamed.", { redraw: false, onError: $("#full-editor-status") }));
$("#full-editor-module-name").addEventListener("change", (event) => editorChange(() => {
  const name = event.target.value.trim();
  if (new TextEncoder().encode(name).length > 16) throw new Error("Module names can use up to 16 bytes.");
  fullEditorDraft.names[fullEditorSelected] = name;
}, "Module renamed."));
$("#full-editor-color").addEventListener("change", (event) => editorChange(() => {
  fullEditorDraft.settings[fullEditorSelected].colorId = Number(event.target.value);
}, "Module color updated."));
for (const field of ["#full-editor-page", "#full-editor-position"]) {
  $(field).addEventListener("change", () => editorActions.move(fullEditorSelected,
    Number($("#full-editor-page").value) - 1, Number($("#full-editor-position").value) - 1));
}
for (const field of ["#full-route-direction", "#full-route-other", "#full-route-source-block"]) {
  $(field).addEventListener("change", () => renderClassicRouteChoices());
}
$("#full-add-route").addEventListener("click", addFullEditorRoute);
$("#full-editor-save").addEventListener("click", saveFullEditor);
$("#full-editor-export").addEventListener("click", exportEditorDraft);
$("#insert-module-close").addEventListener("click", () => $("#insert-module-dialog").close());
$("#insert-module-cancel").addEventListener("click", () => $("#insert-module-dialog").close());
$("#insert-module-form").addEventListener("submit", async (event) => { event.preventDefault(); if (pendingModuleInsert) await addCatalogModule(pendingModuleInsert.typeId, pendingModuleInsert.definition, readInsertOptions()); });
$("#editor-hub-close").addEventListener("click", () => $("#editor-hub-dialog").close());
$("#hub-edit-names").addEventListener("click", () => { $("#editor-hub-dialog").close(); openNameEditor(); });
$("#hub-edit-layout").addEventListener("click", () => { $("#editor-hub-dialog").close(); openLayoutEditor(); });
$("#hub-edit-module").addEventListener("click", () => {
  editorModule = currentPatch.modules[Number($("#hub-module-select").value)];
  if (!editorModule) return;
  $("#editor-hub-dialog").close(); openModuleEditor();
});
$("#name-editor-close").addEventListener("click", () => $("#name-editor-dialog").close());
$("#name-editor-form").addEventListener("submit", applyNameEdits);
$("#export-edited-patch").addEventListener("click", exportCurrentPatch);
$("#versions-dialog-close").addEventListener("click", () => elements.versionsDialog.close());
$("#snapshot-form").addEventListener("submit", createSnapshot);
$("#compare-versions").addEventListener("click", compareSelectedRevisions);
$("#metadata-dialog-close").addEventListener("click", () => elements.metadataDialog.close());
$("#metadata-form").addEventListener("submit", saveMetadata);
$("#metadata-import").addEventListener("click", () => $("#metadata-import-input").click());
$("#metadata-import-input").addEventListener("change", () => importMetadataFile($("#metadata-import-input").files?.[0]));
$("#metadata-export").addEventListener("click", () => {
  if (!metadataRecord) return;
  const metadata = collectMetadata();
  downloadJson(sidecarJson(metadataRecord, metadata), `${metadataRecord.fileName.replace(/\.bin$/i, "")}.json`);
});
[$("#new-bank"), $("#empty-new-bank")].forEach((button) => button.addEventListener("click", createBank));
$("#import-bank").addEventListener("click", () => $("#bank-import-input").click());
$("#import-bank-folder").addEventListener("click", () => $("#bank-folder-input").click());
$("#bank-import-input").addEventListener("change", async () => {
  const input = $("#bank-import-input");
  const button = $("#import-bank");
  if (!input.files?.[0]) return;
  button.disabled = true; button.textContent = "Importing…";
  try {
    await importBankZip(input.files[0]);
    button.textContent = "Bank imported ✓";
  } catch (error) {
    window.alert(`The bank could not be imported. ${error.message}`);
    button.textContent = "Import ZIP";
  } finally {
    button.disabled = false; input.value = "";
    setTimeout(() => { button.textContent = "Import ZIP"; }, 1800);
  }
});
$("#bank-folder-input").addEventListener("change", async () => {
  const input = $("#bank-folder-input");
  const button = $("#import-bank-folder");
  if (!input.files?.length) return;
  button.disabled = true; button.textContent = "Importing…";
  try {
    await importBankFolder(input.files);
    button.textContent = "Bank imported ✓";
  } catch (error) {
    window.alert(`The bank could not be imported. ${error.message}`);
    button.textContent = "Import folder";
  } finally {
    button.disabled = false; input.value = "";
    setTimeout(() => { button.textContent = "Import folder"; }, 1800);
  }
});
$("#bank-patch-search").addEventListener("input", renderBankPalette);
$("#bank-name").addEventListener("input", () => {
  if (!activeBank) return;
  activeBank.name = $("#bank-name").value.trim() || "Untitled bank";
  clearTimeout(bankNameTimer);
  $("#bank-save-status").textContent = "Saving…";
  bankNameTimer = setTimeout(() => persistActiveBank("Bank name saved"), 450);
});
$("#export-bank-zip").addEventListener("click", exportBankZip);
$("#export-bank-folder").addEventListener("click", exportBankFolder);
$("#delete-bank").addEventListener("click", async () => {
  if (!activeBank || !window.confirm(`Delete “${activeBank.name}”? Its patches will remain in the local library.`)) return;
  await removeBank(activeBank.id); activeBank = undefined; selectedBankPatchId = undefined; await refreshBanks();
});
refreshLibrary();
refreshBanks();
