import SwiftUI

private enum EditTarget {
    case module(Int), wires([Int]), connect(String, String), rename
}

// Freeze the form's selection and input together, even during sheet dismissal.
private struct EditSheet: Identifiable {
    let id = UUID()
    let image: DraftImage
    let target: EditTarget
}

struct PatchEditor: View {
    let source: SavedPatch
    let save: (DraftImage) throws -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var draft: PatchDraft?
    @State private var mode = "Block"
    @State private var sheet: EditSheet?
    @State private var baseline: DraftImage?
    @State private var tool: EditorTool?
    @State private var catalog: [CatalogItem] = []
    @State private var focus = 0
    @State private var filter = ""
    @State private var applying = false
    @Environment(\.horizontalSizeClass) private var sizeClass

    private func submit(_ change: PatchChange) {
        guard let image = draft?.current, !applying else { return }
        applying = true
        Task {
            defer { applying = false }
            do {
                let next = try await PatchDecoder.shared.transaction(image.data, change)
                draft?.commit(next)
                if change.op == "reorder", let dest = change.raw { focus = dest }
            } catch { self.error = error.localizedDescription }
        }
    }
    private func open(_ target: EditTarget) {
        if let image = draft?.current { sheet = EditSheet(image: image, target: target) }
    }
    @State private var confirming = false
    @State private var error: String?
    private var dirty: Bool { draft.map { $0.current.data != source.original } ?? false }

