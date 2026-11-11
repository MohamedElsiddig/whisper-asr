// QA (G1-S1 independent verification): edge cases the implementer's suite did not pin down.
// Same rules as the rest of the suite: no microphone, pasteboard, display or TCC; network only to 127.0.0.1.
@testable import DictateCore
import DictateTestSupport
import Darwin
import Foundation
import Testing

// MARK: config round trip and atomic save

@Suite("QA: dictate.conf cross-platform edges")
struct QAConfigTests {
    /// The Linux app's output after it changed PASTE_CHORD and MODEL in the Mac's file (produced by running
    /// dictate/linux Config.save in Docker on conf-mac-saved.conf). The Mac must keep the Linux lines as-is.
    static let linuxModified = """
        # Whisper Dictate — a hand-edited Linux config (shared test vector, sample values only).
        # Keep the mode 0600: it may hold the app's access password.

        # Where the app listens (no trailing slash).
        APP_URL=http://127.0.0.1:8010
        PASSWORD='new pass'\\''s'
        MODEL=large-v3-turbo
        LANGUAGE=ar
        MAX_SECONDS=120
        TRANSLATE_TARGET=ar
        AUTO_STOP_SILENCE=on
        SILENCE_SEC=1.5
        SILENCE_RMS=0.02
        SHOW_MIC_BUBBLE=off

        # Linux-only: the KDE portal paste.
        PASTE_PORTAL=off
        PASTE_CHORD=ctrl+v

        # Someone else's key, kept as written.
        CUSTOM_THING="keep me"   # trailing comment
        not an assignment line

        MIC_DEVICE=BuiltInMicrophoneDevice
        RESTORE_CLIPBOARD=off
        LAUNCH_AT_LOGIN=on

        """

    @Test func macReadsLinuxEditOfItsFileAndSavesItUnchanged() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write(Self.linuxModified)
        var c = try DictateConfig.load(path: p)
        #expect(c.password == "new pass's" && c.model == "large-v3-turbo" && c.micDevice == "BuiltInMicrophoneDevice")
        #expect(!c.restoreClipboard && c.launchAtLogin && !c.showMicBubble && c.translateTarget == "ar")
        try c.save(path: p)
        // GS-5: a file written before the clean-up keys existed gains them (defaults, appended after one blank line,
        // like any missing shared key); every existing line stays byte for byte, and a second save changes nothing.
        // P8.1 item 3: the Mac-only edit keys are appended the same way; P8.1 item 5: so is PREVIEW (on).
        let expected = Self.linuxModified + "\nCLEANUP=off\nCLEANUP_STYLE=light\nCLEANUP_TIMEOUT_SEC=15\n"
            + "EDIT_TIMEOUT_SEC=30\nEDIT_COPY_FALLBACK=on\nPREVIEW=on\n"
        #expect(try String(contentsOfFile: p, encoding: .utf8) == expected, "byte for byte")
        var again = try DictateConfig.load(path: p)
        try again.save(path: p)
        #expect(try String(contentsOfFile: p, encoding: .utf8) == expected, "idempotent")
    }

    @Test func oddlyWrittenLinuxOnlyAndUnknownLinesSurviveByteForByte() throws {
        let s = Scratch(); defer { s.cleanup() }
        let foreign = [
            "  export PASTE_PORTAL='auto'   # indented, quoted, commented",
            "PASTE_CHORD=\"shift+insert\"",
            "PASTE_CHORD=ctrl+v",
            "\tUNKNOWN=$HOME/x # shell-ish",
            "# PASSWORD=commented-out-secret",
            "MODEL_EXTRA=not-model",
            "=no key",
            "1BAD=x",
        ]
        let p = s.write((foreign + ["MODEL=large-v3"]).joined(separator: "\n") + "\n")
        var c = try DictateConfig.load(path: p)
        #expect(c.model == "large-v3" && c.password == "", "a commented-out PASSWORD is not read")
        c.model = "large-v3-turbo"
        c.restoreClipboard = false
        try c.save(path: p)
        let lines = try String(contentsOfFile: p, encoding: .utf8).components(separatedBy: "\n")
        #expect(Array(lines.prefix(foreign.count)) == foreign)
        #expect(lines[foreign.count] == "MODEL=large-v3-turbo")
        #expect(lines.contains("RESTORE_CLIPBOARD=off"))
        #expect(lines.filter { $0.hasPrefix("PASTE_") }.count == 2, "no Linux key added or dropped")
    }

    @Test func saveIsAtomicAndTightensAnOpenMode() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("MODEL=large-v3\n", mode: 0o644)
        #expect(throws: ConfigError.self) { _ = try DictateConfig.load(path: p) }
        var before = stat(); stat(p, &before)
        var c = DictateConfig()
        c.model = "large-v3"
        try c.save(path: p)
        var after = stat(); stat(p, &after)
        #expect(after.st_ino != before.st_ino, "replaced by rename, not rewritten in place")
        #expect(s.mode() == 0o600)
        #expect(try FileManager.default.contentsOfDirectory(atPath: s.dir) == ["dictate.conf"], "no temp file left")
        #expect(try DictateConfig.load(path: p).model == "large-v3")
    }

    @Test func emptyExistingFileGetsTheHeader() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("")
        var c = try DictateConfig.load(path: p)
        #expect(c.exists)
        try c.save(path: p)
        let text = try String(contentsOfFile: p, encoding: .utf8)
        #expect(text.hasPrefix("# Whisper Dictate — macOS.") && text.contains("\nLAUNCH_AT_LOGIN=on\n"))
        #expect(!text.contains("PASTE_PORTAL") && !text.contains("PASTE_CHORD"))
    }

    @Test func failedSaveLeavesTheOldFileAndNoTemp() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("MODEL=large-v3\n")
        chmod(s.dir, 0o500)                                    // directory not writable: mkstemps fails
        defer { chmod(s.dir, 0o700) }
        var c = DictateConfig()
        #expect(throws: ConfigError.self) { try c.save(path: p) }
        chmod(s.dir, 0o700)
        #expect(try String(contentsOfFile: p, encoding: .utf8) == "MODEL=large-v3\n")
        #expect(try FileManager.default.contentsOfDirectory(atPath: s.dir) == ["dictate.conf"])
    }
}

