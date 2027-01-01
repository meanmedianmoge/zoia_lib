import Foundation

actor PatchDecoder {
    static let shared = PatchDecoder()

    func transaction(_ data: Data, _ change: PatchChange? = nil) throws -> DraftImage {
        struct Request: Encodable {
            let data: Data
            let change: PatchChange?
        }
        let request = try JSONEncoder().encode(Request(data: data, change: change))
        return try JSONDecoder().decode(DraftImage.self, from: PythonPatchBridge.editPatch(request))
    }

    func exportBank(_ payload: Data) throws -> Data {
        try PythonPatchBridge.exportBank(payload)
    }

    func decode(_ data: Data) throws -> PatchDetails {
        let json = try PythonPatchBridge.decodePatch(data)
        return try JSONDecoder().decode(PatchDetails.self, from: json)
    }
}

extension PatchDecoder {
    func readBank(at url: URL) throws -> BankImport {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        var error: NSError?
        var result: Result<[PatchEntry], Error>?
        let folder = try url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory == true
        NSFileCoordinator().coordinate(readingItemAt: url, options: [], error: &error) { source in
            result = Result {
                if folder { return try BankImport.folderEntries(source) }
                guard (try source.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0) <= 32 * 1024 * 1024 else {
                    throw BankError.message("Choose a ZIP under 32 MB.")
                }
                return try entries(Data(contentsOf: source), filename: url.lastPathComponent)
            }
        }
        if let error { throw error }
        guard let result else { throw CocoaError(.fileReadUnknown) }
        return try BankImport(name: (folder ? url : url.deletingPathExtension()).lastPathComponent,
                              entries: result.get(), decode: decode)
    }
}
