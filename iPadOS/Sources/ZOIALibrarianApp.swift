import SwiftUI
import UniformTypeIdentifiers

@main
struct ZOIALibrarianApp: App {
    @StateObject private var library: PatchLibrary
    @StateObject private var banks: BankStore
    @State private var requestedPatch: String?
    @State private var workspace = CommandLine.arguments.contains("--ps-smoke-test") ? "browse" :
        CommandLine.arguments.contains("--bank-smoke-test") ? "banks" : "library"
    init() {
        let smoke = CommandLine.arguments.contains("--ps-smoke-test") || CommandLine.arguments.contains("--parser-smoke-test") || CommandLine.arguments.contains("--bank-smoke-test")
        let temporary = smoke ? URL.temporaryDirectory.appending(path: "Smoke-" + UUID().uuidString) : nil
        _library = StateObject(wrappedValue: PatchLibrary(directory: temporary?.appending(path: "Patches")))
        _banks = StateObject(wrappedValue: BankStore(directory: temporary?.appending(path: "Banks")))
    }
    var body: some Scene {
        WindowGroup {
            TabView(selection: $workspace) {
                PatchWorkspace(requestedPatch: $requestedPatch).tabItem { Label("Library", systemImage: "square.stack.3d.up") }.tag("library")
                PatchBrowser { id in
                    requestedPatch = id
                    workspace = "library"
                }.tabItem { Label("PatchStorage", systemImage: "globe") }.tag("browse")
                BankWorkspace().tabItem { Label("Banks", systemImage: "square.grid.4x3") }.tag("banks")
            }.environmentObject(library).environmentObject(banks)
            #if DEBUG
            .task {
                if CommandLine.arguments.contains("--ps-smoke-test") { await library.communitySmokeTest() }
            }
            #endif
        }
    }
}

struct PatchDocument: FileDocument {
    static var readableContentTypes: [UTType] { [.data] }
    var data: Data
    init(data: Data) { self.data = data }
    init(configuration: ReadConfiguration) throws {
        guard let contents = configuration.file.regularFileContents else { throw CocoaError(.fileReadCorruptFile) }
        data = contents
    }
    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper { FileWrapper(regularFileWithContents: data) }
}

struct PatchWorkspace: View {
    @Binding var requestedPatch: String?
    @EnvironmentObject private var banks: BankStore
    @EnvironmentObject private var library: PatchLibrary
    @SceneStorage("selectedPatchID") private var selection: String?
    @State private var query = ""
    @State private var favoritesOnly = false
    @State private var sort: LibrarySort = .newest
    @State private var importing = false
    @State private var exportPatch: SavedPatch?
    @State private var exporting = false
    @State private var draftSource: SavedPatch?
    @State private var editing: SavedPatch?
    @State private var removing: SavedPatch?
    @State private var busy = false
    @State private var errorMessage: String?
    @State private var status: String?

    private var selected: SavedPatch? { library.patches.first { $0.id == selection } }
    private var visible: [SavedPatch] { library.visible(query: query, favoritesOnly: favoritesOnly, sort: sort) }

