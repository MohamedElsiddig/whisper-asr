// QA (G1-S3 fix round, owner decision B2): `TakeCoordinator.canRetry` is the single source for the menu's
// "Retry Last Take" and the pill's "Settings changed" offer. It must be true exactly when Retry can finish the
// failed take without recording again, false for every live or finished-OK phase, and false once retried or
// replaced by a new take.
@testable import DictateCore
import Foundation
import Testing

@Suite("QA fix round: canRetry", .serialized)
@MainActor
struct QAFixRoundCanRetryTests {
    /// For every outcome: canRetry agrees with what a Retry can actually do (retryTranslate for a failed
    /// translation, else retry()).
    func retryable(_ take: TakeCoordinator) -> Bool {
        if case .failed(.translateFailed) = take.phase { return take.retryTranslate() || take.retry() }
        return take.retry()
    }

    @Test func idleListeningAndSuccessAreNeverRetryable() async {
        let rig = Rig()
        #expect(!rig.take.canRetry, "idle")
        rig.take.pressed(.menu(.dictate))
        #expect(rig.take.phase == .listening && !rig.take.canRetry, "listening")
        rig.clock.advance(1)
        rig.take.pressed(.menu(.dictate))
        #expect(rig.take.phase.isLive && !rig.take.canRetry, "transcribing: \(rig.take.phase.name)")
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && !rig.take.canRetry, "pasted")
    }

    @Test func wrongPasswordKeepsTheAudioAndIsRetryable() async {
        var routes = healthyRoutes()
        routes["/v1/audio/transcriptions"] = json(401, #"{"detail": "Unauthorized"}"#)
        let rig = Rig(routes: routes)
        await rig.dictate()
        #expect(rig.take.phase.name == "wrong-password" && rig.take.keptAudio != nil)
        #expect(rig.take.canRetry)
        #expect(retryable(rig.take))
        #expect(!rig.take.canRetry, "gone once retried (live again or failed again — never a stale true while sending)")
        await rig.take.waitForWork()
    }

    @Test func workerOfflineIsRetryable() async {
        var routes = healthyRoutes()
        routes["/v1/audio/transcriptions"] = json(503, #"{"detail": "no worker"}"#)
        let rig = Rig(routes: routes)
        await rig.dictate()
        #expect(rig.take.phase.name == "worker-offline" && rig.take.canRetry)
    }

    @Test func tooLargeAndMicrophoneFailuresAreNotRetryable() async {
        var routes = healthyRoutes()
        routes["/v1/audio/transcriptions"] = json(413, #"{"detail": "too big"}"#)
        let rig = Rig(routes: routes)
        await rig.dictate()
        #expect(rig.take.phase.name == "http-error" && rig.take.keptAudio == nil && !rig.take.canRetry)
        #expect(!retryable(rig.take), "canRetry == false ⇔ retry() has nothing to send")

        let mic = Rig()
        mic.recorder.startError = .microphoneDenied
        mic.take.pressed(.menu(.dictate))
        #expect(mic.take.phase.name == "mic-unavailable" && !mic.take.canRetry)
    }

    @Test func aFailedTranslationIsRetryableThroughRetryTranslate() async {
        var routes = healthyRoutes()
        routes["/v1/text/translate"] = json(502, #"{"error": "LM Studio is not running"}"#)
        let rig = Rig(routes: routes) { $0.translateTarget = "ar" }
        await rig.dictate(.key(.translate))
        #expect(rig.take.phase.name == "translate-failed" && rig.take.keptAudio == nil && !rig.take.lastTranscript.isEmpty)
        #expect(rig.take.canRetry)
        #expect(retryable(rig.take))
        await rig.take.waitForWork()
    }

    @Test func aFailedPasteOfATranslationIsRetryableFromTheKeptText() async {
        let rig = Rig { $0.translateTarget = "ar" }
        rig.paster.error = .pasteFailed(detail: "secure input")
        await rig.dictate(.key(.translate))
        #expect(rig.take.phase.name == "typing-failed" && rig.take.keptAudio == nil && rig.take.keptText != nil)
        #expect(rig.take.canRetry)
        rig.paster.error = nil
        #expect(retryable(rig.take))
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && !rig.take.canRetry)
        #expect(rig.paster.delivered.map(\.text) == ["texte traduit", "texte traduit"], "re-pasted, not re-translated")
    }

    @Test func aNewTakeReplacesTheRetryAndCancelDoesNotBringItBack() async {
        var routes = healthyRoutes()
        routes["/v1/audio/transcriptions"] = json(401, #"{"detail": "Unauthorized"}"#)
        let rig = Rig(routes: routes)
        await rig.dictate()
        #expect(rig.take.canRetry)
        rig.take.pressed(.menu(.dictate))
        #expect(rig.take.phase == .listening && !rig.take.canRetry && rig.take.keptAudio == nil)
        #expect(rig.take.cancel())
        #expect(rig.take.phase == .idle && !rig.take.canRetry)
    }

    @Test func settleRemovesTheRetry() async {
        var routes = healthyRoutes()
        routes["/v1/audio/transcriptions"] = json(401, #"{"detail": "Unauthorized"}"#)
        let rig = Rig(routes: routes)
        await rig.dictate()
        rig.take.settle()
        #expect(rig.take.phase == .idle && !rig.take.canRetry)
    }

    /// Retry talks to the CURRENT dictate.conf address/password (55b option B) — the reason the offer exists.
    @Test func retryUsesTheNewPasswordFromTheFile() async throws {
        let dir = NSTemporaryDirectory() + "dictate-qa-retry-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/audio/transcriptions" {
                return req.headers["Authorization"] == "Bearer right-pw" ? textReply("ok now") : json(401, #"{"detail":"no"}"#)
            }
            return json(404, "{}")
        }
        let rig = Rig(transport: t, configPath: path)
        await rig.dictate()
        #expect(rig.take.phase.name == "wrong-password" && rig.take.canRetry)
        var c = rig.take.config
        c.password = "right-pw"
        try c.save(path: path)
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && rig.paster.delivered.last?.text == "ok now" && !rig.take.canRetry)
    }
}
