import { COLORS } from "./parser.js?v=0.19.9";
import { blockPositions } from "./moduleconfig.js?v=0.19.9";

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(label, action, active = false) {
  const node = element("button", label, active ? "active" : "");
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function field(label, control) {
  const wrapper = element("label", label);
  wrapper.append(control);
  return wrapper;
}

function select(items, selected, onChange) {
  const node = element("select");
  for (const [value, label] of items) {
    const option = element("option", label);
    option.value = value;
    node.append(option);
  }
  node.value = selected;
  node.addEventListener("change", () => onChange(node.value));
  return node;
}

function number(value, min, max, step, onChange) {
  const node = element("input");
  Object.assign(node, { type: "number", value, min, max, step });
  let lastValue = value;
  node.addEventListener("change", () => {
    if (node.value === "" || !node.validity.valid) node.value = lastValue;
    else {
      lastValue = Number(node.value);
      onChange(lastValue);
    }
  });
  return node;
}

export function patchPoints(modules) {
  return modules.flatMap((module, index) => module.blocks.flatMap((block) => {
    if (!["cv_in", "cv_out", "audio_in", "audio_out"].includes(block.type)) return [];
    const [signal, direction] = block.type.split("_");
    return blockPositions(block).filter(Number.isInteger).map((position) => ({
      key: `${index}:${position}:${direction}`, module: index, position, name: block.label || block.name.replaceAll("_", " "),
      parameter: block.isParam ? block.name : null, signal, direction
    }));
  }));
}

export function routeKey(route) {
  return `${route.sourceModule}:${route.sourceBlock}>${route.destinationModule}:${route.destinationBlock}`;
}

function padTools(model, state, actions, { rename = false } = {}) {
  const bar = element("div", undefined, "editor-view-tools");
  bar.append(field("Page", select(model.pages.map((name, index) => [index, `${index + 1} · ${name || `Page ${index + 1}`}`]), state.page,
    (value) => actions.set({ page: Number(value), padModule: null }))));
  if (rename) {
    const input = element("input");
    Object.assign(input, { value: model.pages[state.page], maxLength: 16, placeholder: `Page ${state.page + 1}` });
    input.addEventListener("change", () => actions.namePage(state.page, input.value));
    const remove = button("Remove last page", actions.removePage);
    remove.disabled = model.pages.length <= 1 || model.modules.some((module) => !module.panel && module.page === model.pages.length - 1);
    const add = button("Add page", actions.addPage);
    add.disabled = model.pages.length >= 64;
    bar.append(field("Page name", input), add, remove);
  }
  return bar;
}

function pads(model, state, actions) {
  const grid = element("div", undefined, "editor-pad-grid");
  const occupants = Array.from({ length: 40 }, () => []);
  model.modules.forEach((module, index) => {
    if (module.panel || module.page !== state.page) return;
    for (let cell = module.position; cell < Math.min(40, module.position + module.footprint); cell += 1) {
      occupants[cell]?.push({ module, index });
    }
  });
  occupants.forEach((items, cell) => {
    const first = items.find(({ module }) => module.position === cell) || items[0];
    const tile = button(first?.module.name || String(cell + 1), () => {
      if (state.padModule !== null && state.padModule !== first?.index) actions.move(state.padModule, state.page, cell);
      else if (first) actions.set({ padModule: state.padModule === first.index ? null : first.index });
    }, Boolean(first && first.index === state.padModule));
    tile.title = `Pad ${cell + 1}${items.length ? ` · ${items.map(({ module }) => module.name).join(", ")}` : ""}`;
    tile.setAttribute("aria-label", tile.title);
    if (first) {
      tile.classList.add("occupied");
      tile.style.setProperty("--module-color", COLORS[first.module.colorId]?.[1] || "#777");
      tile.draggable = true;
      tile.addEventListener("dragstart", (event) => {
        event.dataTransfer.setData("application/x-zoia-module", JSON.stringify([first.index, cell - first.module.position]));
        event.dataTransfer.effectAllowed = "move";
      });
      tile.addEventListener("dblclick", () => actions.focus(first.index));
    }
    tile.addEventListener("dragover", (event) => {
      if (event.dataTransfer.types.includes("application/x-zoia-module")) event.preventDefault();
    });
    tile.addEventListener("drop", (event) => {
      const payload = event.dataTransfer.getData("application/x-zoia-module");
      if (!payload) return;
      event.preventDefault();
      const [index, offset] = JSON.parse(payload);
      actions.move(index, state.page, cell - offset);
    });
    grid.append(tile);
  });
  const hint = state.padModule === null ? "Select a module, then select a destination pad. You can also drag it."
    : `Moving ${model.modules[state.padModule]?.name}. Select a destination pad or select the module again to cancel.`;
  return [padTools(model, state, actions, { rename: true }), element("p", hint, "editor-view-hint"), grid];
}

function chooseBlockItem(title, items, choose) {
  const dialog = element("dialog", undefined, "edit-review editor-block-choices");
  dialog.setAttribute("aria-label", title);
  const list = element("div", undefined, "editor-block-choice-list");
  for (const [value, label] of items) {
    list.append(button(label, () => {
      dialog.close();
      choose(value);
    }));
  }
  dialog.append(element("h2", title), list, button("Cancel", () => dialog.close()));
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  document.body.append(dialog);
  dialog.showModal();
}

function cableEndpoints(route) {
  return {
    source: `${route.sourceModule}:${route.sourceBlock}:out`,
    target: `${route.destinationModule}:${route.destinationBlock}:in`
  };
}

function blockDiagram(model, state, actions) {
  const points = model.points.filter((point) => state.blockSignal === "all" || point.signal === state.blockSignal);
  const bar = element("div", undefined, "editor-view-tools");
  const reset = { source: "", target: "", routeIndex: null };
  const mode = button("Connections", () => actions.set({ ...reset, blockConnections: !state.blockConnections }), state.blockConnections);
  mode.setAttribute("aria-pressed", String(state.blockConnections));
  mode.dataset.blockFocus = "mode";
  const filter = select([["all", "All signals"], ["audio", "Audio only"], ["cv", "Modulation only"]], state.blockSignal,
    (blockSignal) => actions.set({ ...reset, blockSignal }));
  filter.dataset.blockFocus = "filter";
  bar.append(mode, field("Signal", filter));

  const controls = state.blockConnections ? [selection(model, state, actions, points)] : [];
  const hint = state.blockConnections ? "Choose jacks above or click a module. Click a cable to edit it."
    : "Click a cable to edit it. Click a module to open Classic.";
  const header = [bar, ...controls, element("p", hint, "editor-view-hint")];
  const matches = model.routes.filter((route) => state.blockSignal === "all" || route.signal === state.blockSignal);
  const members = state.blockSignal === "all" ? model.modules.map((_, index) => index)
    : [...new Set(matches.flatMap((route) => [route.sourceModule, route.destinationModule]))].sort((a, b) => a - b);
  if (!members.length) return [...header, element("p", "No modules match this signal filter.", "editor-view-hint")];

  const choosePoint = (point) => {
    const output = point.direction === "out";
    const opposite = points.find(({ key }) => key === state[output ? "target" : "source"]);
    const compatible = opposite?.signal === point.signal;
    actions.set({
      source: output ? point.key : compatible ? opposite.key : "",
      target: !output ? point.key : compatible ? opposite.key : "",
      routeIndex: null
    });
    document.querySelector(`#editor-alternate [data-block-focus="${output ? "output" : "input"}"]`)?.focus({ preventScroll: true });
  };
  const chooseModule = (index) => {
    if (!state.blockConnections) {
      actions.focus(index);
      return;
    }
    const source = points.find(({ key }) => key === state.source);
    const choices = points.filter((point) => point.module === index &&
      (point.direction === "out" || !source || point.signal === source.signal));
    if (choices.length) chooseBlockItem(`Jacks for ${model.modules[index].name}`, choices.map((point) =>
      [point, `${point.direction === "out" ? "Output" : "Input"} · ${point.name}`]), choosePoint);
  };

  const columns = Math.min(4, members.length);
  const width = columns * 208;
  const height = Math.ceil(members.length / columns) * 100;
  const coordinates = new Map();
  const nodes = members.map((index, cell) => {
    const x = 26 + (cell % columns) * 208;
    const y = 23 + Math.floor(cell / columns) * 100;
    coordinates.set(index, [x, y]);
    const module = model.modules[index];
    const node = button(module.name, () => chooseModule(index));
    node.className = "editor-block-node";
    node.title = `${index + 1} · ${module.type}`;
    node.style.left = `${x}px`;
    node.style.top = `${y}px`;
    node.style.setProperty("--module-color", COLORS[module.colorId]?.[1] || "#777");
    if (state.blockConnections) node.setAttribute("aria-haspopup", "dialog");
    return node;
  });
  const scroll = element("div", undefined, "editor-diagram-scroll");
  const canvas = element("div", undefined, "editor-diagram");
  Object.assign(canvas.style, { width: `${width}px`, height: `${height}px` });
  const ns = "http://www.w3.org/2000/svg";
  const wires = document.createElementNS(ns, "svg");
  wires.setAttribute("width", width);
  wires.setAttribute("height", height);
  const defs = document.createElementNS(ns, "defs");
  for (const signal of ["audio", "cv", "unknown"]) {
    const marker = document.createElementNS(ns, "marker");
    marker.setAttribute("id", `block-arrow-${signal}`);
    marker.setAttribute("viewBox", "0 0 8 8");
    marker.setAttribute("markerWidth", "8");
    marker.setAttribute("markerHeight", "8");
    marker.setAttribute("markerUnits", "userSpaceOnUse");
    marker.setAttribute("orient", "auto");
    marker.setAttribute("refX", "8");
    marker.setAttribute("refY", "4");
    marker.setAttribute("class", `editor-arrow signal-${signal}`);
    const head = document.createElementNS(ns, "path");
    head.setAttribute("d", "M 0 0 L 8 4 L 0 8 z");
    marker.append(head);
    defs.append(marker);
  }
  wires.append(defs);
  const groups = new Map();
  for (const route of matches) {
    if (!coordinates.has(route.sourceModule) || !coordinates.has(route.destinationModule)) continue;
    const key = `${route.sourceModule}:${route.destinationModule}:${route.signal}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(route);
  }
  const pickCable = (route) => {
    actions.set({ ...cableEndpoints(route), blockConnections: true, routeIndex: route.index });
    document.querySelector('#editor-alternate [data-block-focus="strength"]')?.focus({ preventScroll: true });
  };

  for (const routes of groups.values()) {
    const { sourceModule, destinationModule, signal } = routes[0];
    const [sx, sy] = coordinates.get(sourceModule);
    const [tx, ty] = coordinates.get(destinationModule);
    const arc = signal === "cv" ? 72 : 52;
    const path = sourceModule === destinationModule
      ? `M ${sx + 152} ${sy + 15} c 35 -26 35 ${arc} -40 48 l -60 -10`
      : `M ${sx + 152} ${sy + 18} C ${sx + 198} ${sy + arc}, ${tx - 46} ${ty + arc}, ${tx} ${ty + 18}`;
    const group = document.createElementNS(ns, "g");
    const wire = document.createElementNS(ns, "path");
    const selected = state.blockConnections && routes.some((route) => {
      const { source, target } = cableEndpoints(route);
      return state.source === source && state.target === target;
    });
    wire.setAttribute("d", path);
    wire.setAttribute("marker-end", `url(#block-arrow-${signal})`);
    wire.setAttribute("class", `editor-wire signal-${signal}${selected ? " selected" : ""}`);
    group.append(wire);

    if (signal !== "unknown") {
      const hit = document.createElementNS(ns, "path");
      hit.setAttribute("d", path);
      hit.setAttribute("class", "editor-wire-hit");
      group.append(hit);
      const name = `${model.modules[sourceModule].name} → ${model.modules[destinationModule].name}`;
      const label = `${name} · ${routes.length} ${signal.toUpperCase()} ${routes.length === 1 ? "cable" : "cables"}`;
      group.setAttribute("class", "editor-cable");
      group.setAttribute("role", "button");
      group.setAttribute("tabindex", "0");
      group.setAttribute("aria-label", label);
      if (routes.length > 1) group.setAttribute("aria-haspopup", "dialog");
      const title = document.createElementNS(ns, "title");
      title.textContent = label;
      group.prepend(title);
      const activate = () => {
        if (routes.length === 1) pickCable(routes[0]);
        else chooseBlockItem("Choose cable", routes.map((route) => [route,
          `${route.sourceLabel} → ${route.targetLabel} · ${route.strengthRaw / 100}%`]), pickCable);
      };
      group.addEventListener("click", activate);
      group.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        activate();
      });
    }
    wires.append(group);
  }
  canvas.append(wires, ...nodes);
  scroll.append(canvas);
  return [...header, scroll];
}

