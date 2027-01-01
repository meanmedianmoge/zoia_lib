import Foundation

enum CheckFailure: Error { case failed(String) }
func check(_ condition: @autoclosure () -> Bool, _ message: String) throws {
    guard condition() else { throw CheckFailure.failed(message) }
}

@main
struct LibraryTests {
    @MainActor
    static func main() throws {
        let root = URL.temporaryDirectory.appending(path: "ZOIALibraryTests-" + UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = PatchLibrary(directory: root)
        let details = PatchDetails(name: "Test Patch", pages: ["Main"], connectionCount: 0, estimatedCPU: 0.5,
                                   modules: [.init(number: 0, name: "Oscillator", type: "VCO", page: 0,
                                                   positions: [0, 1], color: "Blue", parameters: ["frequency": 0.5])])
        let legacy = try JSONDecoder().decode(PatchDetails.self, from: JSONEncoder().encode(details))
        try check(legacy.routing == nil && legacy.modules.first?.options == nil, "Older previews remain readable")
        let point = PatchDetails.Endpoint(module: 0, jack: 6, label: "")
        let cable = PatchDetails.Cable(source: point, target: point, strengthRaw: -3751)
        try check(cable.gain == "-37.51%" && point.jackName == "Jack 6", "Precise gain and unknown jack")
        try check(PatchDetails.Star(point: point, cc: 0).assignment == "CC 0", "CC zero is assigned")
        try check(PatchDetails.Star(point: point, cc: nil).assignment == "Unassigned", "No CC")
        let bytes = Data([0, 1, 2, 255])
        let first = try store.add(original: bytes, filename: "test.bin", details: details)
        try check(!first.duplicate && store.patches.count == 1, "Initial import")
        var edited = first.patch
        edited.title = "A Favorite"
        edited.favorite = true
        edited.notes = "A warm pad for live sets"
        try store.update(edited)
        let duplicate = try store.add(original: bytes, filename: "different-name.bin", details: details)
        try check(duplicate.duplicate && store.patches.count == 1, "Content-based duplicate detection")
        try check(duplicate.patch.notes == edited.notes && duplicate.patch.title == edited.title, "Duplicate preserves metadata")
        let second = try store.add(original: Data([9, 8, 7]), filename: "second.bin", details: details)
        try check(store.visible(query: "warm pad", favoritesOnly: true, sort: .title).map(\.id) == [first.patch.id], "Search and favorite filtering")
        try check(store.visible(query: "VCO", favoritesOnly: false, sort: .title).count == 2, "Module-type search")
        try check(store.visible(query: "", favoritesOnly: true, sort: .newest).count == 1, "Favorites only")
        try check(store.visible(query: "", favoritesOnly: false, sort: .title).first?.title == "A Favorite", "Title sorting")
        try check(store.visible(query: "Main Oscillator", favoritesOnly: false, sort: .title).count == 2, "Page and module search")
        let copy = try store.add(original: Data([1, 2, 3]), filename: "test-edit.bin",
                                 details: details, libraryTitle: "A Favorite (Edit)").patch
        let withCopy = PatchLibrary(directory: root)
        try check(withCopy.patches.first { $0.id == copy.id }?.title == "A Favorite (Edit)", "Edited copy title")
        try check(withCopy.patches.first { $0.id == first.patch.id }?.original == bytes, "Original survives editing")
        try store.remove(copy)
        let reopened = PatchLibrary(directory: root)
        try check(reopened.startupError == nil && reopened.patches.count == 2, "Reload persisted library")
        let restored = reopened.patches.first { $0.id == first.patch.id }!
        try check(restored.original == bytes && restored.notes == edited.notes && restored.favorite, "Original bytes and metadata survive reload")
        try check(restored.details.modules[0].parameters["frequency"] == 0.5, "Decoded parameter cache survives reload")
        let corrupt = root.appending(path: "corrupt.json")
        try Data("broken".utf8).write(to: corrupt)
        let recovered = PatchLibrary(directory: root)
        try check(recovered.patches.count == 2 && recovered.startupError != nil, "Corrupt record doesn't hide valid patches")
        try check(FileManager.default.fileExists(atPath: corrupt.path), "Corrupt record retained for recovery")
        try recovered.remove(second.patch)
        try check(PatchLibrary(directory: root).patches.count == 1, "Removal persists")
        // A storage failure must leave the current library state unchanged.
        let badPath = root.appending(path: "not-a-folder")
        try Data([1]).write(to: badPath)
        let unavailable = PatchLibrary(directory: badPath)
        do {
            _ = try unavailable.add(original: bytes, filename: "test.bin", details: details)
            throw CheckFailure.failed("Write failure should throw")
        } catch is CocoaError { }
        try check(unavailable.patches.isEmpty, "Failed import doesn't publish an unsaved patch")
        print("Library tests passed: persistence, original bytes, metadata, duplicates, search, favorites, sorting, recovery, removal, and write failure.")
    }
}
