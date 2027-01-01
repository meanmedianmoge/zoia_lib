import SwiftUI
import UniformTypeIdentifiers

struct BankArchiveDocument: FileDocument {
    static var readableContentTypes: [UTType] { [.zip] }
    var data: Data
    init(data: Data) { self.data = data }
    init(configuration: ReadConfiguration) throws {
        guard let data = configuration.file.regularFileContents else { throw CocoaError(.fileReadCorruptFile) }
        self.data = data
    }
    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper { FileWrapper(regularFileWithContents: data) }
}

struct BankWorkspace: View {
    @EnvironmentObject private var banks: BankStore
    @EnvironmentObject private var library: PatchLibrary
    @State private var pickingZIP = false
    @State private var pickingFolder = false
    @State private var importing = false
    @State private var summary: String?
    @SceneStorage("selectedBankID") private var selection: String?
    @State private var creating = false
    @State private var newName = ""
    @State private var errorMessage: String?
    private var selected: SavedBank? { banks.banks.first { $0.id.uuidString == selection } }

    var body: some View {
        NavigationSplitView {
            List(selection: $selection) {
                ForEach(banks.banks.sorted { $0.createdAt > $1.createdAt }) { bank in
                    VStack(alignment: .leading, spacing: 5) {
                        Label(bank.name, systemImage: "square.grid.4x3.fill").font(.headline)
                        Text("\(bank.filledCount) of 64 slots filled").font(.caption).foregroundStyle(.secondary)
                    }.padding(.vertical, 6).tag(bank.id.uuidString)
                }
            }
            .navigationTitle("Banks")
            .navigationSplitViewColumnWidth(min: 260, ideal: 310, max: 400)
            .safeAreaInset(edge: .bottom) {
                bankActions.padding().background(.bar)
            }
        } detail: {
            if let selected {
                BankEditor(bankID: selected.id).id(selected.id)
            } else {
                ContentUnavailableView {
                    Label("Build your next bank", systemImage: "square.grid.4x3")
                } description: {
                    Text("Import a ZIP or folder of numbered patches, or start with 64 empty slots.")
                } actions: {
                    bankActions.frame(maxWidth: 300)
                }
            }
        }
        .disabled(importing)
        .overlay {
            if importing {
                ProgressView("Reading bank…").padding(24).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16))
            }
        }
        .fileImporter(isPresented: $pickingZIP, allowedContentTypes: [.zip], onCompletion: importSelection)
        .fileImporter(isPresented: $pickingFolder, allowedContentTypes: [.folder], onCompletion: importSelection)
        .alert("Bank imported", isPresented: Binding(get: { summary != nil }, set: { if !$0 { summary = nil } })) {
            Button("OK") { summary = nil }
        } message: { Text(summary ?? "") }
        .alert("New bank", isPresented: $creating) {
            TextField("Bank name", text: $newName)
            Button("Cancel", role: .cancel) { }
            Button("Create") {
                do { selection = try banks.create(name: newName.trimmingCharacters(in: .whitespacesAndNewlines)).id.uuidString }
                catch { errorMessage = error.localizedDescription }
            }.disabled(newName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .alert("Couldn’t open or create bank", isPresented: Binding(get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } })) {
            Button("OK", role: .cancel) { errorMessage = nil }
        } message: { Text(errorMessage ?? "") }
        .task {
            if let error = banks.startupError { errorMessage = error; banks.startupError = nil }
            #if DEBUG
            if CommandLine.arguments.contains("--bank-smoke-test") { await smokeTest() }
            #endif
        }
    }

    private var bankActions: some View {
        VStack(spacing: 8) {
            Button { pickingZIP = true } label: {
                Label("Import ZIP", systemImage: "doc.zipper").frame(maxWidth: .infinity)
            }
            Button { pickingFolder = true } label: {
                Label("Import folder", systemImage: "folder").frame(maxWidth: .infinity)
            }
            Button { newName = ""; creating = true } label: {
                Label("New bank", systemImage: "plus").frame(maxWidth: .infinity)
            }.buttonStyle(.borderedProminent)
        }.buttonStyle(.bordered).controlSize(.large)
    }

    private func importSelection(_ result: Result<URL, Error>) {
        importing = true
        Task { @MainActor in
            defer { importing = false }
            do {
                let plan = try await PatchDecoder.shared.readBank(at: result.get())
                let bank = try banks.importBank(plan, into: library)
                selection = bank.id.uuidString
                var lines = ["\(bank.name) · \(bank.filledCount) of 64 slots filled"]
                if !plan.skipped.isEmpty {
                    lines.append("Skipped \(plan.skipped.count) files")
                    lines += plan.skipped.prefix(5)
                    if plan.skipped.count > 5 { lines.append("…and \(plan.skipped.count - 5) more") }
                }
                summary = lines.joined(separator: "\n")
            } catch CocoaError.userCancelled { }
            catch { errorMessage = error.localizedDescription }
        }
    }

    #if DEBUG
    @MainActor private func smokeTest() async {
        var report: [String: Any]
        do {
            let data = try Data(contentsOf: Bundle.main.url(forResource: "StereoPulse", withExtension: "bin")!)
            let details = try await PatchDecoder.shared.decode(data)
            let patch = try library.add(original: data, filename: "StereoPulse.bin", details: details).patch
            let bank = try banks.create(name: "iPad Test Bank")
            try banks.assign(patchID: patch.id, slot: 0, bankID: bank.id)
            try banks.assign(patchID: patch.id, slot: 63, bankID: bank.id)
            try banks.swap(0, 10, bankID: bank.id)
            let restored = BankStore(directory: banks.directory)
            guard let saved = restored.banks.first, saved.slots[10] == patch.id,
                  saved.slots[63] == patch.id, saved.slots[0] == nil else { throw CocoaError(.fileReadCorruptFile) }
            let request = try BankExportRequest(bank: saved, patches: library.patches)
            let archive = try await PatchDecoder.shared.exportBank(JSONEncoder().encode(request))
            let zip = URL.documentsDirectory.appending(path: "bank-smoke-test.zip")
            try archive.write(to: zip, options: .atomic)
            let zipped = try await PatchDecoder.shared.readBank(at: zip)
            let copy = try banks.importBank(zipped, into: library)
            guard zipped.skipped.isEmpty, copy.slots == saved.slots, library.patches.count == 1 else {
                throw BankError.message("Bank ZIP round trip failed.")
            }
            let folder = banks.directory.deletingLastPathComponent().appending(path: "Stereo_Set")
            let nested = folder.appending(path: "Patches")
            try FileManager.default.createDirectory(at: nested, withIntermediateDirectories: true)
            try data.write(to: folder.appending(path: "000_original.bin"))
            try data.write(to: nested.appending(path: "063_end.BIN"))
            try data.write(to: nested.appending(path: "000_duplicate.bin"))
            try data.write(to: folder.appending(path: "064_invalid.bin"))
            var variant = data
            variant.replaceSubrange(4..<15, with: "Stereo Echo".utf8)
            try variant.write(to: nested.appending(path: "032_echo.bin"))
            let plan = try await PatchDecoder.shared.readBank(at: folder)
            let imported = try banks.importBank(plan, into: library)
            let reloaded = BankStore(directory: banks.directory)
            let patches = PatchLibrary(directory: library.directory).patches
            guard imported.name == "Stereo Set", plan.skipped.count == 2, imported.filledCount == 3,
                  imported.slots[0] == patch.id, imported.slots[63] == patch.id, patches.count == 2,
                  patches.contains(where: { $0.id == imported.slots[32] && $0.original == variant }),
                  reloaded.banks.first(where: { $0.id == imported.id })?.slots == imported.slots else {
                throw BankError.message("Bank folder import failed.")
            }
            selection = imported.id.uuidString
            report = ["passed": true, "filledSlots": saved.filledCount, "archiveBytes": archive.count,
                      "persistence": true, "zipRoundTrip": true, "folderSlots": imported.filledCount, "skipped": plan.skipped]
        } catch { report = ["passed": false, "error": error.localizedDescription] }
        do {
            try JSONSerialization.data(withJSONObject: report, options: .prettyPrinted)
                .write(to: URL.documentsDirectory.appending(path: "bank-smoke-test.json"), options: .atomic)
        } catch { print(error) }
    }
    #endif
}

