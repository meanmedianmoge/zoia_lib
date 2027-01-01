import Foundation

enum TestFailure: Error { case failed(String) }
func check(_ condition: @autoclosure () -> Bool, _ message: String) throws {
    guard condition() else { throw TestFailure.failed(message) }
}

@main
struct BankTests {
    @MainActor static func main() throws {
        let root = URL.temporaryDirectory.appending(path: "ZOIABankTests-" + UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = BankStore(directory: root)
        let bank = try store.create(name: "Live Set")
        try check(bank.slots.count == 64 && bank.filledCount == 0, "New bank has 64 empty slots")
        try store.assign(patchID: "a", slot: 0, bankID: bank.id)
        try store.assign(patchID: "b", slot: 63, bankID: bank.id)
        try store.swap(0, 63, bankID: bank.id)
        try check(store.banks[0].slots[0] == "b" && store.banks[0].slots[63] == "a", "Occupied slots swap")
        try store.swap(63, 10, bankID: bank.id)
        try check(store.banks[0].slots[10] == "a" && store.banks[0].slots[63] == nil, "Move into empty slot")
        try check(store.uses(patchID: "a") && !store.uses(patchID: "c"), "Patch dependency check")
        let reopened = BankStore(directory: root)
        try check(reopened.startupError == nil && reopened.banks[0].slots == store.banks[0].slots, "Saved assignments survive reload")
        var renamed = reopened.banks[0]
        renamed.name = "Renamed Set"
        try reopened.update(renamed)
        try check(BankStore(directory: root).banks[0].name == "Renamed Set", "Rename persists")
        do {
            try reopened.assign(patchID: "x", slot: 64, bankID: bank.id)
            throw TestFailure.failed("Invalid slot should fail")
        } catch is BankError { }
        var malformed = renamed
        malformed.slots = []
        do {
            try reopened.update(malformed)
            throw TestFailure.failed("Malformed slots should fail")
        } catch is BankError { }
        try check(reopened.banks[0].slots.count == 64, "Rejected update leaves state intact")
        do {
            _ = try BankExportRequest(bank: renamed, patches: [])
            throw TestFailure.failed("Missing references must block export")
        } catch is BankError { }
        let corrupt = root.appending(path: "corrupt.json")
        try Data("broken".utf8).write(to: corrupt)
        let recovered = BankStore(directory: root)
        try check(recovered.banks.count == 1 && recovered.startupError != nil, "Corrupt record doesn't hide valid bank")
        try check(FileManager.default.fileExists(atPath: corrupt.path), "Corrupt bank retained")
        try recovered.assign(patchID: nil, slot: 10, bankID: bank.id)
        try check(!recovered.uses(patchID: "a"), "Clear removes dependency")
        try recovered.remove(recovered.banks[0])
        try check(BankStore(directory: root).banks.isEmpty, "Deletion persists")
        print("Bank tests passed: slots, swapping, moving, persistence, rename, dependencies, invalid updates, recovery, and deletion.")
    }
}