function jackLabel(model, point) {
  return `${point.module + 1} · ${model.modules[point.module].name} / ${point.name}`;
}

function rack(model, state, actions) {
  const cards = element("div", undefined, "editor-rack");
  const groups = new Map();
  for (const point of model.points) {
    if (!groups.has(point.module)) groups.set(point.module, []);
    groups.get(point.module).push(point);
  }
  model.modules.forEach((module, index) => {
    if (module.panel ? state.page !== 0 : module.page !== state.page) return;
    const card = element("article", undefined, "editor-rack-module");
    card.style.setProperty("--module-color", COLORS[module.colorId]?.[1] || "#777");
    card.append(button(`${index + 1} · ${module.name}`, () => actions.focus(index)));
    const ports = element("div", undefined, "editor-rack-jacks");
    for (const point of groups.get(index) || []) {
      const line = element("div", undefined, "editor-rack-jack");
      const active = point.key === state.source || point.key === state.target;
      const jack = button(`${point.direction === "in" ? "→" : "←"} ${point.name}`, () => actions.jack(point), active);
      jack.classList.add(`signal-${point.signal}`);
      jack.setAttribute("aria-pressed", String(active));
      jack.title = `${point.signal.toUpperCase()} ${point.direction === "in" ? "input" : "output"}`;
      line.append(jack);
      if (point.parameter && module.parameters[point.parameter] !== undefined) {
        const control = number(module.parameters[point.parameter], 0, 65535, 1,
          (value) => actions.parameter(index, point.parameter, value));
        control.setAttribute("aria-label", `${jackLabel(model, point)} base value`);
        line.append(control);
      }
      ports.append(line);
    }
    if (!ports.childElementCount) ports.append(element("p", "No known patch points."));
    card.append(ports);
    cards.append(card);
  });
  if (!cards.childElementCount) cards.append(element("p", "This page is empty."));
  return [padTools(model, state, actions), selection(model, state, actions), cards];
}

