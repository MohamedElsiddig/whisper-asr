@testable import DictateCore
import Foundation
import Testing

@MainActor
struct Rig {
    let clock = FakeClock()
    let recorder = FakeRecorder()
    let paster = FakePaster()
    let transport: FakeTransport
    let logs = LogSink()
    let take: TakeCoordinator
    var changes: [String] { changeLog.items }
    let changeLog = ChangeLog()

    init(routes: [String: HTTPResponse] = healthyRoutes(), transport: FakeTransport? = nil,
         http: (any HTTPTransport)? = nil, repeatWindow: Double = TakeCoordinator.defaultRepeatWindow, configPath: String = "/c/dictate.conf",
         configure: (inout DictateConfig) -> Void = { _ in }) {
        var c = DictateConfig()
        c.appURL = "http://127.0.0.1:9000"
        c.password = "pw-secret"
        c.micDevice = "BuiltInMicrophoneDevice"
        configure(&c)
        self.transport = transport ?? FakeTransport(routes: routes)
        take = TakeCoordinator(config: c, recorder: recorder, paster: paster, clock: clock, transport: http ?? self.transport,
                               configPath: configPath, repeatWindow: repeatWindow, log: logs.write)
        let log = changeLog
        take.onChange = { log.items.append($0.phase.name) }
    }

    /// Start, record `seconds`, stop by the same trigger, wait for the POST and the paste.
    func dictate(_ trigger: Trigger = .menu(.dictate), seconds: Double = 1) async {
        take.pressed(trigger); take.released(trigger)
        clock.advance(seconds)
        take.pressed(trigger); take.released(trigger)
        await take.waitForWork()
    }
}

@MainActor final class ChangeLog { var items: [String] = [] }

@Suite("take coordinator", .serialized)
@MainActor
struct TakeTests {
    @Test func toggleTakePastesTheTranscript() async throws {
        let rig = Rig()
        await rig.dictate()
        #expect(rig.take.history == ["listening", "transcribing", "typing", "done-pasted"])
        #expect(rig.changes == ["listening", "transcribing", "typing", "done-pasted"], "onChange per transition")
        #expect(rig.take.phase == .pasted && rig.take.stopReason == .user)
        #expect(rig.recorder.startedWith == ["BuiltInMicrophoneDevice"] && rig.recorder.stops == 1)
        #expect(rig.paster.delivered.map(\.text) == ["hello world"] && rig.paster.delivered[0].restore)
        let last = try #require(rig.take.last)
        #expect(last.text == "hello world" && last.duration == 1 && last.mode == .dictate && last.error == nil)
        let post = try #require(rig.transport.requests("/v1/audio/transcriptions").first)
        let body = String(decoding: post.body, as: UTF8.self)
        #expect(body.contains("Names and terms: SABIC, Nawaf"), "vocabulary prompt prefetched at start and sent")
        #expect(post.headers["Authorization"] == "Bearer pw-secret")
    }

    @Test func logsNeverHoldThePasswordOrTheText() async {
        let rig = Rig()
        await rig.dictate()
        let all = rig.logs.lines.joined(separator: "\n")
        #expect(!all.contains("pw-secret") && !all.contains("hello world"))
        #expect(all.contains("pasted 11 characters"))
    }

    @Test func englishTranslateUsesWhispersTranslateTask() async {
        let rig = Rig()
        await rig.dictate(.key(.translate))
        #expect(rig.take.history == ["listening", "transcribing", "typing", "done-pasted"])
        #expect(rig.transport.requests("/v1/audio/translations").count == 1)
        #expect(rig.transport.requests("/v1/audio/transcriptions").isEmpty && rig.transport.requests("/v1/text/translate").isEmpty)
        #expect(rig.paster.delivered.map(\.text) == ["english text"] && rig.take.last?.mode == .translate)
    }

