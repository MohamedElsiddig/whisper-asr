// P12 N2 QA: the audio download's refusals, with a canned transport (what the real one hands over after its 4 MB reply cap).
@testable import DictateCore
import Foundation
import Testing

@Suite("console audio edge cases", .serialized)
struct ConsoleAudioEdgeTests {
    struct Canned: HTTPTransport {
        let reply: @Sendable (HTTPRequest) throws(TransportError) -> HTTPResponse
        func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse { try reply(request) }
    }

    func fetch(_ reply: @escaping @Sendable (HTTPRequest) throws(TransportError) -> HTTPResponse) async throws -> (error: ConsoleError?, leftovers: [String]) {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("audio-qa-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let api = ConsoleAPI(appURL: "http://127.0.0.1:1", password: "", clientID: "qa", transport: Canned(reply: reply))
        var err: ConsoleError?
        do { _ = try await api.audio("job-1", in: dir) } catch { err = error }
        return (err, try FileManager.default.contentsOfDirectory(atPath: dir.path))
    }

    @Test func aServerThatIgnoresRangeAndSendsMoreThanTheReplyCapIsRefused() async throws {
        // a plain 200, 5 MB announced, 4 MB delivered (the transport cut it)
        let r = try await fetch { _ in HTTPResponse(status: 200, headers: ["Content-Length": "5242880"], body: Data(count: 4 << 20)) }
        #expect(r.error == .badReply("audio too large") && r.leftovers.isEmpty)
    }

    @Test func aWholeFileTheServerCapsAt512MBIsRefusedBeforeAnythingIsWritten() async throws {
        let r = try await fetch { _ in HTTPResponse(status: 206, headers: ["Content-Range": "bytes 0-0/600000000"], body: Data([1])) }
        #expect(r.error == .badReply("audio too large") && r.leftovers.isEmpty)
    }

    @Test func aRangeAnswerWithoutAUsableContentRangeOrBodyIsRefused() async throws {
        for headers in [[:], ["Content-Range": "bytes 0-0/*"]] as [[String: String]] {
            let r = try await fetch { _ in HTTPResponse(status: 206, headers: headers, body: Data([1])) }
            #expect(r.error == .badReply("audio range") && r.leftovers.isEmpty)
        }
        let r = try await fetch { _ in HTTPResponse(status: 206, headers: ["Content-Range": "bytes 0-0/10"], body: Data()) }
        #expect(r.error == .badReply("audio range") && r.leftovers.isEmpty)
    }

    @Test func aMidFileFailureDeletesTheHalfFile() async throws {
        let n = Counter()
        let r = try await fetch { (_) throws(TransportError) -> HTTPResponse in
            if n.next() == 1 { return HTTPResponse(status: 206, headers: ["Content-Range": "bytes 0-99/5000000"], body: Data(count: 100)) }
            return HTTPResponse(status: 503)
        }
        #expect(r.error?.status == 503 && r.leftovers.isEmpty)
    }

    /// AVPlayer / AVURLAsset sniff the type from the extension (-11828 on an extensionless m4a).
    @Test func theTempFileHasAnExtensionAVPlayerCanSniff() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("audio-qa-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let api = ConsoleAPI(appURL: "http://127.0.0.1:1", password: "", clientID: "qa", transport: Canned { (_) throws(TransportError) -> HTTPResponse in
            HTTPResponse(status: 206, headers: ["Content-Range": "bytes 0-0/1", "Content-Type": "audio/mp4"], body: Data([1]))
        })
        let f = try await api.audio("job-1", in: dir)
        #expect(f.pathExtension == "m4a")
    }

    @Test func theExtensionFallsBackToTheJobFileName() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("audio-qa-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let api = ConsoleAPI(appURL: "http://127.0.0.1:1", password: "", clientID: "qa", transport: Canned { (_) throws(TransportError) -> HTTPResponse in
            HTTPResponse(status: 206, headers: ["Content-Range": "bytes 0-0/1"], body: Data([1]))
        })
        #expect(try await api.audio("job-1", fileName: "talk.flac", in: dir).pathExtension == "flac")
    }

    @Test func anEmptyContentTypeDoesNotCrashAndTheFileNameDecides() async throws {
        for ct in ["", ";"] {
            let dir = FileManager.default.temporaryDirectory.appendingPathComponent("audio-qa-" + UUID().uuidString)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            defer { try? FileManager.default.removeItem(at: dir) }
            let api = ConsoleAPI(appURL: "http://127.0.0.1:1", password: "", clientID: "qa", transport: Canned { (_) throws(TransportError) -> HTTPResponse in
                HTTPResponse(status: 206, headers: ["Content-Range": "bytes 0-0/1", "Content-Type": ct], body: Data([1]))
            })
            #expect(try await api.audio("job-1", fileName: "talk.flac", in: dir).pathExtension == "flac")
            #expect(try await api.audio("job-2", fileName: "", in: dir).pathExtension == "")
        }
    }

    @Test func aMisplacedOrCutOrEmptyReplyIsRefused() async throws {
        // 206 starting at the wrong offset
        var r = try await fetch { _ in HTTPResponse(status: 206, headers: ["Content-Range": "bytes 5-5/10"], body: Data([1])) }
        #expect(r.error == .badReply("audio range") && r.leftovers.isEmpty)
        // 200 without Content-Length that hit the transport cap, and an empty 200
        r = try await fetch { _ in HTTPResponse(status: 200, body: Data(count: URLSessionTransport.defaultMaxReplyBytes)) }
        #expect(r.error == .badReply("audio too large") && r.leftovers.isEmpty)
        r = try await fetch { _ in HTTPResponse(status: 200, body: Data()) }
        #expect(r.error == .badReply("audio range") && r.leftovers.isEmpty)
    }

    @Test func aCancelledDownloadLeavesNoFile() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("audio-qa-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let api = ConsoleAPI(appURL: "http://127.0.0.1:1", password: "", clientID: "qa", transport: Canned { (_) throws(TransportError) -> HTTPResponse in
            HTTPResponse(status: 206, headers: ["Content-Range": "bytes 0-0/1"], body: Data([1]))
        })
        let t = Task { () async -> Bool in
            withUnsafeCurrentTask { $0?.cancel() }
            do { _ = try await api.audio("job-1", in: dir); return false } catch { return true }
        }
        #expect(await t.value)
        #expect(try FileManager.default.contentsOfDirectory(atPath: dir.path).isEmpty)
    }

    @Test func anUnreachableServerLeavesNoFile() async throws {
        let r = try await fetch { (_) throws(TransportError) -> HTTPResponse in throw TransportError("down") }
        #expect(r.error != nil && r.leftovers.isEmpty)
    }
}

