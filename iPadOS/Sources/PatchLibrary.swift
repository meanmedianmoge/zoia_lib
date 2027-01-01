import Foundation
import Combine
import CryptoKit

@MainActor
final class PatchLibrary: ObservableObject {
    @Published private(set) var patches: [SavedPatch] = []
    @Published var startupError: String?
    let directory: URL

    private struct Record: Codable {
        let version: Int
        let patch: SavedPatch
    }

    init(directory: URL? = nil) {
        self.directory = directory ?? URL.applicationSupportDirectory.appending(path: "PatchLibrary", directoryHint: .isDirectory)
        do {
            try FileManager.default.createDirectory(at: self.directory, withIntermediateDirectories: true)
            var failed = 0
            for file in try FileManager.default.contentsOfDirectory(at: self.directory, includingPropertiesForKeys: nil)
                .filter({ $0.pathExtension == "json" }) {
                do {
                    let record = try JSONDecoder().decode(Record.self, from: Data(contentsOf: file))
                    guard record.version == 1, file.deletingPathExtension().lastPathComponent == record.patch.id,
                          Self.fingerprint(record.patch.original) == record.patch.id else {
                        throw CocoaError(.fileReadCorruptFile)
                    }
                    patches.append(record.patch)
                } catch { failed += 1 }
            }
            if failed > 0 {
                startupError = "\(failed) saved patch record(s) couldn’t be opened. Their files have been kept in the library."
            }
        } catch { startupError = "Couldn’t open the local library: \(error.localizedDescription)" }
    }

    static func fingerprint(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    @discardableResult
    func add(original: Data, filename: String, details: PatchDetails, libraryTitle: String? = nil, notes: String = "") throws -> (patch: SavedPatch, duplicate: Bool) {
        let id = Self.fingerprint(original)
        if let existing = patches.first(where: { $0.id == id }) { return (existing, true) }
        let title = (libraryTitle ?? details.name).trimmingCharacters(in: .whitespacesAndNewlines)
        let patch = SavedPatch(id: id, title: title.isEmpty ? URL(fileURLWithPath: filename).deletingPathExtension().lastPathComponent : title,
                               filename: filename, original: original, details: details, importedAt: Date(), notes: notes)
        try persist(patch)
        patches.append(patch)
        return (patch, false)
    }

    func update(_ patch: SavedPatch) throws {
        guard let index = patches.firstIndex(where: { $0.id == patch.id }) else { throw CocoaError(.fileNoSuchFile) }
        try persist(patch)
        patches[index] = patch
    }

    func remove(_ patch: SavedPatch) throws {
        try FileManager.default.removeItem(at: directory.appending(path: patch.id + ".json"))
        patches.removeAll { $0.id == patch.id }
    }

    func visible(query: String, favoritesOnly: Bool, sort: LibrarySort) -> [SavedPatch] {
        patches.filter { (!favoritesOnly || $0.favorite) && $0.matches(query) }
            .sorted {
                switch sort {
                case .newest: return $0.importedAt > $1.importedAt
                case .title:
                    let comparison = $0.title.localizedStandardCompare($1.title)
                    return comparison == .orderedSame ? $0.id < $1.id : comparison == .orderedAscending
                }
            }
    }

    private func persist(_ patch: SavedPatch) throws {
        let data = try JSONEncoder().encode(Record(version: 1, patch: patch))
        try data.write(to: directory.appending(path: patch.id + ".json"), options: .atomic)
    }
}
