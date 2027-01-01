import Foundation

struct CommunityPatch: Decodable, Identifiable, Sendable {
    struct Artwork: Decodable { let url, thumbnail_url: URL? }
    struct Credit: Decodable { let name: String }
    struct File: Decodable, Identifiable {
        let id: Int
        let filename: String
        let url: URL
        let filesize: Int?
    }
    let id: Int
    let title: String
    let url: URL
    let artwork: Artwork?
    let author: Credit?
    let categories, tags: [Credit]?
    let revision, excerpt, content: String?
    let download_count, like_count, view_count: Int?
    let files: [File]?
    var displayTitle: String { title.replacingOccurrences(of: "&amp;", with: "&") }
    var byline: String { "by " + (author?.name ?? "Unknown") }
    var category: String { categories?.first?.name ?? "Patch" }
    var downloads: [File] {
        (files ?? []).filter { ["bin", "zip"].contains(($0.filename as NSString).pathExtension.lowercased()) }
    }
}

enum PatchStorage {
    struct Failure: LocalizedError {
        let message: String
        var errorDescription: String? { message }
        init(_ message: String) { self.message = message }
    }
    struct Results {
        let list: [CommunityPatch]
        let total, pages: Int
    }
    static let root = URL(string: "https://patchstorage.com/api/beta/patches/")!
    static let session = URLSession(configuration: .ephemeral)
    static let maxBytes = 32 * 1024 * 1024

    static func searchURL(_ query: String, page: Int) -> URL {
        var fields = [URLQueryItem(name: "page", value: String(page)), .init(name: "per_page", value: "12"),
                      .init(name: "platforms", value: "3003"), .init(name: "order", value: "desc"),
                      .init(name: "orderby", value: query.isEmpty ? "date" : "relevance")]
        if !query.isEmpty { fields.append(.init(name: "search", value: query)) }
        return root.appending(queryItems: fields)
    }

    private static func request(_ url: URL) async throws -> (Data, HTTPURLResponse) {
        guard url.scheme == "https", url.host == root.host else { throw Failure("Invalid PatchStorage URL.") }
        let (file, response) = try await session.download(from: url)
        guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
            throw Failure("PatchStorage returned HTTP \((response as? HTTPURLResponse)?.statusCode ?? 0).")
        }
        guard let size = try file.resourceValues(forKeys: [.fileSizeKey]).fileSize, size <= maxBytes else {
            throw Failure("This download exceeds 32 MB.")
        }
        return (try Data(contentsOf: file), http)
    }

    static func browse(_ query: String, page: Int) async throws -> Results {
        let (data, response) = try await request(searchURL(query, page: page))
        let patches = try JSONDecoder().decode([CommunityPatch].self, from: data)
        let count = Int(response.value(forHTTPHeaderField: "X-WP-Total") ?? "") ?? patches.count
        let pages = Int(response.value(forHTTPHeaderField: "X-WP-TotalPages") ?? "") ?? (count + 11) / 12
        return Results(list: patches, total: count, pages: max(1, pages))
    }

    static func details(_ id: Int) async throws -> CommunityPatch {
        let (data, _) = try await request(root.appending(path: "\(id)/"))
        let patch = try JSONDecoder().decode(CommunityPatch.self, from: data)
        guard patch.id == id else { throw Failure("PatchStorage returned a different patch.") }
        return patch
    }

    static func download(_ file: CommunityPatch.File) async throws -> Data {
        if let size = file.filesize, size > maxBytes { throw Failure("This upload exceeds 32 MB.") }
        return try await request(file.url).0
    }
}

struct ImportReport {
    var ids: [String] = []
    var added = 0
    var failures: [String] = []
    var summary: String {
        "\(added) imported · \(ids.count - added) already in library" + (failures.isEmpty ? "" : " · \(failures.count) skipped")
    }
}

