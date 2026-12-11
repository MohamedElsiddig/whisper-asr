// P12 N2 QA: a server-chosen export name (Content-Disposition) can never leave ~/Downloads or overwrite a file.
@testable import DictateConsole
import DictateCore
import Foundation
import Testing

@Suite("console download names")
struct ConsoleDownloadQATests {
    struct Named: HTTPTransport {
        let disposition: String
        func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
            HTTPResponse(status: 200, headers: ["Content-Disposition": disposition], body: Data("x".utf8))
        }
    }

    @Test func oddServerNamesStayInTheDownloadsFolderAndNeverOverwrite() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("dl-qa-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let heads = [
            #"attachment; filename="../../etc/passwd""#, #"attachment; filename="/abs/path.txt""#, #"attachment; filename="a\"b.txt""#,
            "attachment; filename*=UTF-8''..%2F..%2Fx.txt", "attachment; filename*=UTF-8''%2E%2E", "attachment; filename*=UTF-8''",
            "attachment; filename*=UTF-8''%D8%A7%D8%AC%D8%AA%D9%85%D8%A7%D8%B9.txt",
            #"attachment; filename="..""#, #"attachment; filename=".hidden""#, #"attachment; filename="a:b\c.txt""#, "inline",
        ]
        for h in heads {
            let api = ConsoleAPI(appURL: "http://127.0.0.1:1", password: "", clientID: "qa", transport: Named(disposition: h))
            let e = try await api.export("job-1", "txt")
            for _ in 0..<2 {                                              // the second save of the same name must not overwrite
                let url = HistoryFiles.freeURL(in: dir, name: e.fileName ?? "fallback.m4a", ext: "txt")
                #expect(url.deletingLastPathComponent().standardizedFileURL.path == dir.standardizedFileURL.path, "\(h) -> \(url.path)")
                #expect(!FileManager.default.fileExists(atPath: url.path))
                try? Data("saved".utf8).write(to: url)
            }
        }
        let made = try FileManager.default.contentsOfDirectory(atPath: dir.path)
        #expect(made.count == heads.count * 2, "every save made its own file: \(made)")
    }
}
