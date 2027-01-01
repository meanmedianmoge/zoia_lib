import Foundation
import Combine

struct SavedBank: Codable, Identifiable, Sendable {
    let id: UUID
    var name: String
    var slots: [String?]
    let createdAt: Date
    var filledCount: Int { slots.compactMap { $0 }.count }
}

struct BankExportRequest: Encodable, Sendable {
    struct Entry: Encodable, Sendable { let slot: Int; let filename: String; let data: Data }
    let name: String
    let entries: [Entry]

    init(bank: SavedBank, patches: [SavedPatch]) throws {
        name = bank.name
        entries = try bank.slots.enumerated().compactMap { index, id in
            guard let id else { return nil }
            guard let patch = patches.first(where: { $0.id == id }) else {
                throw BankError.message("Slot \(String(format: "%03d", index)) refers to a patch that is no longer available. Replace or clear that slot before exporting.")
            }
            return Entry(slot: index, filename: patch.filename, data: patch.original)
        }
    }
}

enum BankError: LocalizedError {
    case message(String)
    var errorDescription: String? { switch self { case .message(let text): return text } }
}

@MainActor
final class BankStore: ObservableObject {
    @Published private(set) var banks: [SavedBank] = []
    @Published var startupError: String?
    let directory: URL
    private struct Record: Codable { let version: Int; let bank: SavedBank }

    init(directory: URL? = nil) {
        self.directory = directory ?? URL.applicationSupportDirectory.appending(path: "Banks", directoryHint: .isDirectory)
        do {
            try FileManager.default.createDirectory(at: self.directory, withIntermediateDirectories: true)
            var failures = 0
            for file in try FileManager.default.contentsOfDirectory(at: self.directory, includingPropertiesForKeys: nil)
                .filter({ $0.pathExtension == "json" }) {
                do {
                    let record = try JSONDecoder().decode(Record.self, from: Data(contentsOf: file))
                    guard record.version == 1, record.bank.slots.count == 64,
                          file.deletingPathExtension().lastPathComponent == record.bank.id.uuidString else { throw CocoaError(.fileReadCorruptFile) }
                    banks.append(record.bank)
                } catch { failures += 1 }
            }
            if failures > 0 { startupError = "\(failures) bank record(s) couldn’t be opened. Their files have been kept." }
        } catch { startupError = "Couldn’t open banks: \(error.localizedDescription)" }
    }

    @discardableResult
    func create(name: String, slots: [String?] = Array(repeating: nil, count: 64)) throws -> SavedBank {
        let bank = SavedBank(id: UUID(), name: name, slots: slots, createdAt: Date())
        try persist(bank)
        banks.append(bank)
        return bank
    }

    func update(_ bank: SavedBank) throws {
        guard let index = banks.firstIndex(where: { $0.id == bank.id }) else { throw CocoaError(.fileNoSuchFile) }
        try persist(bank)
        banks[index] = bank
    }

    func assign(patchID: String?, slot: Int, bankID: UUID) throws {
        guard var bank = banks.first(where: { $0.id == bankID }), bank.slots.indices.contains(slot) else { throw BankError.message("Choose a slot from 000 to 063.") }
        bank.slots[slot] = patchID
        try update(bank)
    }

    func swap(_ source: Int, _ destination: Int, bankID: UUID) throws {
        guard var bank = banks.first(where: { $0.id == bankID }), bank.slots.indices.contains(source), bank.slots.indices.contains(destination) else { throw BankError.message("Choose slots from 000 to 063.") }
        bank.slots.swapAt(source, destination)
        try update(bank)
    }

    func remove(_ bank: SavedBank) throws {
        try FileManager.default.removeItem(at: directory.appending(path: bank.id.uuidString + ".json"))
        banks.removeAll { $0.id == bank.id }
    }

    func uses(patchID: String) -> Bool { banks.contains { $0.slots.contains(patchID) } }

    private func persist(_ bank: SavedBank) throws {
        guard bank.slots.count == 64, !bank.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { throw BankError.message("A bank needs a name and exactly 64 slots.") }
        try JSONEncoder().encode(Record(version: 1, bank: bank))
            .write(to: directory.appending(path: bank.id.uuidString + ".json"), options: .atomic)
    }
}