extension PatchDecoder {
    func entries(_ data: Data, filename: String) throws -> [PatchEntry] {
        if filename.lowercased().hasSuffix(".zip") {
            return try JSONDecoder().decode([PatchEntry].self, from: PythonPatchBridge.importArchive(data))
        }
        return [PatchEntry(filename: filename, data: data)]
    }
}

extension PatchLibrary {
    func importPatches(_ data: Data, filename: String, community: CommunityPatch? = nil) async throws -> ImportReport {
        let entries = try await PatchDecoder.shared.entries(data, filename: filename)
        var report = ImportReport()
        for entry in entries {
            do {
                guard let bytes = entry.data else { throw PatchStorage.Failure("Unsupported or damaged patch file.") }
                let details = try await PatchDecoder.shared.decode(bytes)
                let notes = community.map {
                    "\($0.displayTitle) \($0.byline) · v\($0.revision ?? "—")\n\($0.url.absoluteString)\n\n\($0.content ?? $0.excerpt ?? "")"
                } ?? ""
                let result = try add(original: bytes, filename: (entry.filename as NSString).lastPathComponent,
                                     details: details, libraryTitle: entries.count == 1 ? community?.displayTitle : nil,
                                     notes: notes)
                report.ids.append(result.patch.id)
                if !result.duplicate { report.added += 1 }
            } catch { report.failures.append("\(entry.filename) · \(error.localizedDescription)") }
        }
        return report
    }
}

#if DEBUG
extension PatchLibrary {
    func communitySmokeTest() async {
        var result: [String: Any]
        do {
            let page = try await PatchStorage.browse("Reich", page: 1)
            let patch = try await PatchStorage.details(200876)
            guard !page.list.isEmpty, let file = patch.downloads.first else { throw PatchStorage.Failure("Missing file.") }
            let original = try await PatchStorage.download(file)
            let imported = try await importPatches(original, filename: file.filename, community: patch)
            guard let id = imported.ids.first, let saved = patches.first(where: { $0.id == id }) else {
                throw PatchStorage.Failure(imported.failures.joined())
            }
            let decoder = PatchDecoder.shared
            var history = PatchDraft(try await decoder.transaction(saved.original))
            let insert = PatchChange(op: "insert", key: "zoib:4", values: [0, 0, 0, 0, 0, 1, 1])
            history.commit(try await decoder.transaction(original, insert))
            let row = history.current.details.modules.count - 1
            let change = PatchChange(op: "options", row: row, values: [0, 0, 0, 0, 0, 1, 0])
            history.commit(try await decoder.transaction(history.current.data, change))
            history.undo()
            history.redo()
            let copy = try add(original: history.current.data, filename: "PS-edit.bin", details: history.current.details)
            let restored = PatchLibrary(directory: directory)
            guard restored.patches.count == 2, restored.patches.contains(where: { $0.original == original }),
                  copy.patch.details.modules.last?.type == "Sync LFO",
                  history.current.knobs.filter({ $0.module == row }).count == 1 else {
                throw PatchStorage.Failure("Edited patch verification failed.")
            }
            var testBank = SavedBank(id: UUID(), name: "PS", slots: Array(repeating: nil, count: 64), createdAt: Date())
            testBank.slots[0] = copy.patch.id
            let request = try BankExportRequest(bank: testBank, patches: restored.patches)
            let bank = try await decoder.exportBank(JSONEncoder().encode(request))
            let files = try await decoder.entries(bank, filename: "PS.zip")
            guard files.count == 64, files.first?.data == copy.patch.original else { throw PatchStorage.Failure("ZIP verification failed.") }
            result = ["passed": true, "modules": row + 1, "slots": files.count, "name": saved.title]
        } catch { result = ["passed": false, "error": String(describing: error)] }
        let url = URL.documentsDirectory.appending(path: "ps-smoke-test.json")
        try? JSONSerialization.data(withJSONObject: result).write(to: url, options: .atomic)
    }
}
#endif