// MARK: chords

@Suite("QA: chord edges")
struct QAChordTests {
    @Test func linuxDefaultsStillWorkOnTheMac() throws {
        let c = try Chord.parse("Meta+Alt+D")              // what a Linux-written shortcuts.json holds
        #expect(c.mods == [.alt, .meta] && c.display == "⌥⌘D" && c.storage == "Meta+Alt+D")
    }

    @Test func duplicateOptionIsStillOptionOnly() {
        #expect(!Chord.isValid("Alt+Alt+D") && !Chord.isValid("alt+shift+alt+D"))
        #expect(Chord.isValid("Shift+D"), "⇧ alone is not refused (only ⌥ / ⌥⇧)")
    }

    @Test func spacingAndCaseNormaliseLikeLinux() throws {
        #expect(try Chord.parse("ctrl + alt + d").storage == "Ctrl+Alt+D")
        #expect(try Chord.parse("control+alt+d").storage == "Ctrl+Alt+D")
        #expect(try Chord.parse("super+ctrl+f8").storage == "Meta+Ctrl+F8")
        #expect(!Chord.isValid("Ctrl+Option+D"), "Linux grammar has no `option` word")
    }

    @Test func linuxOnlyKeysAreRefusedOnTheMacWithAReason() {
        for text in ["F21", "Ctrl+Alt+Menu", "Ctrl+Alt+MediaPlay", "Ctrl+Alt+Mute"] {
            #expect((try? Chord.grammar(text)) != nil, "\(text) is valid Linux grammar")
            do { _ = try Chord.parse(text); Issue.record("\(text) must be refused on macOS") } catch {
                #expect(error.description.contains("no Mac key"), "\(text): \(error)")
            }
        }
    }

    @Test func emptyAndMalformedAreRefused() {
        for text in ["", "   ", "+", "Ctrl+", "Ctrl++D", "Ctrl+Alt", "Ctrl+D+E", "Hyper+D", "D", "Space", "Enter"] {
            #expect(!Chord.isValid(text), "\(text)")
        }
    }

    @Test func invalidShortcutsJSONChordFallsBackToMacDefault() {
        let s = ShortcutsState.parse(Data(#"{"mode": "HOLD", "chords": {"dictate": "Alt+D", "translate": "Ctrl+Alt+F8"}}"#.utf8))
        #expect(s.mode == .hold)
        #expect(s.chord(.dictate).storage == Chord.defaultDictate, "⌥-only in the file → ⌃⌥D")
        #expect(s.chord(.translate).storage == "Ctrl+Alt+F8")
        #expect(ShortcutsState.parse(Data("{not json".utf8)) == ShortcutsState())
    }
}

// MARK: take state machine

@Suite("QA: take edges", .serialized)
@MainActor
struct QATakeTests {
    @Test func menuStopsAHeldTakeAndTheLaterReleaseIsANoOp() async {
        let rig = Rig()
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.dictate))
        rig.clock.advance(1)
        rig.take.pressed(.menu(.dictate))
        #expect(rig.take.phase == .transcribing && rig.take.stopReason == .user && rig.take.holdOwner == nil)
        rig.take.released(.key(.dictate))
        await rig.take.waitForWork()
        #expect(rig.recorder.stops == 1 && rig.take.phase == .pasted)
        #expect(rig.transport.requests("/v1/audio/transcriptions").count == 1)
    }