    private func classic(_ image: DraftImage) -> some View {
        GeometryReader { area in
        let wide = area.size.width >= 760
        HStack(spacing: 2) {
            if sizeClass != .compact {
                ModuleCatalog(catalog: catalog) { tool = .insert($0) }
                    .frame(width: max(175, area.size.width * 0.24)).disabled(!image.editable)
            }
            VStack(alignment: .leading, spacing: 0) {
                paneTitle("Modules · \(image.nodes.count)")
                TextField("Find in this patch…", text: $filter).textFieldStyle(.roundedBorder).padding(8)
                Divider()
                List(image.details.modules.filter {
                    filter.isEmpty || ($0.type + " " + $0.name).localizedStandardContains(filter)
                }) { m in
                    HStack {
                        Button {
                            if wide { focus = m.id } else { open(.module(m.id)) }
                        } label: {
                            HStack {
                                RoundedRectangle(cornerRadius: 3).fill(PatchPalette.color(m.color)).frame(width: 9, height: 32)
                                Text("#\(m.id + 1)").monospacedDigit().foregroundStyle(.secondary)
                                VStack(alignment: .leading) {
                                    Text(m.displayName).bold()
                                    Text(image.details.pageTitle(m.page)).font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                            }.contentShape(Rectangle())
                        }.buttonStyle(.plain)
                        Menu {
                            Button("Edit module") { open(.module(m.id)) }
                            Button("Options and defaults") { tool = .options(m.id) }
                                .disabled(image.configurations[m.id] == nil)
                            Button("Move up") { submit(PatchChange(op: "reorder", row: m.id, raw: m.id - 1)) }.disabled(m.id == 0)
                            Button("Move down") { submit(PatchChange(op: "reorder", row: m.id, raw: m.id + 1)) }
                                .disabled(m.id == image.nodes.count - 1)
                            Button("Duplicate") { submit(PatchChange(op: "duplicate", row: m.id)) }
                        } label: { Image(systemName: "ellipsis.circle").frame(width: 44, height: 44) }.disabled(!image.editable)
                    }
                    .listRowInsets(EdgeInsets(top: 2, leading: 7, bottom: 2, trailing: 3))
                    .listRowBackground(wide && focus == m.id ? Color.accentColor.opacity(0.17) : Color.clear)
                }.listStyle(.plain)
            }.background(.background).overlay(Rectangle().stroke(.separator))
                .frame(width: wide ? area.size.width * 0.27 : nil)
            if wide {
                if image.details.modules.indices.contains(focus) {
                    ClassicInspector(image: image, index: focus, edit: { open(.module(focus)) },
                                     options: { tool = .options(focus) }, wire: { open(.wires([$0])) },
                                     submit: submit)
                } else {
                    ContentUnavailableView("Add a module", systemImage: "square.stack.3d.up",
                                           description: Text("Choose a type from the catalog or copy a module from your library."))
                }
            }
        }.padding(8).background(Color(uiColor: .systemGroupedBackground))
        }
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                if let image = draft?.current {
                    HStack {
                        Picker("View", selection: $mode) {
                            ForEach(["Classic", "Block", "Rack", "Pads", "Matrix", "Tracker"], id: \.self) { Text($0) }
                        }.pickerStyle(.segmented).frame(maxWidth: 550)
                        Spacer()
                        Menu {
                            Button("Module catalog") { tool = .catalog }
                            Button("Copy from library") { tool = .library }
                        } label: { Label("Module", systemImage: "plus") }.disabled(!image.editable)
                        Button("Cable", systemImage: "plus") { open(.connect("", "")) }
                            .disabled(!image.editable)
                    }.padding(12)
                    Divider()
                    if !image.editable {
                        Text("Read only · This patch cannot be re-encoded byte for byte.").font(.callout).padding()
                    }
                    switch mode {
                    case "Pads":
                        PadEditor(image: image, edit: { open(.module($0)) }, move: { row, page, position in
                            let m = image.details.modules[row]
                            submit(PatchChange(op: "module", row: row, name: m.name, color: m.color, knobs: [:],
                                               page: page, position: position))
                        }, pages: { tool = .pages })
                    case "Rack":
                        RackEditor(image: image, edit: { open(.module($0)) }, wire: { open(.wires([$0])) },
                                   submit: submit, connect: { open(.connect($0, $1)) })
                    case "Matrix":
                        RoutingMatrix(image: image, connect: { open(.connect($0, $1)) }, edit: { open(.wires($0)) })
                    case "Block":
                        BlockCanvas(image: image, selectModule: { open(.module($0)) },
                                    selectLink: { open(.wires($0)) })
                    case "Classic":
                        classic(image)
                    default:
                        List(image.cables.indices, id: \.self) { row in
                            let wire = image.cables[row]
                            Button { open(.wires([row])) } label: {
                                HStack {
                                    VStack(alignment: .leading) {
                                        Text(image.endpoint(wire.source))
                                        Text("→ " + image.endpoint(wire.target)).foregroundStyle(.secondary)
                                    }
                                    Spacer()
                                    Text(wire.gain).monospacedDigit()
                                }
                            }.foregroundStyle(.primary)
                        }.listStyle(.plain)
                    }
                    Divider()
                    HStack {
                        Text("\(image.details.modules.count) modules · \(image.cables.count) cables")
                        Spacer()
                        Text(dirty ? "Unsaved changes" : "Original")
                    }.font(.caption).foregroundStyle(.secondary).padding(12)
                } else { ProgressView("Opening patch…") }
            }
            .navigationTitle(draft?.current.details.name ?? source.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close") { if dirty { confirming = true } else { dismiss() } }
                        .confirmationDialog("Discard unsaved edits?", isPresented: $confirming) {
                            Button("Discard edits", role: .destructive) { dismiss() }
                        }
                }
                ToolbarItemGroup(placement: .primaryAction) {
                    Menu {
                        Button("Rename patch") { open(.rename) }.disabled(draft?.current.editable != true)
                        Button("Pages") { tool = .pages }.disabled(draft?.current.editable != true)
                        Button("Review changes") { tool = .review }
                    } label: { Image(systemName: "ellipsis.circle") }.accessibilityLabel("Patch actions")
                    Button("Undo", systemImage: "arrow.uturn.backward") { draft?.undo() }
                        .keyboardShortcut("z").disabled(draft?.past.isEmpty != false)
                    Button("Redo", systemImage: "arrow.uturn.forward") { draft?.redo() }
                        .keyboardShortcut("z", modifiers: [.command, .shift]).disabled(draft?.future.isEmpty != false)
                    Button("Save Copy") {
                        guard let image = draft?.current else { return }
                        do { try save(image); dismiss() } catch { self.error = error.localizedDescription }
                    }.disabled(!dirty)
                }
            }
            .onChange(of: draft?.current.nodes.count) { old, new in
                if let new, let old, new > old { focus = new - 1 }
                if let new, focus >= new { focus = max(0, new - 1) }
            }
            .disabled(applying)
            .sheet(item: $tool) { selection in
                if let image = draft?.current, let baseline {
                    ToolSheet(tool: selection, catalog: catalog, original: baseline, image: image) { next in
                        if case .review = selection { draft = PatchDraft(baseline) }
                        else { draft?.commit(next) }
                        tool = nil
                    }
                }
            }
            .sheet(item: $sheet) { form in
                ChangeForm(image: form.image, selection: form.target, catalog: catalog) { next in
                    draft?.commit(next)
                    sheet = nil
                }
            }
            .task {
                guard draft == nil else { return }
                do {
                    catalog = try await PatchDecoder.shared.catalog()
                    let initial = try await PatchDecoder.shared.transaction(source.original)
                    baseline = initial
                    draft = PatchDraft(initial)
                    if initial.nodes.isEmpty { mode = "Classic" }
                    #if DEBUG
                    if CommandLine.arguments.contains("--parser-smoke-test") && source.details.name == "Stereo Pulse" {
                        if CommandLine.arguments.contains("--insert-form"), let item = catalog.first(where: { $0.id == "zoib:4" }) {
                            tool = .insert(item)
                        }
                        if let view = CommandLine.arguments.last, ["Classic", "Pads", "Matrix", "Rack"].contains(view) { mode = view }
                        if CommandLine.arguments.contains("--module-form"), draft?.current.details.modules.count == 4 {
                            open(.module(1))
                        }
                        if CommandLine.arguments.contains("--wire-form"), draft?.current.cables.count == 5 {
                            open(.wires([0, 1]))
                        }
                    }
                    #endif
                }
                catch { self.error = error.localizedDescription }
            }
            .alert("Patch editor", isPresented: Binding(get: { error != nil }, set: { _ in error = nil })) {
                Button("OK") { if draft == nil { dismiss() } }
            } message: { Text(error ?? "") }
        }
    }
}