    var body: some View {
        NavigationSplitView {
            VStack(spacing: 0) {
                Picker("Library", selection: $favoritesOnly) {
                    Text("All patches").tag(false)
                    Text("Favorites").tag(true)
                }.pickerStyle(.segmented).padding(.horizontal).padding(.bottom, 12)
                List(selection: $selection) {
                    Section {
                        ForEach(visible) { patch in
                            HStack(spacing: 12) {
                                RoundedRectangle(cornerRadius: 5)
                                    .fill(PatchPalette.color(patch.details.modules.first?.color ?? "Blue"))
                                    .frame(width: 8, height: 42)
                                VStack(alignment: .leading, spacing: 5) {
                                    Text(patch.title).font(.headline).lineLimit(2)
                                    Text("\(patch.details.modules.count) modules · \(patch.details.pages.count) pages")
                                        .font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer(minLength: 0)
                                if patch.favorite { Image(systemName: "star.fill").font(.caption).foregroundStyle(.yellow) }
                            }.padding(.vertical, 5).tag(patch.id)
                                .contextMenu {
                                    Button(patch.favorite ? "Remove favorite" : "Favorite", systemImage: "star") { toggleFavorite(patch) }
                                    Button("Edit details", systemImage: "pencil") { editing = patch }
                                    Button("Export original…", systemImage: "square.and.arrow.up") { export(patch) }
                                    Button("Remove from library…", systemImage: "trash", role: .destructive) { removing = patch }
                                }
                        }
                    } header: {
                        HStack {
                            Text("\(visible.count) \(visible.count == 1 ? "patch" : "patches")")
                            Spacer()
                            Menu {
                                Picker("Sort", selection: $sort) { ForEach(LibrarySort.allCases) { Text($0.rawValue).tag($0) } }
                            } label: { Image(systemName: "arrow.up.arrow.down") }.accessibilityLabel("Sort patches")
                        }
                    }
                }
                .overlay {
                    if visible.isEmpty {
                        ContentUnavailableView {
                            Label(library.patches.isEmpty ? "Your patch library" : "No matching patches", systemImage: "square.stack.3d.up")
                        } description: {
                            Text(library.patches.isEmpty ? "Import patches to keep them available offline." : "Try another search or switch to All patches.")
                        }
                    }
                }
                VStack(spacing: 12) {
                    Button { importing = true } label: {
                        Label("Import patches", systemImage: "plus").frame(maxWidth: .infinity)
                    }.buttonStyle(.borderedProminent).controlSize(.large)
                    Button("New patch", systemImage: "doc.badge.plus") { newPatch() }
                    Button("Load sample patch") { loadSample() }.font(.subheadline)
                }.padding().disabled(busy)
            }
            .searchable(text: $query, prompt: "Search patches, modules, notes")
            .navigationTitle("Library")
            .navigationSplitViewColumnWidth(min: 280, ideal: 330, max: 420)
        } detail: {
            Group {
                if let selected {
                    PatchInspector(patch: selected) { editing = selected }.id(selected.id)
                } else {
                    ContentUnavailableView {
                        Label("Your next patch starts here", systemImage: "square.grid.3x3")
                    } description: {
                        Text("Import a patch or choose one from your library to explore its pages and modules.")
                    } actions: {
                        Button("Import patches…") { importing = true }.buttonStyle(.borderedProminent)
                        Button("Load sample patch") { loadSample() }
                    }
                }
            }
            .navigationTitle("ZOIA Librarian").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if let selected {
                    ToolbarItem(placement: .primaryAction) {
                        Button("Edit") { draftSource = selected }
                            .buttonStyle(.borderedProminent)
                            .accessibilityHint("Opens the patch editor with Classic, Block, Rack, Pads, Matrix and Tracker.")
                    }
                    ToolbarItemGroup(placement: .primaryAction) {
                        Button(selected.favorite ? "Remove favorite" : "Favorite", systemImage: selected.favorite ? "star.fill" : "star") { toggleFavorite(selected) }
                            .tint(selected.favorite ? .yellow : .accentColor)
                        Button("Export original", systemImage: "square.and.arrow.up") { export(selected) }
                        Menu {
                            Button("Edit details", systemImage: "square.and.pencil") { editing = selected }
                            Button("Remove from library…", systemImage: "trash", role: .destructive) { removing = selected }
                        } label: { Image(systemName: "ellipsis.circle") }.accessibilityLabel("More patch actions")
                    }
                }
            }
            .safeAreaInset(edge: .bottom) {
                if let status {
                    HStack {
                        Label(status, systemImage: "checkmark.circle.fill").font(.subheadline)
                        Spacer()
                        Button("Dismiss", systemImage: "xmark") { self.status = nil }.labelStyle(.iconOnly)
                    }.padding().background(.regularMaterial)
                }
            }
        }
        .task(id: requestedPatch) {
            if let id = requestedPatch {
                query = ""
                favoritesOnly = false
                selection = id
                requestedPatch = nil
            }
        }
        .disabled(busy)
        .overlay {
            if busy { ProgressView("Importing patches…").padding(24).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 18)) }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.data], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls):
                busy = true
                Task { await importFiles(urls) }
            case .failure(let error): errorMessage = error.localizedDescription
            }
        }
        .fileExporter(isPresented: $exporting, document: PatchDocument(data: exportPatch?.original ?? Data()),
                      contentType: .data, defaultFilename: exportPatch?.filename ?? "patch.bin") { result in
            switch result {
            case .success: status = "Original patch exported."
            case .failure(let error): errorMessage = error.localizedDescription
            }
        }
        .fullScreenCover(item: $draftSource) { source in
            PatchEditor(source: source) { result in
                let stem = (source.filename as NSString).deletingPathExtension
                let title = result.details.name == source.details.name ? source.title + " (Edit)" : result.details.name
                let saved = try library.add(original: result.data, filename: stem + "-edit.bin",
                                            details: result.details, libraryTitle: title)
                selection = saved.patch.id
                query = ""
                favoritesOnly = false
                status = saved.duplicate ? "Opened the matching library patch." : "Saved an edited copy."
            }
        }
        .sheet(item: $editing) { patch in
            PatchMetadataEditor(patch: patch) { updated in try library.update(updated) }
        }
        .confirmationDialog("Remove this patch from your library?", isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } }
        ), titleVisibility: .visible) {
            if let removing {
                Button("Remove \(removing.title)", role: .destructive) {
                    do {
                        guard !banks.uses(patchID: removing.id) else {
                            throw BankError.message("This patch is used in a bank. Clear or replace its bank slots before removing it from the library.")
                        }
                        try library.remove(removing)
                        if selection == removing.id { selection = nil }
                        self.removing = nil
                    } catch { errorMessage = error.localizedDescription }
                }
            }
        } message: { Text("The original file you imported from Files will stay where it is.") }
        .alert("Couldn’t complete that action", isPresented: Binding(
            get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } }
        )) { Button("OK", role: .cancel) { errorMessage = nil } } message: { Text(errorMessage ?? "") }
        .task {
            if let issue = library.startupError { errorMessage = issue; library.startupError = nil }
            #if DEBUG
            if CommandLine.arguments.contains("--parser-smoke-test") { await parserSmokeTest() }
            #endif
        }
    }

    @MainActor
    private func importFiles(_ urls: [URL]) async {
        defer { busy = false }
        var failures: [String] = []
        var added = 0
        var duplicates = 0
        for url in urls {
            let access = url.startAccessingSecurityScopedResource()
            defer { if access { url.stopAccessingSecurityScopedResource() } }
            do {
                let ext = url.pathExtension.lowercased()
                guard ["bin", "zip"].contains(ext) else { throw ImportError.wrongType }
                let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize
                if ext == "bin" && size != 32768 { throw ImportError.wrongSize }
                guard (size ?? Int.max) <= PatchStorage.maxBytes else { throw PatchStorage.Failure("Choose a file under 32 MB.") }
                let report = try await library.importPatches(Data(contentsOf: url), filename: url.lastPathComponent)
                if let last = report.ids.last { selection = last }
                added += report.added
                duplicates += report.ids.count - report.added
                failures += report.failures
            } catch { failures.append("\(url.lastPathComponent): \(error.localizedDescription)") }
        }
        if added + duplicates > 0 {
            query = ""; favoritesOnly = false
            status = "\(added) imported" + (duplicates > 0 ? " · \(duplicates) already in library" : "")
        }
        if !failures.isEmpty { errorMessage = failures.joined(separator: "\n\n") }
    }

    private func newPatch() {
        busy = true
        Task {
            defer { busy = false }
            do {
                let data = DraftImage.empty
                let details = try await PatchDecoder.shared.decode(data)
                draftSource = SavedPatch(id: PatchLibrary.fingerprint(data), title: "Untitled patch",
                                         filename: "Untitled.bin", original: data, details: details, importedAt: Date())
            } catch { errorMessage = error.localizedDescription }
        }
    }

    private func loadSample() {
        guard let url = Bundle.main.url(forResource: "StereoPulse", withExtension: "bin") else { return }
        busy = true
        Task { await importFiles([url]) }
    }

    private func toggleFavorite(_ patch: SavedPatch) {
        var updated = patch; updated.favorite.toggle()
        do { try library.update(updated) } catch { errorMessage = error.localizedDescription }
    }

    private func export(_ patch: SavedPatch) { exportPatch = patch; exporting = true }

    #if DEBUG
    private func checkEditor(_ data: Data) async throws {
        let decoder = PatchDecoder.shared
        var history = PatchDraft(try await decoder.transaction(data))
        guard history.current.editable, history.current.links.map(\.rows) == [[0, 1], [2, 3], [4]]
        else { throw CocoaError(.fileReadCorruptFile) }
        let gain = PatchChange(op: "gain", row: 4, raw: 9175)
        let edited = try await decoder.transaction(data, gain)
        history.commit(edited)
        history.undo()
        history.commit(try await decoder.transaction(data, PatchChange(op: "gain", row: 4, raw: 3725)))
        guard history.current.data == data, history.past.isEmpty, history.future.count == 1
        else { throw CocoaError(.fileReadCorruptFile) }
        history.redo()
        guard history.current.cables.last?.strengthRaw == 9175, history.current.data == edited.data
        else { throw CocoaError(.fileReadCorruptFile) }
        history.undo()
        let module = PatchChange(op: "module", row: 1, name: "Pulse", color: "Blue",
                                 knobs: ["0": 32769], stars: ["2": 0])
        history.commit(try await decoder.transaction(data, module))
        guard history.current.knobs.first?.raw == 32769, history.future.isEmpty,
              history.current.details.routing?.stars.last?.cc == 0
        else { throw CocoaError(.fileReadCorruptFile) }
        let invalid = PatchChange(op: "connect", source: "0.0", target: "1.2", raw: 10000)
        if (try? await decoder.transaction(history.current.data, invalid)) != nil {
            throw CocoaError(.fileReadCorruptFile)
        }
        history.undo()
        guard history.current.data == data else { throw CocoaError(.fileReadCorruptFile) }
    }

    @MainActor
    private func parserSmokeTest() async {
        var report: [String: Any]
        do {
            let url = Bundle.main.url(forResource: "StereoPulse", withExtension: "bin")!
            let data = try Data(contentsOf: url)
            let details = try await PatchDecoder.shared.decode(data)
            let repeated = try await PatchDecoder.shared.decode(data)
            guard details.name == "Stereo Pulse", details.modules.count == 4,
                  details.routing?.cables.last?.gain == "37.25%",
                  details.routing?.stars.first?.cc == 21,
                  details.pages.count == 2, details.connectionCount == 5, repeated.name == details.name else { throw CocoaError(.fileReadCorruptFile) }
            var rejected = 0
            for invalid in [Data(), Data(repeating: 0, count: 32768)] {
                do { _ = try await PatchDecoder.shared.decode(invalid) } catch { rejected += 1 }
            }
            guard rejected == 2 else { throw CocoaError(.fileReadCorruptFile) }
            let result = try library.add(original: data, filename: url.lastPathComponent, details: details,
                                         notes: "Stereo tremolo. Use Rate on the Modulation page to change the pulse speed. CC 21 controls Rate.")
            selection = result.patch.id
            try await checkEditor(data)
            if CommandLine.arguments.contains("--editor") { draftSource = result.patch }
            let reopened = PatchLibrary(directory: library.directory)
            guard reopened.patches.count == 1, reopened.patches[0].original == data else { throw CocoaError(.fileReadCorruptFile) }
            report = ["passed": true, "name": details.name, "modules": details.modules.count,
                      "pages": details.pages.count, "rejectedInvalidFiles": rejected, "libraryPersistence": true, "editorHistory": true]
        } catch { report = ["passed": false, "error": error.localizedDescription] }
        do {
            try JSONSerialization.data(withJSONObject: report, options: .prettyPrinted)
                .write(to: URL.documentsDirectory.appending(path: "parser-smoke-test.json"), options: .atomic)
        } catch { print(error) }
    }
    #endif
}

