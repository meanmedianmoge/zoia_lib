import Foundation

struct PatchEntry: Decodable, Sendable {
    let filename: String
    let data: Data?
}

struct BankImport: Sendable {
    struct Assignment: Sendable {
        let slot: Int
        let filename: String
        let data: Data
        let details: PatchDetails
    }

    let name: String
    private(set) var assignments: [Assignment] = []
    private(set) var skipped: [String] = []

    init(name: String, entries: [PatchEntry], decode: (Data) throws -> PatchDetails) throws {
        self.name = name.replacingOccurrences(of: "[_-]+", with: " ", options: .regularExpression)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        // The desktop exporter pads unused slots with this exact binary.
        let blank = Data([9]) + Data(repeating: 0, count: 32767)
        var occupied = Set<Int>()
        for entry in entries {
            let file = entry.filename
            guard file.lowercased().hasSuffix(".bin") else { continue }
            guard file.range(of: "^[0-9]{3}_", options: .regularExpression) != nil,
                  let slot = Int(file.prefix(3)), slot < 64 else {
                skipped.append("\(file) — expected 000_ through 063_")
                continue
            }
            if entry.data == blank { continue }
            guard !occupied.contains(slot) else {
                skipped.append("\(file) — duplicate slot")
                continue
            }
            guard let data = entry.data, data.count == 32768, let details = try? decode(data) else {
                skipped.append("\(file) — unreadable patch")
                continue
            }
            occupied.insert(slot)
            assignments.append(Assignment(slot: slot, filename: file, data: data, details: details))
        }
        guard !assignments.isEmpty else {
            throw BankError.message("No usable patches found. Choose a bank with numbered .bin files such as 000_zoia_Bass.bin through 063_zoia_Lead.bin.")
        }
    }

    static func folderEntries(_ folder: URL) throws -> [PatchEntry] {
        let keys: Set<URLResourceKey> = [.isSymbolicLinkKey, .isRegularFileKey, .fileSizeKey]
        var failure: Error?
        guard let files = FileManager.default.enumerator(at: folder, includingPropertiesForKeys: Array(keys),
            options: [.skipsHiddenFiles, .skipsPackageDescendants], errorHandler: { _, error in
                failure = error
                return false
            }) else { throw CocoaError(.fileReadUnknown) }
        var urls: [URL] = []
        for case let url as URL in files {
            if url.lastPathComponent == "__MACOSX" { files.skipDescendants(); continue }
            guard url.pathExtension.lowercased() == "bin" else { continue }
            let values = try url.resourceValues(forKeys: keys)
            guard values.isRegularFile == true, values.isSymbolicLink != true else { continue }
            guard urls.count < 256 else { throw BankError.message("Choose a folder with at most 256 patch files.") }
            urls.append(url)
        }
        if let failure { throw failure }
        return urls.sorted { $0.path < $1.path }.map { url in
            let size = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize
            return PatchEntry(filename: url.lastPathComponent, data: size == 32768 ? try? Data(contentsOf: url) : nil)
        }
    }
}

extension BankStore {
    func importBank(_ plan: BankImport, into library: PatchLibrary) throws -> SavedBank {
        var added: [SavedPatch] = []
        var slots = [String?](repeating: nil, count: 64)
        do {
            for item in plan.assignments {
                let result = try library.add(original: item.data, filename: item.filename, details: item.details)
                if !result.duplicate { added.append(result.patch) }
                slots[item.slot] = result.patch.id
            }
            return try create(name: plan.name.isEmpty ? "Imported bank \(banks.count + 1)" : plan.name, slots: slots)
        } catch {
            for patch in added { try? library.remove(patch) }
            throw error
        }
    }
}