    @Test func otherTargetsTranscribeThenTranslateText() async throws {
        let rig = Rig { $0.translateTarget = "fr"; $0.language = "ar" }
        await rig.dictate(.key(.translate))
        #expect(rig.take.history == ["listening", "transcribing", "translating", "typing", "done-pasted"])
        #expect(rig.transport.requests("/v1/audio/transcriptions").count == 1)
        let tr = try #require(rig.transport.requests("/v1/text/translate").first)
        let body = try JSONSerialization.jsonObject(with: tr.body) as! [String: Any]
        #expect(body["text"] as? String == "hello world" && body["target"] as? String == "fr" && body["source"] as? String == "ar")
        #expect(rig.paster.delivered.map(\.text) == ["texte traduit"])
        #expect(rig.take.last?.transcript == "hello world" && rig.take.last?.target == "fr")
    }

    @Test func failedTranslationKeepsTheTranscriptForRetry() async {
        var routes = healthyRoutes()
        routes["/v1/text/translate"] = json(502, #"{"error": "Couldn't translate — LM Studio is not running"}"#)
        let rig = Rig(routes: routes) { $0.translateTarget = "ar" }
        await rig.dictate(.key(.translate))
        #expect(rig.take.phase == .failed(.translateFailed(detail: "Couldn't translate — LM Studio is not running")))
        #expect(rig.take.history.last == "translate-failed" && rig.take.lastTranscript == "hello world")
        #expect(rig.take.last?.transcript == "hello world" && rig.paster.delivered.isEmpty)
        #expect(rig.take.keptAudio == nil && !rig.take.retry(), "the audio was transcribed fine: nothing to re-send")
        // Retry translates the kept transcript without recording or transcribing again; still failing here.
        #expect(rig.take.retryTranslate())
        await rig.take.waitForWork()
        #expect(rig.take.history == ["translating", "translate-failed"])
        #expect(rig.transport.requests("/v1/audio/transcriptions").count == 1, "never re-transcribed")
    }

    @Test func retryTranslateSucceeds() async {
        let flag = LockedFlag()
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/translate" && !flag.value { return json(502, #"{"error": "busy"}"#) }
            return healthyRoutes()[req.url.path] ?? json(404, #"{\"detail\":\"Not Found\"}"#)
        }
        let rig = Rig(transport: t) { $0.translateTarget = "de" }
        await rig.dictate(.key(.translate))
        #expect(rig.take.phase.name == "translate-failed")
        flag.value = true
        #expect(rig.take.retryTranslate())
        await rig.take.waitForWork()
        #expect(rig.take.history == ["translating", "typing", "done-pasted"])
        #expect(rig.paster.delivered.map(\.text) == ["texte traduit"])
    }

    @Test func holdModeStartsOnPressAndStopsOnRelease() async {
        let rig = Rig()
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.dictate))
        #expect(rig.take.phase == .listening && rig.take.holdOwner == .key(.dictate))
        rig.take.released(.key(.translate))                      // another key's release is not ours
        rig.take.pressed(.key(.translate))                       // a second chord during a hold is ignored
        #expect(rig.take.phase == .listening && rig.take.mode == .dictate)
        rig.clock.advance(2)
        rig.take.released(.key(.dictate))
        #expect(rig.take.phase == .transcribing && rig.take.stopReason == .holdRelease)
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && rig.take.last?.duration == 2)
    }

    @Test func toggleModeIgnoresReleases() {
        let rig = Rig()
        rig.take.pressed(.key(.dictate))
        rig.clock.advance(3)
        rig.take.released(.key(.dictate))
        #expect(rig.take.phase == .listening)
        rig.take.pressed(.key(.translate))                       // either chord stops a toggle take
        #expect(rig.take.phase == .transcribing && rig.take.mode == .dictate)
    }

    @Test func keyRepeatIsIgnoredButALostReleaseNeverWedgesTheKey() {
        let rig = Rig()
        rig.take.pressed(.key(.dictate))
        rig.clock.advance(0.05)
        rig.take.pressed(.key(.dictate))                          // auto-repeat while held
        rig.clock.advance(0.05)
        rig.take.pressed(.key(.dictate))
        #expect(rig.take.phase == .listening, "repeats did not stop the take")
        rig.clock.advance(rig.take.repeatWindow + 0.1)            // release lost; a real press after a pause
        rig.take.pressed(.key(.dictate))
        #expect(rig.take.phase == .transcribing)
    }

    @Test func holdModeALostReleaseIsEndedByTheNextRealPress() async {
        let rig = Rig()
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.dictate))
        rig.clock.advance(0.3)
        rig.take.pressed(.key(.dictate))                          // repeat: ignored
        #expect(rig.take.phase == .listening)
        rig.clock.advance(5)                                      // the release never arrived
        rig.take.pressed(.key(.dictate))
        #expect(rig.take.phase == .transcribing && rig.take.stopReason == .holdRelease && rig.take.holdOwner == nil)
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted)
    }

    /// A slow key-repeat setting: the first repeat arrives 1.5 s after the press. S2 passes
    /// max(1.0, NSEvent.keyRepeatDelay + 0.3) = 1.8 s, so it is still a repeat in both modes.
    @Test(arguments: [ShortcutMode.toggle, .hold])
    func slowFirstRepeatIsStillARepeat(mode: ShortcutMode) async {
        let rig = Rig(repeatWindow: max(1.0, 1.5 + 0.3))
        rig.take.shortcutMode = mode
        rig.take.pressed(.key(.dictate))
        rig.clock.advance(1.5)
        rig.take.pressed(.key(.dictate))                          // first auto-repeat
        for _ in 0..<20 { rig.clock.advance(0.083); rig.take.pressed(.key(.dictate)) }
        #expect(rig.take.phase == .listening, "\(mode): repeats never stop the take")
        rig.take.released(.key(.dictate))
        if mode == .hold {
            #expect(rig.take.phase == .transcribing && rig.take.stopReason == .holdRelease)
        } else {
            #expect(rig.take.phase == .listening)
            rig.clock.advance(0.5)
            rig.take.pressed(.key(.dictate))                      // a real press after the release
            #expect(rig.take.phase == .transcribing && rig.take.stopReason == .user)
        }
        await rig.take.waitForWork()
        // With the default 1 s window the same 1.5 s repeat would count as a new press.
        let fast = Rig()
        fast.take.pressed(.key(.dictate))
        fast.clock.advance(1.5)
        fast.take.pressed(.key(.dictate))
        #expect(fast.take.phase == .transcribing)
        await fast.take.waitForWork()
    }

    @Test func coordinatorScrubsThePasswordItself() async {
        var routes = healthyRoutes()
        routes["/v1/audio/transcriptions"] = json(500, #"{"error": {"message": "bad token pw-secret"}}"#)
        let rig = Rig(routes: routes)
        await rig.dictate()
        #expect(rig.take.phase.name == "http-error")
        let all = rig.logs.lines.joined(separator: "\n")
        #expect(!all.contains("pw-secret") && all.contains("***"), "the server echoed the password; the log must not")
    }

    @Test func bubbleIsAlwaysHoldAndMenuIsAlwaysToggle() async {
        let rig = Rig()
        rig.take.pressed(.bubble(.dictate))
        rig.clock.advance(1)
        rig.take.released(.bubble(.dictate))
        #expect(rig.take.phase == .transcribing && rig.take.stopReason == .holdRelease)
        await rig.take.waitForWork()
        rig.take.pressed(.menu(.dictate))
        rig.take.released(.menu(.dictate))
        #expect(rig.take.phase == .listening)
        rig.take.pressed(.menu(.dictate))
        #expect(rig.take.phase == .transcribing && rig.take.stopReason == .user)
        await rig.take.waitForWork()
    }

    @Test func aPressDuringTranscriptionIsIgnoredAndAFinishedResultSettlesOnTheNextPress() async {
        let rig = Rig()
        rig.take.pressed(.menu(.dictate))
        rig.clock.advance(1)
        rig.take.pressed(.menu(.dictate))
        #expect(rig.take.phase == .transcribing)
        rig.take.pressed(.key(.dictate))                          // live: ignored
        rig.take.pressed(.bubble(.dictate))
        #expect(rig.recorder.startedWith.count == 1)
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted)
        rig.take.released(.key(.dictate))
        rig.take.pressed(.key(.dictate))                          // done-pasted → idle → a new take
        #expect(rig.take.phase == .listening && rig.take.history == ["listening"] && rig.recorder.startedWith.count == 2)
        #expect(rig.take.cancel())
    }

    @Test func settleOnlyTouchesFinishedResults() async {
        let rig = Rig()
        rig.take.settle()
        #expect(rig.take.phase == .idle)
        rig.take.pressed(.menu(.dictate))
        rig.take.settle()
        #expect(rig.take.phase == .listening)
        rig.take.pressed(.menu(.dictate))
        await rig.take.waitForWork()
        rig.take.settle()
        #expect(rig.take.phase == .idle && rig.take.last?.phase == .pasted)
    }

    @Test func silenceAutoStopsOnlyAfterSpeech() async {
        let rig = Rig()                                           // auto-stop on, 2.5 s, 0.01
        rig.take.pressed(.menu(.dictate))
        for _ in 0..<40 { rig.clock.advance(0.1); rig.take.level(0.001) }      // 4 s of room noise
        #expect(rig.take.phase == .listening, "never before speech")
        rig.clock.advance(0.1); rig.take.level(0.2)                            // speech
        rig.clock.advance(0.1); rig.take.level(0.0)                            // quiet starts
        rig.clock.advance(1.2)
        #expect(rig.take.quietElapsed().map { abs($0 - 1.2) < 1e-9 } == true, "quiet 1.2 s for the pill")
        rig.take.level(0.0)
        #expect(rig.take.phase == .listening)
        rig.clock.advance(1.3); rig.take.level(0.0)
        #expect(rig.take.phase == .transcribing && rig.take.stopReason == .silence)
        #expect(rig.take.quietElapsed() == nil)
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted)
    }

    @Test func autoStopOffNeverStopsBySilence() {
        let rig = Rig { $0.autoStopSilence = false }
        rig.take.pressed(.menu(.dictate))
        rig.take.level(0.3)
        for _ in 0..<100 { rig.clock.advance(0.5); rig.take.level(0) }
        #expect(rig.take.phase == .listening)
    }

    @Test func maxSecondsLimit() async {
        let rig = Rig { $0.maxSeconds = 10 }
        rig.take.pressed(.menu(.dictate))
        rig.clock.advance(9.9); rig.take.tick()
        #expect(rig.take.phase == .listening)
        rig.clock.advance(0.1); rig.take.tick()
        #expect(rig.take.history == ["listening", "limit-reached", "transcribing"] && rig.take.stopReason == .limit)
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && rig.take.last?.duration == 10)
    }

    @Test func maxSecondsZeroIsNoLimit() {
        let rig = Rig { $0.maxSeconds = 0 }
        rig.take.pressed(.menu(.dictate))
        rig.clock.advance(100_000); rig.take.tick(); rig.take.level(0.5)
        #expect(rig.take.phase == .listening)
    }

    @Test func cancelDiscardsOnlyWhileListening() async {
        let rig = Rig()
        #expect(!rig.take.cancel())
        rig.take.pressed(.menu(.dictate))
        rig.clock.advance(1)
        #expect(rig.take.cancel())
        #expect(rig.take.phase == .idle && rig.take.history == ["listening", "cancelled"] && rig.recorder.cancels == 1)
        #expect(rig.transport.requests("/v1/audio/transcriptions").isEmpty && rig.paster.delivered.isEmpty)
        rig.take.pressed(.menu(.dictate)); rig.take.pressed(.menu(.dictate))
        #expect(!rig.take.cancel(), "no cancel once the POST is in")
        await rig.take.waitForWork()
    }

    @Test func tooShortAndNoAudioNeverPost() async {
        let rig = Rig()
        rig.recorder.audio = RecordedAudio(wav: WAV.encode(samples: Array(repeating: 5, count: 100)), seconds: 0.01)
        await rig.dictate()
        #expect(rig.take.phase == .failed(.tooShort) && rig.take.phase.name == "nothing-heard")
        rig.recorder.audio = RecordedAudio(wav: WAV.encode(samples: []), seconds: 0)
        await rig.dictate()
        #expect(rig.take.phase == .failed(.noAudio) && rig.take.phase.name == "recorder-failed")
        #expect(rig.transport.requests("/v1/audio/transcriptions").isEmpty)
        #expect(rig.take.keptAudio == nil)
    }

    @Test func microphoneDeniedNeverListens() {
        let rig = Rig()
        rig.recorder.startError = .microphoneDenied
        rig.take.pressed(.key(.dictate))
        #expect(rig.take.phase == .failed(.microphoneDenied) && rig.take.history == ["mic-unavailable"])
        rig.take.released(.key(.dictate))
        rig.recorder.startError = nil
        rig.take.pressed(.key(.dictate))                          // the next press tries again
        #expect(rig.take.phase == .listening)
    }

    @Test func unreachableKeepsTheAudioAndRetrySendsIt() async {
        let up = LockedFlag()
        let t = FakeTransport { req throws(TransportError) in
            guard up.value else { throw TransportError("Could not connect to the server.") }
            return healthyRoutes()[req.url.path] ?? json(404, #"{\"detail\":\"Not Found\"}"#)
        }
        let rig = Rig(transport: t)
        await rig.dictate()
        #expect(rig.take.phase.name == "app-unreachable" && rig.take.keptAudio == rig.recorder.audio)
        #expect(rig.take.last?.error?.message.contains("cannot reach the app at http://127.0.0.1:9000") == true)
        up.value = true
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.history == ["transcribing", "typing", "done-pasted"] && rig.take.keptAudio == nil)
        #expect(rig.paster.delivered.map(\.text) == ["hello world"])
    }

    @Test func httpFailuresMapToTheirStates() async {
        let cases: [(HTTPResponse, String, Bool)] = [
            (json(401, "{}"), "wrong-password", true),
            (json(503, #"{"error": {"message": "offline"}}"#), "worker-offline", true),
            (json(429, "{}", headers: ["Retry-After": "12"]), "rate-limited", true),
            (textReply(""), "nothing-heard", false),
            (json(500, "{}"), "http-error", true),
        ]
        for (resp, state, kept) in cases {
            var routes = healthyRoutes()
            routes["/v1/audio/transcriptions"] = resp
            let rig = Rig(routes: routes)
            await rig.dictate()
            #expect(rig.take.phase.name == state, "\(resp.status)")
            #expect((rig.take.keptAudio != nil) == kept, "\(state) keeps audio: \(kept)")
            #expect(rig.paster.delivered.isEmpty)
        }
    }

    @Test func noTranslateRouteOnAnOldApp() async {
        var routes = healthyRoutes()
        routes["/v1/audio/translations"] = json(404, #"{"detail": "Not Found"}"#)
        let rig = Rig(routes: routes)
        await rig.dictate(.key(.translate))
        #expect(rig.take.phase == .failed(.noTranslateEndpoint) && rig.take.phase.name == "no-translate")
    }

    @Test func copiedWithoutAccessibilityAndPasteFailure() async {
        let rig = Rig { $0.restoreClipboard = false }
        rig.paster.outcome = .copied
        await rig.dictate()
        #expect(rig.take.phase == .copied && rig.take.history.last == "done-copied" && !rig.paster.delivered[0].restore)
        rig.paster.error = .pasteFailed(detail: "secure input")
        await rig.dictate()
        #expect(rig.take.phase.name == "typing-failed" && rig.take.keptAudio != nil)
    }

    @Test func aRunningTakeKeepsTheConfigItStartedWith() async throws {
        let rig = Rig { $0.translateTarget = "fr" }
        rig.take.pressed(.menu(.translate))
        rig.take.config.translateTarget = "de"
        rig.take.config.model = "large-v3"
        rig.clock.advance(1)
        rig.take.pressed(.menu(.translate))
        await rig.take.waitForWork()
        #expect(rig.take.last?.target == "fr")
        let post = try #require(rig.transport.requests("/v1/audio/transcriptions").first)
        #expect(String(decoding: post.body, as: UTF8.self).contains("large-v3-turbo"))
        rig.take.pressed(.menu(.translate))
        #expect(rig.take.target == "de", "the next take picks the new config up")
        rig.take.cancel()
    }

    @Test func vocabularyIsFetchedOncePerFreshWindow() async {
        let rig = Rig()
        await rig.dictate()
        await rig.dictate()
        #expect(rig.transport.requests("/api/vocabulary").count == 1, "cached for 30 s")
        rig.clock.advance(60)
        await rig.dictate()
        #expect(rig.transport.requests("/api/vocabulary").count == 2)
    }
}
