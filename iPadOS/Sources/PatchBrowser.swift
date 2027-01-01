import SwiftUI

private let chrome = Color(uiColor: .systemGray5)
private let frameColor = Color(uiColor: .opaqueSeparator)
private let panel = Color(uiColor: .secondarySystemGroupedBackground)
private let canvas = Color(uiColor: .systemGroupedBackground)

struct PatchBrowser: View {
    let open: (String) -> Void
    @State private var search = ""
    @State private var query = ""
    @State private var page = 1
    @State private var results: PatchStorage.Results?
    @State private var selection: CommunityPatch?
    @State private var error: String?
    @State private var request = UUID()

    private func load(_ newPage: Int, query: String) {
        self.query = query
        page = newPage
        request = UUID()
    }

    var body: some View {
        GeometryReader { area in
            ScrollViewReader { scroll in
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        Text("Browse PatchStorage").font(.title2.bold()).id("heading")
                        Text("Explore public patches and save compatible binaries directly into your local library.")
                            .font(.subheadline).foregroundStyle(.secondary)
                        HStack {
                            Image(systemName: "magnifyingglass")
                            TextField("Search patches, sounds, or authors…", text: $search)
                                .textFieldStyle(.roundedBorder).submitLabel(.search).onSubmit { submit() }
                            Button("Search") { submit() }.buttonStyle(.bordered)
                            if let results { Text("\(results.total) results").font(.caption.monospacedDigit()) }
                        }.padding(8).background(chrome).border(frameColor)
                        if let error {
                            Text(error)
                            Button("Try again") { request = UUID() }
                        } else if let results {
                            if results.list.isEmpty { Text("No patches matched that search.") }
                            let columns = area.size.width >= 810 ? 3 : area.size.width >= 540 ? 2 : 1
                            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 18), count: columns), spacing: 18) {
                                ForEach(results.list) { patch in
                                    Button { selection = patch } label: { CommunityCard(patch: patch) }.buttonStyle(.plain)
                                }
                            }
                            HStack {
                                Button("← Previous") { load(page - 1, query: query) }.disabled(page <= 1)
                                Spacer()
                                Text("Page \(page) of \(results.pages)").monospacedDigit()
                                Spacer()
                                Button("Next →") { load(page + 1, query: query) }.disabled(page >= results.pages)
                            }.buttonStyle(.bordered)
                        } else { ProgressView("Loading community patches…").frame(maxWidth: .infinity).padding(40) }
                        Link("Patch data and files provided by PatchStorage ↗",
                             destination: URL(string: "https://patchstorage.com/platform/zoia/")!).font(.footnote)
                    }.padding(20).frame(maxWidth: 1150)
                }.onChange(of: request) { scroll.scrollTo("heading", anchor: .top) }
            }
        }
        .background(canvas)
        .task(id: request) {
            error = nil
            results = nil
            do {
                let response = try await PatchStorage.browse(query, page: page)
                try Task.checkCancellation()
                results = response
                #if DEBUG
                if CommandLine.arguments.contains("--ps-detail") { selection = response.list.first }
                #endif
            } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
        }
        .sheet(item: $selection) { patch in
            CommunityDetail(id: patch.id) { id in selection = nil; open(id) }
        }
    }

    private func submit() { load(1, query: search.trimmingCharacters(in: .whitespacesAndNewlines)) }
}

private struct Artwork: View {
    let url: URL?
    var body: some View {
        GeometryReader { area in
            AsyncImage(url: url?.scheme == "https" ? url : nil) { phase in
                if let image = phase.image { image.resizable().scaledToFill() }
                else { Text("ZOIA").font(.title.monospaced().bold()).foregroundStyle(.white) }
            }.frame(width: area.size.width, height: area.size.height).clipped()
        }.background(Color(red: 0.267, green: 0.282, blue: 0.318))
    }
}

