import SwiftUI

struct CatalogItem: Identifiable, Decodable, Sendable {
    struct Option: Decodable, Sendable { let label: String; let choices: [String] }
    let id, category, name, summary: String
    let defaults: [Int]
    let options: [Option]
    let cpu: Double
}

extension PatchDecoder {
    func catalog() throws -> [CatalogItem] {
        try JSONDecoder().decode([CatalogItem].self, from: PythonPatchBridge.moduleCatalog(Data()))
            .sorted { ($0.category, $0.name) < ($1.category, $1.name) }
    }
}

struct ModuleCatalog: View {
    let catalog: [CatalogItem]
    var insert: (CatalogItem) -> Void
    @State private var filter = ""
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            paneTitle("Module catalog")
            TextField("Search module types…", text: $filter).textFieldStyle(.roundedBorder).padding(8)
            Divider()
            List {
                let filtered = catalog.filter { filter.isEmpty || ($0.name + " " + $0.category).localizedStandardContains(filter) }
                let groups = Dictionary(grouping: filtered, by: \.category)
                ForEach(groups.keys.sorted(), id: \.self) { category in
                    Section(category) {
                        ForEach(groups[category] ?? []) { item in
                            Button { insert(item) } label: {
                                HStack { Text(item.name); Spacer(); Image(systemName: "plus").font(.caption) }
                            }.foregroundStyle(.primary)
                        }
                    }
                }
            }.listStyle(.plain)
        }.background(.background).overlay(Rectangle().stroke(.separator))
    }
}

enum EditorTool: Identifiable {
    case catalog, insert(CatalogItem), options(Int), pages, review, library
    var id: String {
        switch self {
        case .catalog: "catalog"
        case .insert(let item): item.id
        case .options(let index): "settings-\(index)"
        case .pages: "pages"
        case .review: "review"
        case .library: "library"
        }
    }
}

struct ToolSheet: View {
    @EnvironmentObject private var library: PatchLibrary
    @Environment(\.dismiss) private var dismiss
    let tool: EditorTool
    let catalog: [CatalogItem]
    let original: DraftImage
    let image: DraftImage
    let commit: (DraftImage) -> Void
    @State private var picked: CatalogItem?
    @State private var values: [Int] = []
    @State private var name = ""
    @State private var color = 1
    @State private var page = 0
    @State private var search = ""
    @State private var busy = false
    @State private var error: String?
    @State private var confirming = false

    private func submit(_ change: PatchChange) {
        busy = true
        Task {
            defer { busy = false }
            do { commit(try await PatchDecoder.shared.transaction(image.data, change)) }
            catch { self.error = error.localizedDescription }
        }
    }