private struct ChangeForm: View {
    let image: DraftImage
    let selection: EditTarget
    let catalog: [CatalogItem]
    let commit: (DraftImage) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var color = "Blue"
    @State private var settings: [Int]?
    @State private var knobs: [String: Int] = [:]
    @State private var stars: [String: Int] = [:]
    @State private var page = 0
    @State private var position = 0
    @State private var deleting = false
    @State private var row = 0
    @State private var gain = 10000
    @State private var extended = false
    private func loadGain(_ row: Int) {
        gain = image.cables[row].strengthRaw
        extended = !(0...11200).contains(gain)
    }
    @State private var source = ""
    @State private var target = ""
    @State private var busy = false
    @State private var error: String?
    private let colors = moduleColors

    private var change: PatchChange {
        switch selection {
        case .module(let i):
            let placed = !image.details.modules[i].positions.isEmpty
            return PatchChange(op: "module", row: i, name: name, color: color, knobs: knobs,
                               page: placed ? page : nil, position: placed ? position : nil, stars: stars, values: settings)
        case .rename: return PatchChange(op: "rename", name: name)
        case .wires: return PatchChange(op: "gain", row: row, raw: gain, extended: extended)
        case .connect: return PatchChange(op: "connect", source: source, target: target, raw: gain, extended: extended)
        }
    }

    private func apply(_ edit: PatchChange) {
        busy = true
        Task {
            defer { busy = false }
            do { commit(try await PatchDecoder.shared.transaction(image.data, edit)) }
            catch { self.error = error.localizedDescription }
        }
    }