private struct CommunityCard: View {
    let patch: CommunityPatch
    var body: some View {
        VStack(spacing: 0) {
            Artwork(url: patch.artwork?.thumbnail_url).frame(height: 132)
            VStack(alignment: .leading, spacing: 6) {
                Text(patch.category.uppercased()).font(.caption2.monospaced()).foregroundStyle(Color.accentColor)
                Text(patch.displayTitle).font(.headline).lineLimit(1)
                Text(patch.byline).font(.caption.monospaced()).foregroundStyle(.secondary).lineLimit(1)
                Text(patch.excerpt ?? "No description provided.").font(.footnote)
                    .lineLimit(3, reservesSpace: true).foregroundStyle(.secondary)
                Divider()
                HStack {
                    Label("\(patch.download_count ?? 0)", systemImage: "arrow.down")
                    Label("\(patch.like_count ?? 0)", systemImage: "heart")
                    Spacer()
                    Text("v\(patch.revision ?? "—")")
                }.font(.caption.monospaced()).foregroundStyle(.secondary)
            }.padding(10)
        }.background(panel).border(frameColor).contentShape(Rectangle())
    }
}

private struct CommunityDetail: View {
    let id: Int
    let open: (String) -> Void
    @EnvironmentObject private var library: PatchLibrary
    @Environment(\.dismiss) private var dismiss
    @State private var patch: CommunityPatch?
    @State private var fileID: Int?
    @State private var report: ImportReport?
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        ScrollView {
            if let patch {
                Artwork(url: patch.artwork?.url).frame(height: 250)
                VStack(alignment: .leading, spacing: 14) {
                    Text(patch.category.uppercased()).font(.caption.monospaced()).foregroundStyle(Color.accentColor)
                    Text(patch.displayTitle).font(.title2.bold())
                    Text("\(patch.byline) · Revision \(patch.revision ?? "—")").font(.caption.monospaced())
                    HStack(spacing: 1) {
                        stat("Downloads", patch.download_count)
                        stat("Likes", patch.like_count)
                        stat("Views", patch.view_count)
                    }.background(frameColor).border(frameColor)
                    Text(patch.content ?? patch.excerpt ?? "No description provided.").font(.subheadline).textSelection(.enabled)
                    Text((patch.tags ?? []).prefix(10).map(\.name).joined(separator: "  ·  ")).font(.caption.monospaced())
                    if patch.downloads.count > 1 {
                        Picker("File", selection: $fileID) {
                            ForEach(patch.downloads) { file in Text(file.filename).tag(Optional(file.id)) }
                        }.onChange(of: fileID) { report = nil; error = nil }.disabled(busy)
                    }
                    if let report {
                        Text(report.summary)
                        ForEach(report.failures.prefix(5), id: \.self) { Text($0).font(.caption) }
                    }
                }.padding(24)
            } else if error == nil { ProgressView("Loading…").padding(100) }
            if let error { Text(error).foregroundStyle(.red).padding() }
        }
        .safeAreaInset(edge: .bottom) {
            if let patch {
                HStack {
                    if let saved = report?.ids.first {
                        Button("Open in library") { open(saved) }.buttonStyle(.borderedProminent)
                    } else if let file = patch.downloads.first(where: { $0.id == fileID }) {
                        Button(busy ? "Downloading…" : "Add to local library") { save(patch, file) }
                            .buttonStyle(.borderedProminent).disabled(busy)
                    } else { Text("No compatible .bin or .zip file.") }
                    Spacer()
                    if patch.url.scheme == "https" { Link("View on PatchStorage ↗", destination: patch.url) }
                }.padding().background(chrome)
            }
        }
        .overlay(alignment: .topLeading) {
            Button("Close", systemImage: "xmark.circle.fill") { dismiss() }
                .labelStyle(.iconOnly).font(.title).foregroundStyle(.white, .black.opacity(0.65)).padding().disabled(busy)
        }
        .interactiveDismissDisabled(busy)
        .background(canvas)
        .task {
            do {
                let data = try await PatchStorage.details(id)
                fileID = data.downloads.first?.id
                patch = data
            } catch { self.error = error.localizedDescription }
        }
    }

    private func stat(_ label: String, _ value: Int?) -> some View {
        VStack { Text("\(value ?? 0)").bold(); Text(label.uppercased()).font(.caption2.monospaced()) }
            .padding(10).frame(maxWidth: .infinity).background(panel)
    }

    private func save(_ patch: CommunityPatch, _ file: CommunityPatch.File) {
        busy = true
        error = nil
        Task {
            defer { busy = false }
            do {
                let data = try await PatchStorage.download(file)
                report = try await library.importPatches(data, filename: file.filename, community: patch)
            } catch { self.error = error.localizedDescription }
        }
    }
}
