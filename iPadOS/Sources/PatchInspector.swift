import SwiftUI

enum PatchPalette {
    static func color(_ name: String) -> Color {
        let colors: [String: UInt32] = [
            "Blue": 0x3268F4, "Green": 0x20B969, "Red": 0xF05464, "Yellow": 0xE6C445,
            "Aqua": 0x29BBC4, "Magenta": 0xD65CC6, "White": 0xC7CFDE, "Orange": 0xEE934A,
            "Lima": 0x98C94C, "Surf": 0x4ED8B0, "Sky": 0x72B8EF, "Purple": 0x9673E6,
            "Pink": 0xE897C4, "Peach": 0xEDB198, "Mango": 0xDDAE43]
        let value = colors[name] ?? 0x8994A8
        return Color(red: Double((value >> 16) & 255) / 255,
                     green: Double((value >> 8) & 255) / 255, blue: Double(value & 255) / 255)
    }
}

struct PatchInspector: View {
    let patch: SavedPatch
    let editDetails: () -> Void
    @State private var expandedNotes = false
    @State private var refreshed: PatchDetails?
    @State private var refreshFailed = false
    private var details: PatchDetails { refreshed ?? patch.details }
    @State private var page = 0
    @State private var selectedModule: Int?

    private var pageModules: [PatchDetails.Module] { details.modules.filter { $0.page == page } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(patch.title).font(.title.bold()).textSelection(.enabled)
                    Text(patch.filename).font(.subheadline).foregroundStyle(.secondary)
                }
                notes
                HStack {
                    Menu {
                        ForEach(details.pages.indices, id: \.self) { index in
                            Button(details.pageTitle(index)) { page = index }
                        }
                    } label: {
                        Label(details.pageTitle(page), systemImage: "square.grid.3x3")
                            .font(.headline)
                    }
                    Spacer()
                    Button("Previous page", systemImage: "chevron.left") { page -= 1 }
                        .disabled(page == 0).labelStyle(.iconOnly)
                    Text("\(page + 1) / \(details.pages.count)").monospacedDigit()
                    Button("Next page", systemImage: "chevron.right") { page += 1 }
                        .disabled(page + 1 >= details.pages.count).labelStyle(.iconOnly)
                }.buttonStyle(.bordered)
                grid
                if let routing = details.routing {
                    starredParameters(routing.stars)
                } else if refreshFailed {
                    Text("Couldn’t read starred parameters from this original.")
                } else {
                    ProgressView("Reading starred parameters…")
                }
                Text("\(details.modules.count) modules · \(details.connectionCount) connections · \(String(format: "%.2f%%", details.estimatedCPU)) estimated CPU")
                    .font(.footnote).foregroundStyle(.secondary)
                Text("Imported \(patch.importedAt.formatted(date: .abbreviated, time: .shortened)) · Original file preserved")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            .padding(24).frame(maxWidth: 1050).frame(maxWidth: .infinity)
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .task(id: patch.id) {
            guard patch.details.routing == nil else { return }
            // Reopen legacy originals without rewriting user metadata or bank references.
            do { refreshed = try await PatchDecoder.shared.decode(patch.original) }
            catch { refreshFailed = true }
        }
        .onChange(of: page) { _, _ in selectedModule = nil }
        .sheet(isPresented: Binding(get: { selectedModule != nil }, set: { if !$0 { selectedModule = nil } })) {
            if let module = details.modules.first(where: { $0.id == selectedModule }) {
                ModuleInspector(module: module, details: details)
            }
        }
    }

    private var notes: some View {
        let content = patch.notes.trimmingCharacters(in: .whitespacesAndNewlines)
        let preview = content.prefix(260).split(separator: "\n", omittingEmptySubsequences: false)
            .prefix(5).joined(separator: "\n")
        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                Label("Notes", systemImage: "note.text").font(.headline)
                Spacer()
                Button(content.isEmpty ? "Add notes" : "Edit details", action: editDetails)
                    .font(.subheadline)
            }
            if !content.isEmpty {
                Text(expandedNotes || content == preview ? content : preview + "…")
                    .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                if content != preview {
                    Button(expandedNotes ? "Show less" : "Show full notes") { expandedNotes.toggle() }
                        .font(.subheadline)
                }
            }
        }.padding(16).background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 12))
    }

    private func starredParameters(_ stars: [PatchDetails.Star]) -> some View {
        LazyVStack(alignment: .leading, spacing: 0) {
            Label("Starred parameters · \(stars.count)", systemImage: "star").font(.headline).padding()
            if stars.isEmpty {
                Text("No starred parameters.").foregroundStyle(.secondary).padding([.horizontal, .bottom])
            }
            ForEach(stars.indices, id: \.self) { index in
                let star = stars[index]
                Divider()
                HStack {
                    endpoint(star.point)
                    Spacer()
                    Text(star.assignment).font(.body.monospacedDigit())
                }.padding(.horizontal, 16).padding(.vertical, 8)
            }
        }.background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 12))
    }

    @ViewBuilder private func endpoint(_ point: PatchDetails.Endpoint) -> some View {
        if let module = details.modules.first(where: { $0.id == point.module }) {
            Button { selectedModule = module.id } label: {
                HStack {
                    moduleBadge(module)
                    VStack(alignment: .leading) {
                        Text(module.displayName).bold()
                        Text("\(details.pageTitle(module.page)) · \(point.jackName)").font(.caption).foregroundStyle(.secondary)
                    }
                }.frame(minHeight: 44).contentShape(Rectangle())
            }.buttonStyle(.plain)
        }
    }

    private func moduleBadge(_ module: PatchDetails.Module) -> some View {
        Text("\(module.number + 1)").font(.body.monospacedDigit().bold())
            .frame(minWidth: 36, minHeight: 36).foregroundStyle(.black)
            .background(PatchPalette.color(module.color), in: RoundedRectangle(cornerRadius: 7))
    }

    private var grid: some View {
        // ZOIA page positions are row-major: eight columns by five rows.
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 6), count: 8), spacing: 6) {
            ForEach(0..<40, id: \.self) { position in
                let module = pageModules.first { $0.positions.contains(position) }
                Button { selectedModule = module?.id } label: {
                    ZStack {
                        RoundedRectangle(cornerRadius: 9)
                            .fill(module.map { PatchPalette.color($0.color) } ?? Color.white.opacity(0.06))
                        if let module {
                            Text("\(module.number + 1)").font(.callout.monospaced().bold()).foregroundStyle(.black.opacity(0.85))
                        } else {
                            Circle().fill(.white.opacity(0.12)).frame(width: 4, height: 4)
                        }
                    }.aspectRatio(1.15, contentMode: .fit)
                }
                .buttonStyle(.plain).disabled(module == nil)
                .accessibilityLabel(module.map { "\($0.displayName), row \(position / 8 + 1), column \(position % 8 + 1)" } ?? "Empty block")
            }
        }.padding(12).background(Color(red: 0.065, green: 0.075, blue: 0.095), in: RoundedRectangle(cornerRadius: 16))
    }
}