    @Test func bubbleDuringAKeyHoldIsIgnoredAndItsReleaseDoesNotStop() {
        let rig = Rig()
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.dictate))
        rig.take.pressed(.bubble(.translate))
        rig.take.released(.bubble(.translate))
        #expect(rig.take.phase == .listening && rig.take.holdOwner == .key(.dictate) && rig.take.mode == .dictate)
        rig.take.cancel()
    }

    @Test func toggleKeyStopsABubbleHold() async {
        let rig = Rig()
        rig.take.pressed(.bubble(.dictate))
        rig.clock.advance(1)
        rig.take.pressed(.key(.dictate))                         // toggle mode: stops
        #expect(rig.take.phase == .transcribing && rig.take.stopReason == .user)
        rig.take.released(.bubble(.dictate))
        await rig.take.waitForWork()
        #expect(rig.recorder.stops == 1)
    }

    @Test func holdKeyRepeatsNeverStopAndReleaseAfterCancelIsHarmless() {
        let rig = Rig()
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.dictate))
        for _ in 0..<50 { rig.clock.advance(0.03); rig.take.pressed(.key(.dictate)) }     // 1.5 s of auto-repeat
        #expect(rig.take.phase == .listening)
        #expect(rig.take.cancel())
        rig.take.released(.key(.dictate))
        #expect(rig.take.phase == .idle && rig.recorder.stops == 0 && rig.take.history == ["listening", "cancelled"])
    }

    @Test func cancelIsRefusedInEveryNonListeningPhase() async {
        let rig = Rig()
        #expect(!rig.take.cancel())                              // idle
        await rig.dictate()
        #expect(rig.take.phase == .pasted && !rig.take.cancel())
        rig.recorder.startError = .recorderFailed(detail: "gone")
        rig.take.pressed(.menu(.dictate))
        #expect(rig.take.phase.name == "recorder-failed" && !rig.take.cancel())
    }

    @Test func limitAlsoFiresFromLevelsAndAReleaseAfterItIsANoOp() async {
        let rig = Rig { $0.maxSeconds = 3 }
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.dictate))
        for _ in 0..<31 { rig.clock.advance(0.1); rig.take.level(0.2) }          // speech, no tick()
        #expect(rig.take.stopReason == .limit && rig.take.history.prefix(3) == ["listening", "limit-reached", "transcribing"])
        rig.take.released(.key(.dictate))
        rig.take.level(0.0); rig.take.tick()
        await rig.take.waitForWork()
        #expect(rig.recorder.stops == 1 && rig.take.phase == .pasted)
    }

    @Test func silenceZeroSecondsNeverStops() {
        let rig = Rig { $0.silenceSec = 0 }
        rig.take.pressed(.menu(.dictate))
        rig.take.level(0.5)
        for _ in 0..<100 { rig.clock.advance(0.5); rig.take.level(0) }
        #expect(rig.take.phase == .listening)
        rig.take.cancel()
    }

    @Test func retryIsRefusedOutsideAFailureWithAudio() async {
        let rig = Rig()
        #expect(!rig.take.retry() && !rig.take.retryTranslate())
        await rig.dictate()
        #expect(!rig.take.retry() && !rig.take.retryTranslate(), "after success")
        var routes = healthyRoutes()
        routes["/v1/audio/transcriptions"] = json(500, "{}")
        let bad = Rig(routes: routes)
        await bad.dictate()
        #expect(bad.take.keptAudio != nil && !bad.take.retryTranslate(), "retryTranslate only for translate-failed")
        bad.take.settle()
        #expect(!bad.take.retry(), "a settled result is idle: nothing to retry")
    }

    @Test func retryAfterAPasteFailureResendsAndPastes() async {
        let rig = Rig()
        rig.paster.error = .pasteFailed(detail: "secure input")
        await rig.dictate()
        #expect(rig.take.phase.name == "typing-failed")
        rig.paster.error = nil
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && rig.transport.requests("/v1/audio/transcriptions").count == 2)
    }

    /// Was a QA finding (no Retry after a paste failure on a text-model translation); fixed: the translated
    /// text is kept (`keptText`) and Retry re-pastes it without new POSTs.
    @Test func pasteFailureAfterTextTranslationCanBeRetried() async {
        let rig = Rig { $0.translateTarget = "fr" }
        rig.paster.error = .pasteFailed(detail: "secure input")
        await rig.dictate(.key(.translate))
        #expect(rig.take.phase.name == "typing-failed")
        rig.paster.error = nil
        #expect(rig.take.keptText == "texte traduit" && rig.take.keptAudio == nil)
        #expect(rig.take.retry(), "Retry re-pastes the kept translation")
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && rig.take.history == ["typing", "done-pasted"])
        #expect(rig.paster.delivered.map(\.text) == ["texte traduit", "texte traduit"])
        #expect(rig.transport.requests("/v1/audio/transcriptions").count == 1, "never re-transcribed")
        #expect(rig.transport.requests("/v1/text/translate").count == 1, "never re-translated")
        #expect(rig.take.keptText == nil && rig.take.last?.transcript == "hello world")
    }

    @Test func tooLargeAndHistoryClearingInATake() async {
        let cases: [(HTTPResponse, DictateError, Bool)] = [
            (json(413, #"{"error": {"message": "file is larger than 500 MB", "code": "file_too_large"}}"#),
             .tooLarge(detail: "file is larger than 500 MB"), false),
            (json(503, #"{"error": {"message": "history is being cleared — try again in a moment"}}"#), .historyClearing, true),
        ]
        for (resp, err, kept) in cases {
            var routes = healthyRoutes()
            routes["/v1/audio/transcriptions"] = resp
            let rig = Rig(routes: routes)
            await rig.dictate()
            #expect(rig.take.phase == .failed(err) && rig.take.phase.name == "http-error")
            #expect((rig.take.keptAudio != nil) == kept)
        }
    }

    @Test func vocabularyOffReplacesAStalePromptAndFailuresKeepIt() async throws {
        let mode = LockedCounter()
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/api/vocabulary" {
                switch mode.value {
                case 1: throw TransportError("down")
                case 2: return json(401, "{}")
                case 3: return json(200, "not json")
                case 4: return json(200, #"{"on": false, "terms": [{"term": "SABIC"}]}"#)
                default: break
                }
            }
            return healthyRoutes()[req.url.path] ?? json(404, #"{\"detail\":\"Not Found\"}"#)
        }
        let rig = Rig(transport: t)
        func lastPrompt() -> String? {
            guard let r = rig.transport.requests("/v1/audio/transcriptions").last else { return nil }
            return FakeApp.Request(method: "POST", path: "/", headers: ["content-type": r.headers["Content-Type"] ?? ""],
                                   body: r.body).formFields["prompt"]
        }
        await rig.dictate()
        #expect(lastPrompt() == "Names and terms: SABIC, Nawaf")
        for m in 1...3 {
            mode.value = m
            rig.clock.advance(31)
            await rig.dictate()
            #expect(lastPrompt() == "Names and terms: SABIC, Nawaf", "failure mode \(m) keeps the stale prompt")
            #expect(rig.take.phase == .pasted, "a vocabulary failure never fails the take")
        }
        mode.value = 4
        rig.clock.advance(31)
        await rig.dictate()
        #expect(lastPrompt() == nil, "vocabulary turned off: no prompt, not the stale one")
    }

    @Test func passwordAndTranscriptNeverReachTheLogFile() async throws {
        let s = Scratch(); defer { s.cleanup() }
        let logPath = s.dir + "/state/whisper-asr/dictate.log"
        let pw = "Pw-QA-7f3c-secret"
        let spoken = "QA transcript marker sentence"
        var routes = healthyRoutes(transcript: spoken, textTranslation: "QA translated marker")
        routes["/v1/text/translate"] = json(502, #"{"error": "Couldn't translate — upstream said no"}"#)
        let transport = FakeTransport(routes: routes)
        var c = DictateConfig()
        c.password = pw
        c.translateTarget = "fr"
        let clock = FakeClock()
        let recorder = FakeRecorder()
        let paster = FakePaster()
        let take = TakeCoordinator(config: c, recorder: recorder, paster: paster, clock: clock, transport: transport,
                                   configPath: s.dir + "/dictate.conf",
                                   log: { DictateLog.append($0, secret: pw, path: logPath) })
        for trigger in [Trigger.menu(.dictate), .menu(.translate)] {
            take.pressed(trigger); clock.advance(1); take.pressed(trigger)
            await take.waitForWork()
        }
        _ = take.retryTranslate(); await take.waitForWork()
        // An unreachable take and a 401 too.
        let down = TakeCoordinator(config: c, recorder: recorder, paster: paster, clock: clock,
                                   transport: FakeTransport { _ throws(TransportError) in throw TransportError("refused") },
                                   configPath: s.dir + "/dictate.conf",
                                   log: { DictateLog.append($0, secret: pw, path: logPath) })
        down.pressed(.menu(.dictate)); clock.advance(1); down.pressed(.menu(.dictate)); await down.waitForWork()
        let text = try String(contentsOfFile: logPath, encoding: .utf8)
        #expect(!text.isEmpty)
        #expect(!text.contains(pw) && !text.contains("Pw-QA"))
        #expect(!text.contains(spoken) && !text.contains("QA translated marker") && !text.contains("marker"))
        let mode = (try FileManager.default.attributesOfItem(atPath: logPath)[.posixPermissions] as! NSNumber).intValue
        #expect(mode == 0o600)
    }
}

final class LockedCounter: @unchecked Sendable {
    private let lock = NSLock()
    private var v = 0
    var value: Int {
        get { lock.withLock { v } }
        set { lock.withLock { v = newValue } }
    }
}

// MARK: HTTP status mapping against the in-process fake app (real URLSession)

@Suite("QA: status mapping over loopback", .serialized)
struct QALoopbackTests {
    func client(_ url: String, password: String = "") -> AppClient {
        var c = DictateConfig()
        c.appURL = url
        c.password = password
        return AppClient(config: c, transport: URLSessionTransport(), configPath: "/c")
    }

    func outcome(_ status: Int, _ body: String, headers: [String: String] = [:],
                 task: AudioTask = .transcribe) async throws -> DictateError? {
        let app = FakeApp()
        app.update { $0.audioStatus = status; $0.audioBody = body; $0.extraHeaders = headers }
        let url = try await app.start()
        defer { app.stop() }
        do { _ = try await client(url).transcribe(WAV.encode(samples: Array(repeating: 1, count: 3200)), task: task); return nil }
        catch { return error }
    }

    /// The real app's 401 carries `WWW-Authenticate: Basic`; URLSession must hand back the 401, not hang or retry.
    @Test func realApp401WithBasicChallenge() async throws {
        let e = try await outcome(401, #"{"error": {"message": "invalid or missing access password", "type": "authentication_error", "param": null, "code": "invalid_api_key"}}"#,
                                  headers: ["WWW-Authenticate": #"Basic realm="Whisper ASR", charset="UTF-8""#])
        #expect(e == .wrongPassword(configPath: "/c"))
    }

    @Test func realApp429WithRetryAfter() async throws {
        let e = try await outcome(429, #"{"error": {"message": "too many failed attempts, retry in 300 s", "type": "authentication_error", "param": null, "code": "rate_limited"}}"#,
                                  headers: ["Retry-After": "300"])
        #expect(e == .rateLimited(retryAfter: 300))
        #expect(e?.message.hasSuffix("try again in 300 s") == true)
    }

    @Test func realApp413() async throws {
        let e = try await outcome(413, #"{"error": {"message": "file is larger than 500 MB", "type": "invalid_request_error", "param": "file", "code": "file_too_large"}}"#)
        #expect(e == .tooLarge(detail: "file is larger than 500 MB") && e?.outcome == "http-error" && e?.keepsAudio == false)
    }

    @Test func realApp503WorkerOfflineAndClearing() async throws {
        let off = try await outcome(503, #"{"error": {"message": "transcription worker is offline (run `make up` on the Mac)", "type": "server_error", "param": null, "code": "worker_offline"}}"#)
        #expect(off == .workerOffline(detail: "transcription worker is offline (run `make up` on the Mac)"))
        #expect(off?.outcome == "worker-offline")
        let clearing = try await outcome(503, #"{"error": {"message": "history is being cleared — try again in a moment", "type": "server_error", "param": "file", "code": null}}"#)
        #expect(clearing == .historyClearing)
    }

    @Test func translateRouteMissingOverHTTP() async throws {
        let e = try await outcome(404, #"{"detail": "Not Found"}"#, task: .translate)
        #expect(e == .noTranslateEndpoint)
    }
}