function selection(model, state, actions, points = model.points) {
  const bar = element("div", undefined, "editor-view-tools editor-route-tools");
  const sourceItems = points.filter((point) => point.direction === "out");
  const source = sourceItems.find((point) => point.key === state.source);
  const targetItems = points.filter((point) => point.direction === "in" && (!source || point.signal === source.signal));
  const target = targetItems.find((point) => point.key === state.target);
  const compatible = Boolean(source && target);
  const matches = compatible ? model.routes.filter((item) => {
    const pair = cableEndpoints(item);
    return pair.source === source.key && pair.target === target.key;
  }) : [];
  const route = matches.find((item) => item.index === state.routeIndex) || matches[0];

  const output = select([["", "Choose output"], ...sourceItems.map((point) => [point.key, jackLabel(model, point)])],
    source?.key || "", (value) => {
      const nextSource = sourceItems.find((point) => point.key === value);
      actions.set({ source: value, target: !nextSource || nextSource.signal === target?.signal ? state.target : "", routeIndex: null });
    });
  const input = select([["", "Choose input"], ...targetItems.map((point) => [point.key, jackLabel(model, point)])],
    target?.key || "", (targetKey) => actions.set({ target: targetKey, routeIndex: null }));
  const strength = number(route ? route.strengthRaw / 100 : state.strength, -200, 200, 0.01, (value) => {
    if (route) {
      route.strengthRaw = Math.round(value * 100);
      actions.strength(route.index, value, { redraw: false });
    } else actions.set({ strength: value }, false);
  });
  const toggle = button(route ? "Disconnect" : "Connect", () => route ? actions.removeRoute(route.index) : actions.connect(source, target, state.strength));
  toggle.disabled = !compatible;
  for (const [control, id] of [[output, "output"], [input, "input"], [strength, "strength"], [toggle, "toggle"]]) control.dataset.blockFocus = id;
  bar.append(field("From", output), field("To", input), field("Strength (%)", strength), toggle);
  return bar;
}

