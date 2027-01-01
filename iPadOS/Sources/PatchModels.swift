import Foundation

struct PatchDetails: Codable, Sendable {
    struct Module: Codable, Sendable, Identifiable {
        var id: Int { number }
        let number: Int
        let name: String
        let type: String
        let page: Int
        let positions: [Int]
        let color: String
        let parameters: [String: Double?]
        var options: [String: String]?
        var displayName: String { name.isEmpty ? type : name }
    }
    let name: String
    let pages: [String]
    let connectionCount: Int
    let estimatedCPU: Double
    let modules: [Module]

    // Absent on version-one library records decoded by earlier builds.
    var routing: Routing?
    struct Routing: Codable, Sendable {
        let cables: [Cable]
        let stars: [Star]
    }
    struct Endpoint: Codable, Sendable {
        let module: Int
        let jack: Int
        let label: String
        var jackName: String { label.isEmpty ? "Jack \(jack)" : label }
    }
    struct Cable: Codable, Sendable {
        let source: Endpoint
        let target: Endpoint
        let strengthRaw: Int
        var gain: String { String(format: "%.2f%%", Double(strengthRaw) / 100) }
    }
    struct Star: Codable, Sendable {
        let point: Endpoint
        let cc: Int?
        var assignment: String { cc.map { "CC \($0)" } ?? "Unassigned" }
    }

    func pageTitle(_ index: Int) -> String {
        guard pages.indices.contains(index), !pages[index].isEmpty else { return "Page \(index + 1)" }
        return pages[index]
    }
}

struct SavedPatch: Codable, Identifiable, Sendable {
    let id: String
    var title: String
    let filename: String
    let original: Data
    let details: PatchDetails
    let importedAt: Date
    var notes = ""
    var favorite = false

    func matches(_ query: String) -> Bool {
        let terms = query.split(whereSeparator: \.isWhitespace)
        let text = ([title, filename, details.name, notes] + details.pages + details.modules.flatMap { [$0.type, $0.name] }).joined(separator: " ")
        return terms.allSatisfy { text.localizedStandardContains(String($0)) }
    }
}

enum LibrarySort: String, CaseIterable, Identifiable {
    case newest = "Newest first"
    case title = "Title"
    var id: String { rawValue }
}
