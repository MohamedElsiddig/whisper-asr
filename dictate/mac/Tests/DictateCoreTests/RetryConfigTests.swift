// Owner decision 55b (29 Oct, option B): Retry re-reads dictate.conf and uses the CURRENT APP_URL and PASSWORD,
// while the take's language, model, mode and translate target stay frozen. No re-recording.
@testable import DictateCore
import Foundation
import Testing

@Suite("retry uses the current APP_URL and PASSWORD", .serialized)
@MainActor
struct RetryConfigTests {
    /// 401 unless the Bearer is `good`; text translate and vocabulary as a healthy app; records every request.
    static func passwordApp(good: String = "good") -> FakeTransport {
        let routes = healthyRoutes()
        return FakeTransport { req throws(TransportError) in
            guard req.headers["Authorization"] == "Bearer \(good)" else {
                return json(401, #"{"error": {"message": "invalid password", "code": "invalid_api_key"}}"#)
            }
            return routes[req.url.path] ?? json(404, #"{"detail":"Not Found"}"#)
        }
    }

    @discardableResult
    func conf(_ scratch: Scratch, url: String, password: String, extra: String = "") -> String {
        scratch.write("APP_URL=\(url)\nPASSWORD=\(password)\n\(extra)")
    }

    @Test func wrongPasswordThenFixedConfigRetrySucceedsWithoutReRecording() async throws {
        let scratch = Scratch(); defer { scratch.cleanup() }
        let path = conf(scratch, url: "http://127.0.0.1:9000", password: "bad")
        let transport = Self.passwordApp()
        let rig = Rig(transport: transport, configPath: path) { c in
            c.password = "bad"; c.language = "ar"; c.model = "large-v3"
        }
        await rig.dictate()
        #expect(rig.take.phase == .failed(.wrongPassword(configPath: path)))
        #expect(rig.take.keptAudio != nil)

        // The owner fixes the password in Settings (dictate.conf) and changes LANGUAGE/MODEL for later takes.
        conf(scratch, url: "http://127.0.0.1:9000", password: "good", extra: "LANGUAGE=en\nMODEL=large-v3-turbo\n")
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted)
        #expect(rig.recorder.stops == 1 && rig.recorder.startedWith.count == 1, "never re-recorded")
        #expect(rig.paster.delivered.map(\.text) == ["hello world"])
        let posts = transport.requests("/v1/audio/transcriptions")
        #expect(posts.count == 2)
        let last = try #require(posts.last)
        #expect(last.headers["Authorization"] == "Bearer good")
        let body = String(decoding: last.body, as: UTF8.self)
        #expect(body.contains("name=\"language\"\r\n\r\nar\r\n"), "the take's language stays frozen")
        #expect(body.contains("name=\"model\"\r\n\r\nlarge-v3\r\n"), "the take's model stays frozen")
        #expect(rig.take.config.password == "good" && rig.take.config.language == "en", "the next take gets the file")
        #expect(!rig.logs.lines.joined().contains("good") && !rig.logs.lines.joined().contains("bad"),
                "neither password reaches the log")
    }

    @Test func changedAppURLRetryGoesToTheNewURL() async throws {
        let scratch = Scratch(); defer { scratch.cleanup() }
        let path = conf(scratch, url: "http://127.0.0.1:9000", password: "pw-secret")
        let routes = healthyRoutes()
        let transport = FakeTransport { req throws(TransportError) in
            guard req.url.port == 9100 else { throw TransportError("connection refused") }
            return routes[req.url.path] ?? json(404, "{}")
        }
        let rig = Rig(transport: transport, configPath: path)
        await rig.dictate()
        #expect(rig.take.phase.name == "app-unreachable")

        conf(scratch, url: "http://127.0.0.1:9100", password: "pw-secret")
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted)
        let post = try #require(transport.requests("/v1/audio/transcriptions").last)
        #expect(post.url.absoluteString == "http://127.0.0.1:9100/v1/audio/transcriptions")
        #expect(transport.requests("/api/vocabulary").contains { $0.url.port == 9100 },
                "the vocabulary is fetched again from the new app")
        let sent = String(decoding: post.body, as: UTF8.self)
        #expect(sent.contains("Names and terms: SABIC, Nawaf"), "the new app's vocabulary prompt is sent")
        #expect(rig.recorder.stops == 1)
    }

    @Test func retryTranslateUsesTheNewPasswordAndKeepsTheTarget() async throws {
        let scratch = Scratch(); defer { scratch.cleanup() }
        let path = conf(scratch, url: "http://127.0.0.1:9000", password: "good")
        // Audio is accepted with either password; only /v1/text/translate checks it.
        let routes = healthyRoutes()
        let transport = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/translate", req.headers["Authorization"] != "Bearer good" {
                return json(401, #"{"detail": "password"}"#)
            }
            return routes[req.url.path] ?? json(404, "{}")
        }
        let rig = Rig(transport: transport, configPath: path) { c in
            c.password = "old"; c.translateTarget = "fr"; c.language = "ar"
        }
        await rig.dictate(.menu(.translate))
        #expect(rig.take.phase.name == "translate-failed")

        conf(scratch, url: "http://127.0.0.1:9000", password: "good", extra: "TRANSLATE_TARGET=de\nLANGUAGE=en\n")
        #expect(rig.take.retryTranslate())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted)
        let tr = try #require(transport.requests("/v1/text/translate").last)
        #expect(tr.headers["Authorization"] == "Bearer good")
        let payload = try #require(try JSONSerialization.jsonObject(with: tr.body) as? [String: Any])
        #expect(payload["target"] as? String == "fr" && payload["source"] as? String == "ar",
                "target and source language stay the take's")
        #expect(transport.requests("/v1/audio/transcriptions").count == 1, "not transcribed again")
        #expect(rig.take.target == "fr" && rig.take.mode == .translate)
    }

    @Test func unreadableConfigKeepsTheLoadedSettings() async throws {
        let scratch = Scratch(); defer { scratch.cleanup() }
        let path = conf(scratch, url: "http://127.0.0.1:9000", password: "bad")
        let transport = Self.passwordApp()
        let rig = Rig(transport: transport, configPath: path) { $0.password = "bad" }
        await rig.dictate()
        #expect(rig.take.phase.name == "wrong-password")
        chmod(path, 0o644)                                  // refused on load (group/world-readable)
        rig.take.config.password = "good"                   // what Settings holds in memory
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted, "falls back to the in-memory config")
        #expect(rig.logs.lines.contains { $0.hasPrefix("retry: ") && $0.hasSuffix("using the settings already loaded") })
    }

    @Test func unchangedConnectionDoesNotLogAChange() async {
        let rig = Rig(routes: [:])                            // /c/dictate.conf does not exist: keep `config`
        await rig.dictate()
        #expect(rig.take.phase.name == "http-error")
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(!rig.logs.lines.contains { $0.contains("address or password changed") })
    }
}