    var body: some View {
        NavigationStack {
            Form {
                switch selection {
                case .rename:
                    TextField("Patch name", text: $name)
                case .module(let index):
                    moduleForm(index)
                case .connect:
                    portPicker("Output", ports: image.ports.filter { $0.kind.hasSuffix("_out") }, key: $source)
                    portPicker("Input", ports: matchingInputs, key: $target)
                    strength
                case .wires(let rows):
                    if rows.count > 1 {
                        Picker("Cable", selection: $row) {
                            ForEach(rows, id: \.self) { r in
                                Text("#\(r + 1) · \(image.cables[r].source.jackName) → \(image.cables[r].target.jackName)").tag(r)
                            }
                        }
                    }
                    let wire = image.cables[row]
                    LabeledContent("From", value: image.endpoint(wire.source))
                    LabeledContent("To", value: image.endpoint(wire.target))
                    strength
                    Button("Remove cable", role: .destructive) { apply(PatchChange(op: "disconnect", row: row)) }
                }
            }.disabled(busy || !image.editable)
            .navigationTitle(title).navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(busy) }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Apply") { apply(change) }
                        .disabled(!image.editable || busy || (change.op == "connect" && (source.isEmpty || target.isEmpty)))
                }
            }
            .interactiveDismissDisabled(busy)
            .onAppear {
                switch selection {
                case .module(let i):
                    name = image.details.modules[i].name
                    color = image.details.modules[i].color
                    page = image.details.modules[i].page
                    position = image.details.modules[i].positions.first ?? 0
                case .rename: name = image.details.name
                case .wires(let rows):
                    row = rows[0]
                    loadGain(row)
                case .connect(let output, let input): source = output; target = input
                }
            }
            .onChange(of: row) { _, value in loadGain(value) }
            .onChange(of: source) { _, _ in if !matchingInputs.contains(where: { $0.key == target }) { target = "" } }
            .alert("Couldn’t apply edit", isPresented: Binding(get: { error != nil }, set: { _ in error = nil })) {
                Button("OK") {}
            } message: { Text(error ?? "") }
        }
    }

    private var title: String {
        switch selection {
        case .module(let i): return image.details.modules[i].type
        case .rename: return "Rename patch"
        case .connect: return "Add cable"
        case .wires: return "Edit cable"
        }
    }

    private var matchingInputs: [DraftImage.Port] {
        guard let output = image.ports.first(where: { $0.key == source }) else { return [] }
        return image.ports.filter { $0.kind == output.kind.replacingOccurrences(of: "_out", with: "_in") }
    }

    private func portPicker(_ label: String, ports: [DraftImage.Port], key: Binding<String>) -> some View {
        Picker(label, selection: key) {
            Text("Choose…").tag("")
            ForEach(ports, id: \.key) { port in
                Text("#\(port.module + 1) \(image.details.modules[port.module].displayName) · \(port.label)").tag(port.key)
            }
        }
    }

    private var strength: some View {
        Section("Strength") {
            let minRaw = extended ? -20000 : 0
            let maxRaw = extended ? 20000 : 11200
            Picker("Range", selection: $extended) {
                Text("2.3 · 0 to 112%").tag(false)
                Text("Patchwork · ±200%").tag(true)
            }.pickerStyle(.segmented)
            .onChange(of: extended) { _, wide in
                if !wide { gain = min(11200, max(0, gain)) }
            }
            Stepper(String(format: "%.2f%%", Double(gain) / 100), value: $gain, in: minRaw...maxRaw)
            Slider(value: Binding(get: { Double(gain) }, set: { gain = Int($0.rounded()) }),
                   in: Double(minRaw)...Double(maxRaw), step: 1)
        }
    }

    @ViewBuilder private func moduleForm(_ index: Int) -> some View {
        let module = image.details.modules[index]
        Section("Module") {
            TextField("Module name", text: $name)
            Picker("Color", selection: $color) {
                ForEach(colors, id: \.self) { value in
                    Label(value, systemImage: "circle.fill").tint(PatchPalette.color(value))
                }
            }
            if !module.positions.isEmpty {
                Stepper("Page \(page + 1) · \(image.details.pageTitle(page))", value: $page, in: 0...63)
                Stepper("First pad · Row \(position / 8 + 1), column \(position % 8 + 1)",
                        value: $position, in: 0...39)
            }
        }
        if let config = image.configurations[index], let item = catalog.first(where: { $0.id == config.id }) {
            ModuleOptions(item: item, initial: config.values, row: index, apply: apply, settings: $settings)
        }
        Section("Parameters") {
            let controls = image.knobs.filter { $0.module == index }
            if controls.isEmpty { Text("No editable parameters.").foregroundStyle(.secondary) }
            ForEach(controls, id: \.index) { knob in
                let key = String(knob.index)
                let raw = Binding<Int>(get: { knobs[key] ?? knob.raw }, set: { knobs[key] = $0 })
                VStack {
                    Stepper(value: raw, in: 0...65535) {
                        LabeledContent(knob.label, value: String(format: "%.5f", Double(raw.wrappedValue) / 65535))
                    }
                    Slider(value: Binding(get: { Double(raw.wrappedValue) },
                                          set: { raw.wrappedValue = Int($0.rounded()) }), in: 0...65535, step: 1)
                    if let jack = knob.jack, (0...127).contains(jack) {
                        starControl(index, jack)
                    }
                }
            }
        }
        Section {
            Button("Duplicate module") { apply(PatchChange(op: "duplicate", row: index)) }
            Button("Delete module", role: .destructive) { deleting = true }
                .confirmationDialog("Delete this module and its cables and stars?", isPresented: $deleting) {
                    Button("Delete module", role: .destructive) { apply(PatchChange(op: "delete", row: index)) }
                }
        } footer: {
            Text("These actions use the last applied settings. Duplicates get free pads and independent CCs. Cables stay with the original.")
        }
    }

    private func starControl(_ module: Int, _ jack: Int) -> some View {
        let original = image.details.routing?.stars ?? []
        let record = original.last { $0.point.module == module && $0.point.jack == jack }
        let key = String(jack)
        let value = stars[key] ?? record.map { $0.cc ?? -1 } ?? -2
        let used = Set(original.compactMap(\.cc) + Array(stars.values))
        return HStack {
            Toggle("Star", isOn: Binding(get: { value != -2 }, set: { checked in
                stars[key] = checked ? ((0...127).first { !used.contains($0) } ?? -1) : -2
            })).fixedSize()
            Spacer()
            if value != -2 {
                Stepper(value < 0 ? "Unassigned" : "CC \(value)",
                        value: Binding(get: { value }, set: { stars[key] = $0 }), in: -1...127)
            }
        }
    }
}