function matrix(model, state, actions) {
  const bar = element("div", undefined, "editor-view-tools");
  const signal = select([["cv", "CV"], ["audio", "Audio"]], state.matrixSignal,
    (matrixSignal) => actions.set({ matrixSignal, matrixRow: 0, matrixColumn: 0 }));
  const query = element("input");
  Object.assign(query, { type: "search", placeholder: "Module or jack", value: state.matrixQuery });
  query.addEventListener("change", () => actions.set({ matrixQuery: query.value, matrixColumn: 0 }));
  const outputs = model.points.filter((point) => point.direction === "out" && point.signal === state.matrixSignal);
  const inputs = model.points.filter((point) => point.direction === "in" && point.signal === state.matrixSignal &&
    jackLabel(model, point).toLowerCase().includes(state.matrixQuery.toLowerCase()));
  const rows = outputs.slice(state.matrixRow, state.matrixRow + 16);
  const columns = inputs.slice(state.matrixColumn, state.matrixColumn + 8);
  const paging = (key, count, size, label) => {
    const offset = state[key];
    const wrap = element("div", undefined, "editor-matrix-paging");
    const prev = button("←", () => actions.set({ [key]: Math.max(0, offset - size) }));
    const next = button("→", () => actions.set({ [key]: offset + size }));
    prev.setAttribute("aria-label", `Previous ${label}`);
    next.setAttribute("aria-label", `Next ${label}`);
    prev.disabled = offset === 0;
    next.disabled = offset + size >= count;
    wrap.append(prev, element("span", `${label} ${count ? offset + 1 : 0}–${Math.min(offset + size, count)} of ${count}`), next);
    return wrap;
  };
  bar.append(field("Signal", signal), field("Filter destinations", query),
    paging("matrixRow", outputs.length, 16, "outputs"), paging("matrixColumn", inputs.length, 8, "inputs"));
  if (!rows.length || !columns.length) return [bar, element("p", "No matching inputs or outputs.", "editor-view-hint")];
  const wrap = element("div", undefined, "editor-table-scroll");
  const table = element("table", undefined, "editor-route-table editor-matrix");
  const head = table.createTHead().insertRow();
  head.append(element("th", "Output ↓ / Input →"));
  for (const target of columns) {
    const heading = element("th", jackLabel(model, target));
    heading.scope = "col";
    head.append(heading);
  }
  const body = table.createTBody();
  const routeByKey = new Map(model.routes.map((route) => [routeKey(route), route]));
  for (const source of rows) {
    const line = body.insertRow();
    const heading = element("th", jackLabel(model, source));
    heading.scope = "row";
    line.append(heading);
    for (const target of columns) {
      const route = routeByKey.get(`${source.module}:${source.position}>${target.module}:${target.position}`);
      const cell = button(route ? `${route.strengthRaw / 100}%` : "+", () => {
        actions.set({ source: source.key, target: target.key }, false);
        if (route) actions.render();
        else actions.connect(source, target, state.strength);
      }, state.source === source.key && state.target === target.key);
      cell.setAttribute("aria-label", `${route ? "Select route" : "Connect"} ${jackLabel(model, source)} to ${jackLabel(model, target)}`);
      line.insertCell().append(cell);
    }
  }
  wrap.append(table);
  return [bar, wrap];
}