private enum ImportError: LocalizedError {
    case wrongType, wrongSize
    var errorDescription: String? {
        switch self {
        case .wrongType: return "Choose a ZOIA .bin patch or .zip archive."
        case .wrongSize: return "Expected a 32 KB ZOIA patch."
        }
    }
}

private struct PatchMetadataEditor: View {
    @State var patch: SavedPatch
    let save: (SavedPatch) throws -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var errorMessage: String?
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Library title", text: $patch.title)
                    Toggle("Favorite", isOn: $patch.favorite)
                } footer: { Text("The library title does not change the name stored in the original patch file.") }
                Section("Notes") { TextEditor(text: $patch.notes).frame(minHeight: 180) }
            }
            .navigationTitle("Patch details").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        patch.title = patch.title.trimmingCharacters(in: .whitespacesAndNewlines)
                        do { try save(patch); dismiss() } catch { errorMessage = error.localizedDescription }
                    }.disabled(patch.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .alert("Couldn’t save details", isPresented: Binding(get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } })) {
                Button("OK", role: .cancel) { errorMessage = nil }
            } message: { Text(errorMessage ?? "") }
        }
    }
}

#Preview { PatchWorkspace(requestedPatch: .constant(nil)).environmentObject(PatchLibrary(directory: URL.temporaryDirectory.appending(path: "PreviewLibrary"))).environmentObject(BankStore(directory: URL.temporaryDirectory.appending(path: "PreviewBanks"))) }
