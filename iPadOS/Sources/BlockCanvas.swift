import SwiftUI

struct BlockCanvas: View {
    let image: DraftImage
    let selectModule: (Int) -> Void
    let selectLink: ([Int]) -> Void
    @Environment(\.colorScheme) private var scheme
    @State private var zoom: CGFloat = 1
    @State private var filter = "All"
    private var dark: Bool { scheme == .dark }
    private func tint(_ audio: Bool) -> Color {
        if audio { return dark ? Color(red: 1, green: 0.69, blue: 0.28) : Color(red: 0.745, green: 0.337, blue: 0) }
        return dark ? Color(red: 0.33, green: 0.84, blue: 0.81) : Color(red: 0, green: 0.47, blue: 0.467)
    }

    var body: some View {
        let width = (image.nodes.map(\.x).max() ?? 0) + 204
        let height = (image.nodes.map(\.y).max() ?? 0) + 152
        VStack(spacing: 0) {
            HStack {
                Picker("Show cables", selection: $filter) {
                    ForEach(["All", "Audio", "CV"], id: \.self) { Text($0) }
                }.pickerStyle(.segmented).frame(maxWidth: 210)
                Spacer()
                Button("Zoom out", systemImage: "minus.magnifyingglass") { zoom = max(0.25, zoom - 0.25) }
                    .labelStyle(.iconOnly)
                Button("\(Int(zoom * 100))%") { zoom = 1 }.monospacedDigit()
                Button("Zoom in", systemImage: "plus.magnifyingglass") { zoom = min(3, zoom + 0.25) }
                    .labelStyle(.iconOnly)
            }.padding(12)
            Divider()
            GeometryReader { area in
                ScrollView([.horizontal, .vertical]) {
                    ZStack(alignment: .topLeading) {
                        ForEach(image.links.indices, id: \.self) { index in
                            let link = image.links[index]
                            if filter == "All" || filter == (link.audio ? "Audio" : "CV") {
                                cable(link)
                            }
                        }
                        ForEach(image.nodes, id: \.module) { node in
                            block(node).offset(x: node.x, y: node.y)
                        }
                    }
                    .frame(width: width - 72, height: height - 72, alignment: .topLeading)
                    .padding(36)
                    .scaleEffect(zoom, anchor: .topLeading)
                    .frame(width: width * zoom, height: height * zoom, alignment: .topLeading)
                    .frame(minWidth: area.size.width, minHeight: area.size.height)
                }
            }
            .background(dark ? Color(red: 0.161, green: 0.18, blue: 0.204) : Color(red: 0.945, green: 0.953, blue: 0.961))
            Divider()
            HStack {
                Label("Audio", systemImage: "arrow.right").foregroundStyle(tint(true))
                Label("CV", systemImage: "arrow.right").foregroundStyle(tint(false))
                Spacer()
                Text("Tap a block or cable to inspect it. Drag to pan.")
            }.font(.footnote).padding(12)
        }
    }

    private func block(_ node: DraftImage.Node) -> some View {
        let module = image.details.modules[node.module]
        return Button { selectModule(node.module) } label: {
            VStack(spacing: 4) {
                Text(module.displayName).font(.system(size: 15, weight: .bold)).lineLimit(1)
                Text("P\(module.page + 1)    #\(module.number + 1)").font(.system(size: 13)).foregroundStyle(.secondary)
            }.padding(.horizontal, 5).frame(width: 132, height: 62)
                .background(dark ? Color(red: 0.25, green: 0.28, blue: 0.31) : .white)
                .overlay(alignment: .top) { Rectangle().fill(tint(node.audio)).frame(width: 120, height: 3) }
                .overlay(RoundedRectangle(cornerRadius: 5).stroke(Color.gray))
                .clipShape(RoundedRectangle(cornerRadius: 5))
        }.buttonStyle(.plain)
    }

    private func cable(_ link: DraftImage.Link) -> some View {
        let points = link.points.map { CGPoint(x: $0[0], y: $0[1]) }
        let end = points[points.count - 1], previous = points[points.count - 2]
        let angle = atan2(end.y - previous.y, end.x - previous.x)
        let path = Path { $0.addLines(points) }
        return ZStack(alignment: .topLeading) {
            path.stroke(tint(link.audio), style: StrokeStyle(lineWidth: 2.5, lineJoin: .round))
            Path { arrow in
                arrow.move(to: end)
                for offset: CGFloat in [-0.46, 0.46] {
                    arrow.addLine(to: CGPoint(x: end.x - 11 * cos(angle + offset), y: end.y - 11 * sin(angle + offset)))
                }
                arrow.closeSubpath()
            }.fill(tint(link.audio))
        }
        .contentShape(path.strokedPath(StrokeStyle(lineWidth: 30, lineJoin: .round)))
        .onTapGesture { selectLink(link.rows) }
        .accessibilityElement().accessibilityLabel("Edit \(link.rows.count) \(link.audio ? "audio" : "CV") cable(s)")
        .accessibilityAddTraits(.isButton)
    }
}
