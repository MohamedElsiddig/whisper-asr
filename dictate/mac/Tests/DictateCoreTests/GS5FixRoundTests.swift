// GS-5 fix round: a Retry clean-up never holds dictation up (a press or × drops it), the skipped-translate language,
// the dictionary-echo transcript kept for Copy, the GPU PUT's 401, the echo pre-check. Fakes only.
@testable import DictateCore
import Foundation
import Testing

@Suite("GS-5 fix round", .serialized)
@MainActor
struct GS5FixRoundTests {
    /// The first clean-up times out (as spoken); the Retry clean-up then waits on `gate` until released.
    func rig() async -> (Rig, GatedCleanupTransport) {
        let gate = GatedCleanupTransport(routes: cleanupRoutes(nil), answer: cleanedReply())
        let routes = cleanupRoutes(jsonBody(504, ["code": "timeout"]))
        let first = FakeTransport(routes: routes)
        let switching = SwitchingTransport(first, then: gate)
        let rig = Rig(http: switching) { $0.cleanup = .on }
        await rig.dictate()
        #expect(rig.take.phase == .pastedRaw(.tooSlow))
        switching.useSecond()
        return (rig, gate)
    }

    @Test func aNewPressDropsARetryCleanupAndStartsTheTake() async {
        let (rig, gate) = await rig()
        #expect(rig.take.retryCleanup() && rig.take.phase == .cleaningUp)
        rig.take.pressed(.menu(.dictate))
        #expect(rig.take.phase == .listening, "dictation is never held up by a copy-only retry")
        #expect(rig.recorder.startedWith.count == 2 && !rig.take.cleanupRetrying)
        rig.take.cancel()
        gate.release()
        try? await Task.sleep(nanoseconds: 100_000_000)
        #expect(rig.paster.copied.isEmpty, "the dropped retry's answer copies nothing")
        #expect(rig.paster.delivered.count == 1)
    }

    @Test func holdKeyAlsoDropsTheRetry() async {
        let (rig, gate) = await rig()
        rig.take.shortcutMode = .hold
        rig.clock.advance(5)
        #expect(rig.take.retryCleanup())
        rig.take.pressed(.key(.dictate))
        #expect(rig.take.phase == .listening && rig.take.holdOwner == .key(.dictate))
        gate.release()
    }

    @Test func dismissPutsTheTakeBackAsSpoken() async {
        let (rig, gate) = await rig()
        #expect(rig.take.retryCleanup())
        #expect(rig.take.cancelRetryCleanup())
        #expect(rig.take.phase == .pastedRaw(.tooSlow) && rig.take.canRetryCleanup, "Retry still offered")
        #expect(!rig.take.cancelRetryCleanup(), "only while a retry runs")
        gate.release()
        try? await Task.sleep(nanoseconds: 100_000_000)
        #expect(rig.paster.copied.isEmpty && rig.take.phase == .pastedRaw(.tooSlow))
    }

    @Test func aFirstCleanupIsNotDroppedByAPress() async {
        // Only the copy-only retry is droppable; a first clean-up still owns the take (QA's pinned rule).
        let gate = GatedCleanupTransport(routes: cleanupRoutes(nil), answer: cleanedReply())
        let rig = Rig(http: gate) { $0.cleanup = .on }
        rig.take.pressed(.menu(.dictate)); rig.clock.advance(1); rig.take.pressed(.menu(.dictate))
        for _ in 0..<400 where rig.take.phase != .cleaningUp { try? await Task.sleep(nanoseconds: 5_000_000) }
        #expect(!rig.take.cancelRetryCleanup())
        gate.release()
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted)
    }

    @Test func retryCleanupResendsTheTakesLanguage() async throws {
        var routes = cleanupRoutes(jsonBody(504, ["code": "timeout"]))
        routes["/v1/text/translate"] = jsonBody(200, ["text": rawTranscript, "skipped": true])
        let rig = Rig(routes: routes) { $0.cleanup = .on; $0.translateTarget = "fr"; $0.language = "fr" }
        await rig.dictate(.menu(.translate))
        #expect(rig.take.retryCleanup())
        await rig.take.waitForWork()
        for r in rig.transport.requests("/v1/text/cleanup") {
            let body = try JSONSerialization.jsonObject(with: r.body) as! [String: Any]
            #expect(body["language"] as? String == "fr")
        }
        #expect(rig.transport.requests("/v1/text/cleanup").count == 2)
    }

    @Test func dictionaryEchoKeepsTheTranscriptForCopy() async {
        let vocab = #"{"on": true, "terms": [{"term": "SABIC"}, {"term": "Aramco"}, {"term": "Riyadh"}]}"#
        let rig = Rig(routes: cleanupRoutes(nil, transcript: "SABIC, Aramco, Riyadh", vocabulary: vocab))
        await rig.dictate()
        #expect(rig.take.phase == .failed(.dictionaryEcho))
        #expect(rig.take.last?.text == "" && rig.take.last?.transcript == "SABIC, Aramco, Riyadh")
        #expect(!rig.logs.lines.joined().contains("Aramco"))
    }

    @Test func gpuPolicyPutWordsA401AsThePassword() async {
        let t = FakeTransport(routes: ["/api/gpu-share": json(401, #"{"error": "authentication required"}"#)])
        var c = DictateConfig(); c.appURL = "http://127.0.0.1:9000"
        #expect(await AppClient(config: c, transport: t).setGpuPolicy(.off) == .wrongPassword)
        let bad = FakeTransport(routes: ["/api/gpu-share": json(422, #"{"error": "bad"}"#)])
        #expect(await AppClient(config: c, transport: bad).setGpuPolicy(.off) == .failed)
    }

    @Test func echoPreCheckAgreesWithTheFullRule() {
        let terms = ["SABIC", "Nawaf Al-Harbi", "Aramco", "Riyadh"]
        #expect(!VocabularyEcho.isEcho("we met, then we talked about the plan for the week", terms: terms))
        #expect(VocabularyEcho.isEcho("SABIC, Aramco, Riyadh", terms: terms))
        #expect(!VocabularyEcho.isEcho("SABIC Aramco Riyadh, Nawaf", terms: ["Aramco Riyadh", "SABIC Nawaf"]),
                "words of the terms present, but only 0 whole terms")
    }
}

/// Answers from `first` until `useSecond()`, then from `second`.
final class SwitchingTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var second = false
    let a: any HTTPTransport
    let b: any HTTPTransport
    init(_ a: any HTTPTransport, then b: any HTTPTransport) { self.a = a; self.b = b }
    func useSecond() { lock.withLock { second = true } }
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        let useB = lock.withLock { second }
        return useB ? try await b.send(request) : try await a.send(request)
    }
}