private struct SlotAction: Identifiable {
    enum Kind { case assign, move }
    let slot: Int
    let kind: Kind
    var id: String { "\(slot)-\(kind)" }
}

struct BankEditor: View {
    let bankID: UUID
    @EnvironmentObject private var banks: BankStore
    @EnvironmentObject private var library: PatchLibrary
    @State private var action: SlotAction?
    @State private var renaming = false
    @State private var newName = ""
    @State private var deleting = false
    @State private var busy = false
    @State private var exporting = false
    @State private var archive = Data()
    @State private var errorMessage: String?
    private var bank: SavedBank? { banks.banks.first { $0.id == bankID } }

    var body: some View {
        Group {
            if let bank {
                GeometryReader { geometry in
                    ScrollView {
                        VStack(alignment: .leading, spacing: 12) {
                            HStack {
                                Text("Bank slots").font(.headline)
                                Spacer()
                                Text("\(bank.filledCount) / 64 filled").monospacedDigit().foregroundStyle(.secondary)
                            }
                            Text("Tap to assign a patch. Drag to move or swap slots.")
                                .font(.subheadline).foregroundStyle(.secondary)
                            if geometry.size.width >= 460 {
                                HStack(alignment: .top, spacing: 12) {
                                    slotTable(bank, 0..<32)
                                    slotTable(bank, 32..<64)
                                }
                            } else {
                                slotTable(bank, 0..<64)
                            }
                            Text("Export includes blank patches for unused slots. Copy sampler audio separately.")
                                .font(.footnote).foregroundStyle(.secondary)
                        }.padding(16)
                    }
                }.background(Color(uiColor: .systemGroupedBackground))
                    .navigationTitle(bank.name).navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItemGroup(placement: .primaryAction) {
                            Button("Export ZIP", systemImage: "square.and.arrow.up") { export(bank) }.disabled(bank.filledCount == 0)
                            Menu {
                                Button("Rename", systemImage: "pencil") { newName = bank.name; renaming = true }
                                Button("Delete bank…", systemImage: "trash", role: .destructive) { deleting = true }
                            } label: { Image(systemName: "ellipsis.circle") }.accessibilityLabel("Bank actions")
                        }
                    }
            }
        }
        .disabled(busy)
        .overlay { if busy { ProgressView("Preparing bank…").padding(24).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 18)) } }
        .sheet(item: $action) { action in
            BankSlotPicker(bankID: bankID, action: action)
        }
        .fileExporter(isPresented: $exporting, document: BankArchiveDocument(data: archive), contentType: .zip,
                      defaultFilename: (bank?.name ?? "ZOIA Bank").replacingOccurrences(of: "/", with: "_") + ".zip") { result in
            if case .failure(let error) = result { errorMessage = error.localizedDescription }
        }
        .alert("Rename bank", isPresented: $renaming) {
            TextField("Bank name", text: $newName)
            Button("Cancel", role: .cancel) { }
            Button("Save") {
                if var bank { bank.name = newName.trimmingCharacters(in: .whitespacesAndNewlines); perform { try banks.update(bank) } }
            }.disabled(newName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .confirmationDialog("Delete this bank?", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete bank", role: .destructive) { if let bank { perform { try banks.remove(bank) } } }
        } message: { Text("The patches in your library will be kept.") }
        .alert("Couldn’t update or export bank", isPresented: Binding(get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } })) {
            Button("OK", role: .cancel) { errorMessage = nil }
        } message: { Text(errorMessage ?? "") }
    }

    private func slotTable(_ bank: SavedBank, _ range: Range<Int>) -> some View {
        LazyVStack(spacing: 0) {
            HStack {
                Text("SLOT").frame(width: 40)
                Text("PATCH")
                Spacer()
                Text(String(format: "%03d–%03d", range.lowerBound, range.upperBound - 1)).monospacedDigit()
            }.font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                .padding(8).background(Color(uiColor: .tertiarySystemFill))
            ForEach(range, id: \.self) { slot in
                Divider()
                slotRow(bank, slot)
            }
        }
        .frame(maxWidth: .infinity)
        .background(Color(uiColor: .secondarySystemGroupedBackground))
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color(uiColor: .separator), lineWidth: 0.5))
    }

    private func slotRow(_ bank: SavedBank, _ slot: Int) -> some View {
        let id = bank.slots[slot]
        let patch = library.patches.first { $0.id == id }
        let title = patch?.title ?? (id == nil ? "Empty" : "Missing patch")
        return HStack(spacing: 0) {
            Button { action = SlotAction(slot: slot, kind: .assign) } label: {
                HStack(spacing: 8) {
                    Text(String(format: "%03d", slot)).font(.subheadline.monospacedDigit().weight(.medium))
                        .foregroundStyle(.secondary).frame(width: 40)
                    Rectangle().fill(patch.map { PatchPalette.color($0.details.modules.first?.color ?? "Blue") } ?? Color(uiColor: .separator))
                        .frame(width: 3, height: 22)
                    Text(title).font(.subheadline).lineLimit(1)
                        .foregroundStyle(id == nil ? .tertiary : .primary)
                }.padding(.leading, 8).frame(maxWidth: .infinity, minHeight: 44, alignment: .leading).contentShape(Rectangle())
            }.accessibilityLabel("Slot \(slot), \(title)")
            if id != nil {
                Button { perform { try banks.assign(patchID: nil, slot: slot, bankID: bankID) } } label: {
                    Image(systemName: "xmark").font(.caption.bold()).foregroundStyle(.secondary)
                        .frame(width: 44, height: 44).contentShape(Rectangle())
                }.accessibilityLabel("Clear slot \(slot)")
            }
        }.buttonStyle(.plain)
            .contextMenu {
                Button(id == nil ? "Choose patch" : "Replace patch", systemImage: "plus") { action = SlotAction(slot: slot, kind: .assign) }
                Button("Move / swap…", systemImage: "arrow.left.arrow.right") { action = SlotAction(slot: slot, kind: .move) }.disabled(id == nil)
                Button("Clear slot", systemImage: "minus.circle", role: .destructive) { perform { try banks.assign(patchID: nil, slot: slot, bankID: bankID) } }.disabled(id == nil)
            }
            .draggable("zoia-slot:\(bankID.uuidString):\(slot)")
            .dropDestination(for: String.self) { items, _ in
                guard items.count == 1 else { return false }
                let parts = items[0].split(separator: ":")
                guard parts.count == 3, parts[0] == "zoia-slot", parts[1] == bankID.uuidString,
                      let source = Int(parts[2]), (0..<64).contains(source) else { return false }
                perform { try banks.swap(source, slot, bankID: bankID) }
                return true
            }
    }

    private func export(_ bank: SavedBank) {
        busy = true
        Task { @MainActor in
            defer { busy = false }
            do {
                let request = try BankExportRequest(bank: bank, patches: library.patches)
                archive = try await PatchDecoder.shared.exportBank(JSONEncoder().encode(request))
                exporting = true
            } catch { errorMessage = error.localizedDescription }
        }
    }

    private func perform(_ operation: () throws -> Void) {
        do { try operation() } catch { errorMessage = error.localizedDescription }
    }
}

