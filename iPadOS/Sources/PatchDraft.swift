import Foundation

struct PatchChange: Encodable, Sendable {
    let op: String
    var row: Int?
    var name: String?
    var color: String?
    var knobs: [String: Int]?
    var source: String?
    var target: String?
    var raw: Int?
    var page: Int?
    var position: Int?
    var stars: [String: Int]?
    var key: String?
    var values: [Int]?
    var donor: Data?
    var extended: Bool?
}

struct DraftImage: Decodable, Sendable {
    static let empty: Data = {
        var bytes = Data(repeating: 0, count: 32768)
        bytes[0] = 13
        bytes[28] = 1
        let title = Data("Untitled patch".utf8)
        bytes.replaceSubrange(4..<(4 + title.count), with: title)
        return bytes
    }()

    struct Node: Decodable, Sendable {
        let module: Int
        let x, y: CGFloat
        let audio: Bool
    }
    struct Link: Decodable, Sendable {
        let rows: [Int]
        let points: [[CGFloat]]
        let audio: Bool
    }
    struct Port: Decodable, Sendable {
        let module: Int
        let key, label, kind: String
    }
    struct Knob: Decodable, Sendable {
        let module, index, raw: Int
        let jack: Int?
        let label: String
    }
    struct Configuration: Decodable, Sendable {
        let id: String
        let values: [Int]
    }
    let configurations: [Configuration?]
    let data: Data
    let details: PatchDetails
    let editable: Bool
    let nodes: [Node]
    let links: [Link]
    let ports: [Port]
    let knobs: [Knob]
    var cables: [PatchDetails.Cable] { details.routing?.cables ?? [] }
    func endpoint(_ point: PatchDetails.Endpoint) -> String {
        "#\(point.module + 1) \(details.modules[point.module].displayName) · \(point.jackName)"
    }
}

struct PatchDraft {
    private(set) var current: DraftImage
    private(set) var past: [DraftImage] = []
    private(set) var future: [DraftImage] = []

    init(_ image: DraftImage) { current = image }

    mutating func commit(_ next: DraftImage) {
        guard next.data != current.data else { return }
        past.append(current)
        if past.count > 64 { past.removeFirst() }
        current = next
        future.removeAll()
    }

    mutating func undo() {
        guard let previous = past.popLast() else { return }
        future.append(current)
        current = previous
    }

    mutating func redo() {
        guard let next = future.popLast() else { return }
        past.append(current)
        current = next
    }
}

extension DraftImage {
    func differences(from original: DraftImage) -> [String] {
        func lines(_ image: DraftImage) -> [String] {
            var text = image.details.pages.enumerated().map { "Page \($0.offset + 1) · \($0.element)" }
            for m in image.details.modules {
                let opts = (m.options ?? [:]).sorted { $0.key < $1.key }.map { "\($0.key) \($0.value)" }.joined(separator: ", ")
                text.append("#\(m.id + 1) \(m.type) · \(m.name) · \(m.color) · P\(m.page + 1) pad \((m.positions.first ?? -1) + 1) · \(opts)")
            }
            text += image.knobs.map { "#\($0.module + 1) \($0.label) · \($0.raw)" }
            text += image.cables.enumerated().map { i, c in
                "Cable \(i + 1) · \(image.endpoint(c.source)) → \(image.endpoint(c.target)) · \(c.gain)"
            }
            text += (image.details.routing?.stars ?? []).enumerated().map { i, star in
                "Star \(i + 1) · \(image.endpoint(star.point)) · \(star.assignment)"
            }
            return text
        }
        let before = lines(original), after = lines(self)
        let a = Set(before), b = Set(after)
        return before.filter { !b.contains($0) }.map { "− " + $0 } + after.filter { !a.contains($0) }.map { "+ " + $0 }
    }
}
