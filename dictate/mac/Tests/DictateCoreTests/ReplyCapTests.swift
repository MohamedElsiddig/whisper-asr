// URLSessionTransport reads at most maxReplyBytes of a reply (Linux: 4 MB), over loopback to the fake app.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

@Suite("reply size cap (loopback HTTP)", .serialized)
struct ReplyCapTests {
    func request(_ url: String, _ path: String) -> HTTPRequest {
        HTTPRequest(method: "POST", url: URL(string: url + path)!, headers: ["Content-Type": "application/json"],
                    body: Data("{}".utf8), timeout: 10)
    }

    @Test func defaultCapIsFourMegabytesLikeLinux() {
        #expect(URLSessionTransport.defaultMaxReplyBytes == 4 * 1024 * 1024)
        #expect(URLSessionTransport.shared.maxReplyBytes == 4 * 1024 * 1024)
    }

    @Test func aSmallReplyIsReturnedWhole() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let resp = try await URLSessionTransport(maxReplyBytes: 1000).send(request(url, "/v1/text/translate"))
        #expect(resp.status == 200)
        #expect(String(decoding: resp.body, as: UTF8.self) == #"{"text":"texte traduit"}"#)
        #expect(resp.header("content-type") == "application/json")
    }

    @Test func aLargeReplyIsCutAtTheCap() async throws {
        let app = FakeApp()
        app.update { $0.translateBody = String(repeating: "x", count: 300_000) }
        let url = try await app.start()
        defer { app.stop() }
        let resp = try await URLSessionTransport(maxReplyBytes: 1000).send(request(url, "/v1/text/translate"))
        #expect(resp.status == 200 && resp.body.count == 1000)
        #expect(resp.body.allSatisfy { $0 == UInt8(ascii: "x") })
    }

    @Test func aRunawayTranscriptReplyEndsAsNoText() async throws {
        let app = FakeApp()
        // 5 MB of valid-looking JSON: cut at 4 MB it no longer parses (Linux: json.loads fails the same way).
        app.update { $0.audioBody = #"{"text": ""# + String(repeating: "a", count: 5 * 1024 * 1024) + #""}"# }
        let url = try await app.start()
        defer { app.stop() }
        var c = DictateConfig()
        c.appURL = url
        let client = AppClient(config: c, transport: URLSessionTransport())
        await #expect(throws: DictateError.noText) { try await client.transcribe(Data([1, 2, 3])) }
    }

    @Test func manyRequestsOnOneTransportStayApart() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let t = URLSessionTransport(maxReplyBytes: 64)
        let bodies = try await withThrowingTaskGroup(of: Int.self) { group in
            for _ in 0..<8 { group.addTask { try await t.send(self.request(url, "/v1/text/translate")).body.count } }
            var all: [Int] = []
            for try await n in group { all.append(n) }
            return all
        }
        #expect(bodies == Array(repeating: #"{"text":"texte traduit"}"#.utf8.count, count: 8))
    }
}