    var body: some View {
        NavigationStack {
            Group {
                switch tool {
                case .review: review
                case .pages: pages
                case .library: donors
                case .options(let i):
                    if let config = image.configurations[i], let item = catalog.first(where: { $0.id == config.id }) {
                        configuration(item, index: i).onAppear { values = config.values }
                    } else { Text("A matching ZoiB layout is required.") }
                case .insert(let item):
                    configuration(item, index: nil).onAppear { values = item.defaults }
                case .catalog:
                    if let picked { configuration(picked, index: nil) }
                    else { ModuleCatalog(catalog: catalog) { values = $0.defaults; picked = $0 } }
                }
            }.disabled(busy).navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() }.disabled(busy) }
            }
            .interactiveDismissDisabled(busy)
            .alert("Couldn’t apply edit", isPresented: Binding(get: { error != nil }, set: { _ in error = nil })) {
                Button("OK") {}
            } message: { Text(error ?? "") }
        }
    }

    private func configuration(_ item: CatalogItem, index: Int?) -> some View {
        Form {
            Section(item.category) {
                if !item.summary.isEmpty { Text(item.summary).font(.callout) }
                if item.category == "ZoiB" { Text("Requires the matching ZoiB package on your device.").font(.callout) }
                else { LabeledContent("Estimated CPU", value: String(format: "%.2f%%", item.cpu)) }
            }
            if index == nil {
                Section("Placement") {
                    TextField("Module name", text: $name)
                    Stepper("Preferred page \(page + 1)", value: $page, in: 0...63)
                    Picker("Color", selection: $color) {
                        ForEach(moduleColors.indices, id: \.self) { i in Text(moduleColors[i]).tag(i + 1) }
                    }
                    Text("Uses the next free pads, starting on this page.").font(.footnote)
                }
            }
            if values.count == item.options.count {
                Section("Module options") {
                    ForEach(item.options.indices, id: \.self) { i in
                        let option = item.options[i]
                        Picker(option.label, selection: $values[i]) {
                            ForEach(option.choices.indices, id: \.self) { k in Text(option.choices[k]).tag(k) }
                        }
                    }
                    if item.options.isEmpty { Text("No configurable options.").foregroundStyle(.secondary) }
                }
                Section {
                    if let index {
                        Button("Apply options") { submit(PatchChange(op: "options", row: index, values: values)) }
                        Button("Reset defaults", role: .destructive) { confirming = true }
                            .confirmationDialog("Reset options, parameters and color?", isPresented: $confirming) {
                                Button("Reset defaults", role: .destructive) { submit(PatchChange(op: "reset", row: index)) }
                            }
                    } else {
                        Button("Add to patch") {
                            submit(PatchChange(op: "insert", name: name, raw: color, page: page, key: item.id, values: values))
                        }
                    }
                }
            }
        }.navigationTitle(item.name)
    }

    private var donors: some View {
        List {
            ForEach(library.patches) { patch in
                let matches = patch.details.modules.filter { module in
                    search.isEmpty || [patch.title, module.name, module.type].joined(separator: " ").localizedStandardContains(search)
                }
                if !matches.isEmpty {
                    Section(patch.title) {
                        ForEach(matches) { module in
                            Button {
                                submit(PatchChange(op: "insert", row: module.id, donor: patch.original))
                            } label: {
                                Label("\(module.displayName) · \(module.type)", systemImage: "plus")
                            }
                        }
                    }
                }
            }
        }.searchable(text: $search, prompt: "Find patches or modules")
            .navigationTitle("Copy from library")
            .safeAreaInset(edge: .bottom) {
                Text("Copies settings and saved state. Cables, stars and CCs stay in the source patch.")
                    .font(.footnote).padding().background(.bar)
            }
    }

    private var pages: some View {
        Form {
            Picker("Page", selection: $page) {
                ForEach(image.details.pages.indices, id: \.self) { i in
                    Text("\(i + 1) · \(image.details.pageTitle(i))").tag(i)
                }
            }.onChange(of: page, initial: true) { _, i in name = image.details.pages[i] }
            TextField("Page name", text: $name)
            Button("Rename page") { submit(PatchChange(op: "renamePage", row: page, name: name)) }
            Button("Add page") { submit(PatchChange(op: "addPage")) }.disabled(image.details.pages.count >= 64)
            Button("Remove final page", role: .destructive) { submit(PatchChange(op: "removePage")) }
                .disabled(image.details.pages.count <= 1 || image.details.modules.contains { $0.page == image.details.pages.count - 1 })
        }.navigationTitle("Pages")
    }

    private var review: some View {
        List {
            if image.data == original.data { Text("No changes.") }
            else {
                Section("Original → Draft") {
                    LabeledContent("Patch", value: "\(original.details.name) → \(image.details.name)")
                    LabeledContent("Pages", value: "\(original.details.pages.count) → \(image.details.pages.count)")
                    LabeledContent("Modules", value: "\(original.nodes.count) → \(image.nodes.count)")
                    LabeledContent("Connections", value: "\(original.cables.count) → \(image.cables.count)")
                    ForEach(image.differences(from: original), id: \.self) { Text($0).font(.callout) }
                }
                Button("Discard draft changes", role: .destructive) { confirming = true }
                    .confirmationDialog("Return to the original and clear history?", isPresented: $confirming) {
                        Button("Discard changes", role: .destructive) { commit(original) }
                    }
            }
        }.navigationTitle("Review changes")
    }
}

let moduleColors = ["Blue","Green","Red","Yellow","Aqua","Magenta","White","Orange",
                    "Lima","Surf","Sky","Purple","Pink","Peach","Mango"]

struct PadEditor: View {
    let image: DraftImage
    let edit: (Int) -> Void
    let move: (Int, Int, Int) -> Void
    let pages: () -> Void
    @State private var page = 0
    @State private var moving: Int?
    var body: some View {
        VStack {
            HStack {
                Picker("Page", selection: $page) {
                    ForEach(image.details.pages.indices, id: \.self) { index in
                        Text("\(index + 1) · \(image.details.pageTitle(index))").tag(index)
                    }
                }
                Button("Edit pages", action: pages).disabled(!image.editable)
                Spacer()
                if moving != nil { Button("Cancel move") { moving = nil } }
            }
            Text(moving == nil ? "Tap a module to edit or hold to move it." : "Select a free starting pad.")
                .foregroundStyle(.secondary)
            LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: 8)) {
                ForEach(0..<40, id: \.self) { position in
                    let module = image.details.modules.first { $0.page == page && $0.positions.contains(position) }
                    Button {
                        if let moving {
                            move(moving, page, position)
                            self.moving = nil
                        } else if let module { edit(module.id) }
                    } label: {
                        RoundedRectangle(cornerRadius: 6).fill(module.map { PatchPalette.color($0.color) } ?? .white.opacity(0.1))
                            .aspectRatio(1.2, contentMode: .fit)
                            .overlay { if let module { Text("#\(module.id + 1)").bold().foregroundStyle(.black) } }
                    }.buttonStyle(.plain)
                        .contextMenu {
                            if let module, image.editable {
                                Button("Move \(module.displayName)") { moving = module.id }
                            }
                        }
                }
            }.padding(12).background(Color(white: 0.12), in: RoundedRectangle(cornerRadius: 12))
            Spacer()
        }.padding().frame(maxWidth: 810)
            .onChange(of: image.data) { _, _ in moving = nil; page = min(page, image.details.pages.count - 1) }
    }
}