private struct BankSlotPicker: View {
    let bankID: UUID
    let action: SlotAction
    @EnvironmentObject private var banks: BankStore
    @EnvironmentObject private var library: PatchLibrary
    @Environment(\.dismiss) private var dismiss
    @State private var query = ""
    @State private var errorMessage: String?
    var body: some View {
        NavigationStack {
            List {
                if action.kind == .assign {
                    ForEach(library.visible(query: query, favoritesOnly: false, sort: .title)) { patch in
                        Button { perform { try banks.assign(patchID: patch.id, slot: action.slot, bankID: bankID) } } label: {
                            VStack(alignment: .leading, spacing: 4) {
                                Text(patch.title).font(.headline)
                                Text(patch.filename).font(.caption).foregroundStyle(.secondary)
                            }
                        }.tint(.primary)
                    }
                } else {
                    Section {
                        ForEach(0..<64, id: \.self) { slot in
                            let id = banks.banks.first { $0.id == bankID }?.slots[slot]
                            let patch = library.patches.first { $0.id == id }
                            Button {
                                perform { try banks.swap(action.slot, slot, bankID: bankID) }
                            } label: { Text("\(String(format: "%03d", slot)) · \(patch?.title ?? "Empty slot")") }
                                .disabled(slot == action.slot)
                        }
                    } footer: { Text("Choosing an occupied slot swaps the two patches.") }
                }
            }
            .overlay {
                if action.kind == .assign && library.patches.isEmpty {
                    ContentUnavailableView("No library patches", systemImage: "square.stack.3d.up", description: Text("Import patches in the Library tab first."))
                }
            }
            .searchable(text: $query, prompt: "Search library")
            .navigationTitle("\(action.kind == .assign ? "Assign" : "Move") slot \(String(format: "%03d", action.slot))")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            .alert("Couldn’t update slot", isPresented: Binding(get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } })) {
                Button("OK", role: .cancel) { errorMessage = nil }
            } message: { Text(errorMessage ?? "") }
        }
    }
    private func perform(_ operation: () throws -> Void) {
        do { try operation(); dismiss() } catch { errorMessage = error.localizedDescription }
    }
}
