import Foundation

@main
struct BankImportTests {
    @MainActor static func main() throws {
        let root = URL.temporaryDirectory.appending(path: UUID().uuidString)
        let fm = FileManager.default
        defer { try? fm.removeItem(at: root) }
        let library = PatchLibrary(directory: root.appending(path: "Library"))
        let banks = BankStore(directory: root.appending(path: "Banks"))
        let details = PatchDetails(name: "Patch", pages: [], connectionCount: 0, estimatedCPU: 0, modules: [])
        func decode(_ bytes: Data) throws -> PatchDetails {
            guard bytes.first != 0 else { throw CocoaError(.fileReadCorruptFile) }
            return details
        }
        let empty = Data([9]) + Data(repeating: 0, count: 32767)
        let first = Data([13]) + Data(repeating: 0, count: 32767)
        let second = Data(repeating: 2, count: 32768)
        let existing = try library.add(original: first, filename: "saved.bin", details: details,
                                       libraryTitle: "Keep", notes: "My notes").patch
        let folder = root.appending(path: "A__Test-Bank")
        for sub in ["nested", ".hidden", "__MACOSX"] {
            try fm.createDirectory(at: folder.appending(path: sub), withIntermediateDirectories: true)
        }
        for file in ["nested/063_end.BIN", "000_b.bin", "064_invalid.bin", "01_short.bin",
                     ".hidden/001_ignore.bin", "__MACOSX/002_ignore.bin", "003_other.wav"] {
            try first.write(to: folder.appending(path: file))
        }
        try fm.createSymbolicLink(at: folder.appending(path: "005_link.bin"),
                                  withDestinationURL: folder.appending(path: "000_b.bin"))
        try Data(repeating: 0, count: 32768).write(to: folder.appending(path: "000_a.bin"))
        try empty.write(to: folder.appending(path: "001_zoia_.bin"))
        try second.write(to: folder.appending(path: "000_c.bin"))
        try second.write(to: folder.appending(path: "032_mid.bin"))
        let entries = try BankImport.folderEntries(folder)
        let plan = try BankImport(name: folder.lastPathComponent, entries: entries, decode: decode)
        precondition(plan.skipped.count == 4 && plan.name == "A Test Bank")
        do {
            _ = try BankImport(name: "Empty", entries: [.init(filename: "003_pad.bin", data: empty),
                                                        .init(filename: "012_bad.bin", data: nil)], decode: decode)
            fatalError("Accepted an empty bank")
        } catch is BankError {}

        // Simulate a failed bank write after both reused and new patches have been processed.
        try fm.removeItem(at: banks.directory)
        do {
            _ = try banks.importBank(plan, into: library)
            fatalError("Expected bank write to fail")
        } catch is CocoaError {}
        precondition(banks.banks.isEmpty && library.patches.count == 1)
        precondition(PatchLibrary(directory: library.directory).patches.map(\.id) == [existing.id])
        try fm.createDirectory(at: banks.directory, withIntermediateDirectories: true)
        let bank = try banks.importBank(plan, into: library)
        precondition(bank.filledCount == 3 && bank.slots[0] == existing.id && bank.slots[63] == existing.id)
        precondition(bank.slots[32] == PatchLibrary.fingerprint(second))
        precondition(library.patches.count == 2 && library.patches.first?.notes == "My notes")
        let repeatBank = try banks.importBank(plan, into: library)
        precondition(repeatBank.id != bank.id && repeatBank.slots == bank.slots && library.patches.count == 2)
        print("Bank import tests passed")
    }
}
