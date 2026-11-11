// QA (G1-S2 independent verification): Retry option B edge cases and the 4 MB reply cap boundaries.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

@Suite("QA retry B", .serialized)
@MainActor
struct QARetryTests {
    @Test func vocabularyIsRefetchedOnlyWhenTheConnectionChanged() async throws {
        let scratch = Scratch(); defer { scratch.cleanup() }
        let path = scratch.write("APP_URL=http://127.0.0.1:9000\nPASSWORD=bad\n")
        let routes = healthyRoutes()
        // The vocabulary answers any password (so it is cached); audio needs `good`.
        let transport = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/dictate/state" { return json(404, #"{"detail": "Not Found"}"#) }     // an older app
            if req.url.path != "/api/vocabulary", req.headers["Authorization"] != "Bearer good" {
                return json(401, #"{"detail": "password"}"#)
            }
            return routes[req.url.path] ?? json(404, "{}")
        }
        let rig = Rig(transport: transport, configPath: path) { $0.password = "bad" }
        await rig.dictate()
        #expect(rig.take.phase.name == "wrong-password")
        let before = await rig.take.vocabulary.fetches
        #expect(rig.take.retry())                                  // nothing changed on disk
        await rig.take.waitForWork()
        #expect(await rig.take.vocabulary.fetches == before, "unchanged connection: no refetch")
        scratch.write("APP_URL=http://127.0.0.1:9000\nPASSWORD=good\n")
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted)
        #expect(await rig.take.vocabulary.fetches == before + 1)
        #expect(transport.requests("/api/vocabulary").last?.headers["Authorization"] == "Bearer good")
    }

    @Test func aDeletedConfigKeepsTheLoadedSettings() async throws {
        let scratch = Scratch(); defer { scratch.cleanup() }
        let path = scratch.write("APP_URL=http://127.0.0.1:9000\nPASSWORD=bad\n")
        let transport = RetryConfigTests.passwordApp()
        let rig = Rig(transport: transport, configPath: path) { $0.password = "bad" }
        await rig.dictate()
        try FileManager.default.removeItem(atPath: path)
        rig.take.config.password = "good"                           // in memory (e.g. Settings not yet saved)
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && rig.take.config.password == "good")
    }

    @Test func aMalformedConfigKeepsTheLoadedSettings() async throws {
        let scratch = Scratch(); defer { scratch.cleanup() }
        let path = scratch.write("APP_URL=http://127.0.0.1:9000\nPASSWORD=bad\n")
        let transport = RetryConfigTests.passwordApp()
        let rig = Rig(transport: transport, configPath: path) { $0.password = "bad" }
        await rig.dictate()
        scratch.write("APP_URL=ftp://nope\nPASSWORD=good\n")        // refused by validate
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.phase.name == "wrong-password", "the refused file's password must not be used")
        #expect(rig.take.config.appURL == "http://127.0.0.1:9000")
        #expect(rig.logs.lines.contains { $0.contains("using the settings already loaded") })
        #expect(!rig.logs.lines.joined().contains("good") && !rig.logs.lines.joined().contains("bad"))
    }

    @Test func audioTranslateRetryStaysOnTheTranslationsRouteWithTheTakeModel() async throws {
        let scratch = Scratch(); defer { scratch.cleanup() }
        let path = scratch.write("APP_URL=http://127.0.0.1:9000\nPASSWORD=bad\n")
        let transport = RetryConfigTests.passwordApp()
        let rig = Rig(transport: transport, configPath: path) { c in
            c.password = "bad"; c.translateTarget = "en"; c.model = "large-v3"; c.restoreClipboard = false
        }
        await rig.dictate(.menu(.translate))
        #expect(rig.take.phase.name == "wrong-password")
        scratch.write("APP_URL=http://127.0.0.1:9000\nPASSWORD=good\nMODEL=other\nTRANSLATE_TARGET=fr\nRESTORE_CLIPBOARD=on\n")
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && rig.take.mode == .translate && rig.take.target == "en")
        let post = try #require(transport.requests("/v1/audio/translations").last)
        #expect(post.headers["Authorization"] == "Bearer good")
        #expect(String(decoding: post.body, as: UTF8.self).contains("name=\"model\"\r\n\r\nlarge-v3\r\n"))
        #expect(transport.requests("/v1/text/translate").isEmpty)
        #expect(rig.paster.delivered.last?.restore == false, "RESTORE_CLIPBOARD stays the take's")
    }

    @Test func retryOfALiveOrIdleTakeIsRefused() async {
        let rig = Rig()
        #expect(!rig.take.retry() && !rig.take.retryTranslate())
        await rig.dictate()
        #expect(rig.take.phase == .pasted && !rig.take.retry())
    }
}