private struct ModuleInspector: View {
    let module: PatchDetails.Module
    let details: PatchDetails
    private func describe(_ point: PatchDetails.Endpoint) -> String {
        let name = details.modules.first { $0.id == point.module }?.displayName ?? "?"
        return "\(name) · \(point.jackName)"
    }
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        NavigationStack {
            Form {
                Section("Module") {
                    LabeledContent("Type", value: module.type)
                    LabeledContent("Page", value: details.pageTitle(module.page))
                    LabeledContent("Color", value: module.color)
                    LabeledContent("Blocks", value: "\(module.positions.count)")
                }
                if let options = module.options, !options.isEmpty {
                    Section("Options") {
                        ForEach(options.keys.sorted(), id: \.self) { key in
                            LabeledContent(key.replacingOccurrences(of: "_", with: " "), value: options[key] ?? "")
                        }
                    }
                }
                if let routing = details.routing {
                    let cables = routing.cables.filter { $0.source.module == module.id || $0.target.module == module.id }
                    if !cables.isEmpty {
                        Section("Connections") {
                            ForEach(cables.indices, id: \.self) { index in
                                let cable = cables[index]
                                LabeledContent("\(describe(cable.source)) → \(describe(cable.target))", value: cable.gain)
                            }
                        }
                    }
                }
                Section {
                    if module.parameters.isEmpty { Text("This module has no adjustable parameters.").foregroundStyle(.secondary) }
                    ForEach(module.parameters.keys.sorted(), id: \.self) { name in
                        LabeledContent(name.replacingOccurrences(of: "_", with: " ")) {
                            if let value = module.parameters[name] ?? nil {
                                Text(value.formatted(.number.precision(.fractionLength(0...3)))).monospacedDigit()
                            } else { Text("—") }
                        }
                    }
                } header: { Text("Parameters") } footer: {
                    Text("Read-only values from the patch decoder. These values are normalized and may differ from the units displayed on ZOIA.")
                }
            }
            .navigationTitle(module.displayName).navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }.presentationDetents([.medium, .large])
    }
}