function tracker(model, actions) {
  const wrap = element("div", undefined, "editor-table-scroll");
  const table = element("table", undefined, "editor-route-table");
  const heading = table.createTHead().insertRow();
  for (const label of ["Source", "Destination", "Signal", "Strength (%)", ""]) {
    const column = element("th", label);
    column.scope = "col";
    heading.append(column);
  }
  const body = table.createTBody();
  for (const route of model.routes) {
    const row = body.insertRow();
    for (const name of [route.sourceLabel, route.targetLabel, route.signal.toUpperCase()]) row.insertCell().textContent = name;
    const strength = number(route.strengthRaw / 100, -200, 200, 0.01, (value) => actions.strength(route.index, value));
    strength.setAttribute("aria-label", `Strength for ${route.sourceLabel} to ${route.targetLabel}`);
    row.insertCell().append(strength);
    row.insertCell().append(button("Remove", () => actions.removeRoute(route.index)));
  }
  wrap.append(table);
  return model.routes.length ? wrap : element("p", "This patch has no connections.", "editor-view-hint");
}

export function renderEditorView(container, model, state, actions) {
  if (state.view === "pads") container.replaceChildren(...pads(model, state, actions));
  if (state.view === "block") {
    const old = container.querySelector(".editor-diagram-scroll");
    const scrollPosition = old?.dataset.signal === state.blockSignal ? [old.scrollLeft, old.scrollTop] : null;
    const focus = container.contains(document.activeElement) ? document.activeElement.dataset.blockFocus : null;
    container.replaceChildren(...blockDiagram(model, state, actions));
    const scroll = container.querySelector(".editor-diagram-scroll");
    if (scroll && scrollPosition) scroll.scrollTo(...scrollPosition);
    if (scroll) scroll.dataset.signal = state.blockSignal;
    if (focus) container.querySelector(`[data-block-focus="${focus}"]`)?.focus({ preventScroll: true });
  }
  if (state.view === "rack") container.replaceChildren(...rack(model, state, actions));
  if (state.view === "routing") {
    const nav = element("nav", undefined, "editor-view-tools");
    nav.setAttribute("aria-label", "Routing views");
    for (const name of ["Matrix", "Tracker"]) {
      const tab = button(name, () => actions.set({ routing: name }), name === state.routing);
      tab.setAttribute("aria-pressed", String(name === state.routing));
      nav.append(tab);
    }
    container.replaceChildren(nav, selection(model, state, actions),
      ...(state.routing === "Matrix" ? matrix(model, state, actions) : [tracker(model, actions)]));
  }
}