@Suite("QA reply cap", .serialized)
struct QAReplyCapTests {
    func request(_ url: String, _ path: String) -> HTTPRequest {
        HTTPRequest(method: "POST", url: URL(string: url + path)!, headers: ["Content-Type": "application/json"],
                    body: Data("{}".utf8), timeout: 10)
    }

    @Test func aReplyOfExactlyTheCapIsWhole() async throws {
        let app = FakeApp()
        app.update { $0.translateBody = String(repeating: "y", count: 5000) }
        let url = try await app.start()
        defer { app.stop() }
        let resp = try await URLSessionTransport(maxReplyBytes: 5000).send(request(url, "/v1/text/translate"))
        #expect(resp.body.count == 5000)
        let over = try await URLSessionTransport(maxReplyBytes: 4999).send(request(url, "/v1/text/translate"))
        #expect(over.body.count == 4999)
    }

    @Test func aCutErrorReplyKeepsItsStatus() async throws {
        let app = FakeApp()
        app.update { $0.translateStatus = 500; $0.translateBody = String(repeating: "e", count: 200_000) }
        let url = try await app.start()
        defer { app.stop() }
        let resp = try await URLSessionTransport(maxReplyBytes: 100).send(request(url, "/v1/text/translate"))
        #expect(resp.status == 500 && resp.body.count == 100)
    }

    @Test func aRefusedConnectionIsStillATransportError() async {
        // Port 9 (discard) on loopback: nothing listens there in the test environment.
        await #expect(throws: TransportError.self) {
            _ = try await URLSessionTransport().send(request("http://127.0.0.1:9", "/x"))
        }
    }

    /// A loopback socket that listens but never accepts: the kernel completes the handshake, nobody answers.
    static func silentPort() -> (fd: Int32, port: UInt16) {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        addr.sin_port = 0
        _ = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
        listen(fd, 8)
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafeMutablePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(fd, $0, &len) } }
        return (fd, UInt16(bigEndian: addr.sin_port))
    }

    @Test func cancellingTheCallingTaskEndsTheRequest() async throws {
        let (fd, port) = Self.silentPort()
        defer { close(fd) }
        let t = URLSessionTransport()
        let req = HTTPRequest(method: "GET", url: URL(string: "http://127.0.0.1:\(port)/")!, headers: [:], body: Data(), timeout: 30)
        let start = Date()
        let task = Task { try await t.send(req) }
        try await Task.sleep(nanoseconds: 200_000_000)
        task.cancel()
        let r = await task.result
        #expect(throws: (any Error).self) { try r.get() }
        #expect(Date().timeIntervalSince(start) < 5, "cancel did not stop the request")
    }

    @Test func aRunawayTranslationEndsAsTranslateFailed() async throws {
        let app = FakeApp()
        app.update { $0.translateBody = #"{"text": ""# + String(repeating: "b", count: 5 * 1024 * 1024) + #""}"# }
        let url = try await app.start()
        defer { app.stop() }
        var c = DictateConfig()
        c.appURL = url
        let client = AppClient(config: c, transport: URLSessionTransport())
        await #expect(throws: DictateError.self) { _ = try await client.translateText("hi", target: "fr", source: nil) }
    }
}