struct RackEditor: View {
    let image: DraftImage
    let edit: (Int) -> Void
    let wire: (Int) -> Void
    let submit: (PatchChange) -> Void
    let connect: (String, String) -> Void
    @State private var page = 0
    @State private var output: DraftImage.Port?
    var body: some View {
        HStack {
            Picker("Page", selection: $page) {
                ForEach(image.details.pages.indices, id: \.self) { i in Text(image.details.pageTitle(i)).tag(i) }
            }
            Spacer()
            if let output {
                Button("Clear #\(output.module + 1) · \(output.label)") { self.output = nil }
            } else {
                Text("Choose an output, then an input.").font(.footnote)
            }
        }.padding(8)
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 225), alignment: .top)], alignment: .leading) {
                ForEach(image.details.modules.filter { $0.page == page }) { module in
                    VStack(alignment: .leading, spacing: 6) {
                        Button { edit(module.id) } label: {
                            paneTitle("#\(module.id + 1)  \(module.displayName)")
                        }.buttonStyle(.plain)
                        ForEach(image.ports.filter { $0.module == module.id }, id: \.key) { port in
                            let out = port.kind.hasSuffix("_out")
                            Button {
                                if out { output = port }
                                else if let output {
                                    connect(output.key, port.key)
                                    self.output = nil
                                }
                            } label: {
                                Label(port.label, systemImage: out ? "arrow.left.circle" : "arrow.right.circle")
                                    .font(.subheadline).padding(7).frame(maxWidth: .infinity, alignment: .leading)
                                    .background(output?.key == port.key ? Color.accentColor.opacity(0.2) : .clear)
                            }.tint(port.kind.hasPrefix("audio") ? .orange : .teal)
                                .disabled(!image.editable || (!out && output?.kind != port.kind.replacingOccurrences(of: "_in", with: "_out")))
                        }
                        KnobRows(image: image, index: module.id, submit: submit)
                        ForEach(image.cables.indices.filter { image.cables[$0].source.module == module.id }, id: \.self) { row in
                            Button { wire(row) } label: {
                                Text("→ \(image.endpoint(image.cables[row].target)) · \(image.cables[row].gain)").font(.caption)
                            }.padding(8)
                        }
                    }.padding(.bottom, 10).background(.background).overlay(Rectangle().stroke(.separator))
                        .overlay(alignment: .top) { PatchPalette.color(module.color).frame(height: 4) }
                }
            }.padding()
        }.background(Color(uiColor: .systemGroupedBackground))
            .onChange(of: image.data) { _, _ in output = nil; page = min(page, image.details.pages.count - 1) }
    }
}

struct RoutingMatrix: View {
    let image: DraftImage
    let connect: (String, String) -> Void
    let edit: ([Int]) -> Void
    @State private var signal = "audio"
    private func label(_ p: DraftImage.Port) -> String { "#\(p.module + 1) \(p.label)" }
    var body: some View {
        let inputs = image.ports.filter { $0.kind == signal + "_in" }
        let outputs = image.ports.filter { $0.kind == signal + "_out" }
        let lookup = Dictionary(grouping: image.cables.indices) { i in
            let c = image.cables[i]
            return "\(c.source.module).\(c.source.jack)-\(c.target.module).\(c.target.jack)"
        }
        Picker("Signal", selection: $signal) { Text("Audio").tag("audio"); Text("CV").tag("cv") }
            .pickerStyle(.segmented).frame(maxWidth: 200).padding(8)
        ScrollView([.horizontal, .vertical]) {
            LazyVStack(alignment: .leading, spacing: 1) {
                HStack(spacing: 1) {
                    Text("Output ↓  Input →").frame(width: 150)
                    ForEach(inputs, id: \.key) { p in Text(label(p)).frame(width: 105).lineLimit(2) }
                }.frame(height: 48).background(.thinMaterial)
                ForEach(outputs, id: \.key) { source in
                    HStack(spacing: 1) {
                        Text(label(source)).frame(width: 150).lineLimit(2)
                        ForEach(inputs, id: \.key) { target in
                            let rows = lookup[source.key + "-" + target.key] ?? []
                            Button {
                                if rows.isEmpty { connect(source.key, target.key) } else { edit(rows) }
                            } label: {
                                Text(rows.first.map { image.cables[$0].gain } ?? "+")
                                    .frame(width: 105, height: 44)
                                    .background(rows.isEmpty ? Color.secondary.opacity(0.08) : Color.accentColor.opacity(0.2))
                            }.disabled(!image.editable && rows.isEmpty)
                        }
                    }
                }
            }.font(.caption).padding(8)
        }
    }
}

struct ModuleOptions: View {
    let item: CatalogItem
    let initial: [Int]
    let row: Int
    let apply: (PatchChange) -> Void
    @Binding var settings: [Int]?
    @State private var reset = false
    var body: some View {
        Section {
            DisclosureGroup("Options and defaults") {
                if initial.count == item.options.count {
                    ForEach(item.options.indices, id: \.self) { i in
                        let option = item.options[i]
                        Picker(option.label, selection: Binding(get: { (settings ?? initial)[i] }, set: { newValue in
                            var values = settings ?? initial
                            values[i] = newValue
                            settings = values
                        })) {
                            ForEach(option.choices.indices, id: \.self) { k in Text(option.choices[k]).tag(k) }
                        }
                    }
                }
                Button("Reset defaults", role: .destructive) { reset = true }
                    .confirmationDialog("Reset options, color and parameters?", isPresented: $reset) {
                        Button("Reset defaults", role: .destructive) { apply(PatchChange(op: "reset", row: row)) }
                    }
                Text("New controls appear after Apply. Reset uses the last applied settings.").font(.footnote)
            }
        }
    }
}

func paneTitle(_ title: String) -> some View {
    Text(title).font(.subheadline.bold()).lineLimit(1)
        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(uiColor: .systemGray5))
}

struct ClassicInspector: View {
    let image: DraftImage
    let index: Int
    let edit, options: () -> Void
    let wire: (Int) -> Void
    let submit: (PatchChange) -> Void
    var body: some View {
        let module = image.details.modules[index]
        VStack(spacing: 0) {
            paneTitle("#\(index + 1) · \(module.displayName)")
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    LabeledContent("Type", value: module.type)
                    LabeledContent("Page", value: image.details.pageTitle(module.page))
                    LabeledContent("Color") {
                        Circle().fill(PatchPalette.color(module.color)).frame(width: 14, height: 14)
                        Text(module.color)
                    }
                    Button("Edit module", action: edit).buttonStyle(.bordered)
                    Divider()
                    Text("Module options").bold()
                    let settings = module.options ?? [:]
                    ForEach(settings.keys.sorted(), id: \.self) { key in
                        LabeledContent(key.replacingOccurrences(of: "_", with: " "), value: settings[key] ?? "")
                    }
                    Button("Options and defaults", action: options).buttonStyle(.bordered)
                        .disabled(!image.editable || image.configurations[index] == nil)
                    Divider()
                    Text("Saved parameters").bold()
                    KnobRows(image: image, index: index, submit: submit)
                    Divider()
                    Text("Connections").bold()
                    ForEach(image.cables.indices.filter {
                        image.cables[$0].source.module == index || image.cables[$0].target.module == index
                    }, id: \.self) { i in
                        let cable = image.cables[i]
                        Button { wire(i) } label: {
                            VStack(alignment: .leading) {
                                Text(image.endpoint(cable.source))
                                Text("→ \(image.endpoint(cable.target)) · \(cable.gain)")
                            }.frame(maxWidth: .infinity, alignment: .leading)
                        }.buttonStyle(.bordered)
                    }
                }.font(.subheadline).padding(12)
            }
        }.frame(maxWidth: .infinity).background(.background).overlay(Rectangle().stroke(.separator))
    }
}

private struct KnobRows: View {
    let image: DraftImage
    let index: Int
    let submit: (PatchChange) -> Void
    @State private var pending: [Int: Double] = [:]
    var body: some View {
        let module = image.details.modules[index]
        ForEach(image.knobs.filter { $0.module == index }, id: \.index) { knob in
            let value = Binding(get: { pending[knob.index] ?? Double(knob.raw) }, set: { pending[knob.index] = $0 })
            VStack {
                LabeledContent(knob.label, value: String(format: "%.5f", value.wrappedValue / 65535))
                    .font(.caption.monospacedDigit())
                Slider(value: value, in: 0...65535, step: 1) { editing in
                    if !editing, let raw = pending.removeValue(forKey: knob.index), Int(raw) != knob.raw {
                        submit(PatchChange(op: "module", row: index, name: module.name, color: module.color,
                                           knobs: [String(knob.index): Int(raw)]))
                    }
                }.disabled(!image.editable)
            }.padding(.horizontal, 8)
        }
    }
}
