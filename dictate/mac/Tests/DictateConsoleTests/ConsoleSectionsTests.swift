// P12 S4: the console window's non-drawing parts — sidebar section → web route (p12d-01), the History filter bar →
// JobsQuery + the page-side filters, the CSV export (p12d-03), the capsule words, the Download .txt name.
@testable import DictateConsole
@testable import DictateCore
import Foundation
import Testing

func job(_ json: String) throws -> ConsoleJob { try ConsoleAPI.decode(Data(json.utf8)) }

@MainActor @Suite("console sections and History filters")
struct ConsoleSectionsTests {
    @Test func sectionsOpenTheWebRoutes() {
        let base = "https://gpu-laptop.local:8443"
        #expect(ConsoleSection.allCases.map(\.title) == ["Transcribe", "History", "Notes", "Dictation", "People", "System"])
        #expect(ConsoleSection.allCases.map { $0.webURL(appURL: base)?.absoluteString } == [
            "https://gpu-laptop.local:8443/#/", "https://gpu-laptop.local:8443/#/history", "https://gpu-laptop.local:8443/#/notes",
            "https://gpu-laptop.local:8443/#/dictation", "https://gpu-laptop.local:8443/#/people", "https://gpu-laptop.local:8443/#/system"])
        #expect(ConsoleSection.allCases.filter(\.isNative) == [.history])
        #expect(ConsoleSection.notes.webURL(appURL: "http://127.0.0.1:9000/v1?x=1")?.absoluteString == "http://127.0.0.1:9000/#/notes")
        #expect(ConsoleSection.notes.webURL(appURL: "ftp://x") == nil)
        #expect(ConsoleSection.jobRoute("a b/é") == "#/job/a%20b%2F%C3%A9")
    }

    @Test func filterBarMapsToTheWebQuery() throws {
        let now = try #require(ISO8601DateFormatter().date(from: "2026-11-18T12:00:00Z"))
        var f = HistoryFilters()
        #expect(f.query(now: now).items.map { "\($0.name)=\($0.value ?? "")" } == ["limit=50", "exclude_source=dictation"])
        f.q = "  budget "
        f.lang = "ar"
        f.status = "failed"
        f.range = "7d"
        f.model = "turbo"                                   // page-side: not in the query
        f.source = "call"                                   // page-side, dictation still hidden
        let q = f.query(now: now)
        #expect(q.items.map(\.name) == ["q", "status", "language", "since", "limit", "exclude_source"])
        #expect(q.items.first?.value == "budget" && q.language == "ar" && q.status == "failed")
        let since = try #require(ISO8601DateFormatter().date(from: String(q.since.prefix(19)) + "Z"))
        #expect(abs(since.timeIntervalSince(now) + 7 * 86_400) < 3_700, "7 days back (± a DST hour)")
        f.source = "dictation"
        #expect(f.query(now: now).source == "dictation" && f.query(now: now).excludeSource.isEmpty)
        f.range = "any"
        #expect(f.query(now: now).since.isEmpty)
    }

    @Test func modelAndSourceFilterOnThePage() throws {
        let mixed = try job(#"{"id": "a", "filename": "a.wav", "source": "record", "channels": 2, "status": "done", "created_at": "x", "model": "large-v3", "model_parts": [{"model": "parakeet-v2", "chunks": 3}, {"model": "large-v3", "chunks": 1}]}"#)
        let other = try job(#"{"id": "b", "filename": "b.wav", "source": "mcp", "status": "done", "created_at": "x", "model": "whisper-tiny"}"#)
        let fell = try job(#"{"id": "c", "filename": "c.wav", "source": "upload", "status": "done", "created_at": "x", "model": "large-v3", "fallback_reason": "not english"}"#)
        let take = try job(#"{"id": "d", "filename": "d.wav", "source": "dictation", "status": "done", "created_at": "x"}"#)
        func pass(model: String = "", source: String = "") -> [String] {
            var f = HistoryFilters()
            f.model = model
            f.source = source
            return [mixed, other, fell, take].filter(f.passes).map(\.id)
        }
        #expect(pass() == ["a", "b", "c"], "dictation takes are hidden under Any source")
        #expect(pass(source: "dictation") == ["d"])
        #expect(pass(source: "call") == ["a"] && pass(source: "record").isEmpty && pass(source: "api") == ["b"])
        #expect(pass(model: "parakeet-v2") == ["a"] && pass(model: "large-v3") == ["a", "c"], "a mixed job is under both models")
        #expect(pass(model: "other") == ["b"] && pass(model: "fallback") == ["c"] && pass(model: "turbo").isEmpty)
    }

    @Test func lineSearchSwitchesOpenTheWebHistory() {
        var f = HistoryFilters()
        #expect(f.webRoute == "#/history")
        f.q = "a&b+c"
        f.range = "30d"
        f.byMeaning = true
        #expect(f.webRoute == "#/history?q=a%26b%2Bc&range=30d&by=meaning")
    }

    @Test func csvMatchesTheWebExport() throws {
        let a = try job(#"{"id": "j1", "filename": "say \"hi\", ok.wav", "source": "upload", "audio_sec": 60, "language": "en", "status": "done", "created_at": "2026-11-09T14:05:00Z", "speed_x": 12.5, "processing_sec": 4.8, "segment_count": 7, "model": "large-v3", "worker_label": "Mac"}"#)
        let b = try job(#"{"id": "j2", "filename": "b.wav", "source": "link", "status": "failed", "error": "line1\nline2", "created_at": "2026-11-09T15:00:00Z"}"#)
        #expect(HistoryCSV.make([a, b]) == """
            id,created_at,filename,source,audio_sec,language,model,worker,status,processing_sec,speed_x,segments,error
            j1,2026-11-09T14:05:00Z,"say ""hi"", ok.wav",upload,60,en,large-v3,Mac,done,4.8,12.5,7,
            j2,2026-11-09T15:00:00Z,b.wav,link,,,,,failed,,,,"line1
            line2"
            """)
        #expect(HistoryCSV.fileName(now: try #require(ISO8601DateFormatter().date(from: "2026-11-18T23:30:00Z"))) == "whisper-jobs-2026-11-18.csv")
    }

    @Test func capsuleAndFooterWords() throws {
        let h = try ConsoleAPI.decode(Data(#"{"status": "healthy", "worker": {"device": "mlx", "model": "large-v3-turbo"}}"#.utf8)) as ConsoleHealth
        let m = ConsoleModel(appURL: "https://app.local:8443", secrets: MemorySecretStore())
        m.preview(.connected, health: h, jobs: [])
        #expect(m.capsule.text == "Healthy · large-v3-turbo · mlx" && m.capsule.tone == .ok && m.footer == "Connected · large-v3-turbo")
        m.preview(.connected, health: h, jobs: [], feedLive: false)
        #expect(m.capsule.text == "Not updating" && m.capsule.tone == .neutral)
        m.preview(.unreachable("x"), health: h, jobs: [])
        #expect(m.capsule.text == "Can't reach app.local" && m.capsule.tone == .warn)
        m.preview(.needsPassword(wrong: false), health: nil, jobs: [])
        #expect(m.capsule.text == "app.local" && m.footer == "Not connected")
        let fp = TLSFingerprint(sha256: Data(repeating: 1, count: 32))!
        m.preview(.certificate(.changed(CertificateChange(origin: "https://app.local:8443", pinned: fp, now: fp))), health: nil, jobs: [])
        #expect(m.capsule.text == "Certificate changed" && m.capsule.tone == .error)
        m.preview(.starting(seconds: 14), health: nil, jobs: [])
        #expect(m.capsule.text == "Starting…" && m.capsule.tone == .warn)
        m.preview(.notSetUp, health: nil, jobs: [])
        #expect(m.capsule.text == "Not set up" && m.capsule.tone == .error)
        m.preview(.cannotStart, health: nil, jobs: [])
        #expect(m.capsule.text == "Can't start" && m.capsule.tone == .warn)
        m.preview(.startFailed("x"), health: nil, jobs: [])
        #expect(m.capsule.text == "Can't start" && m.capsule.tone == .warn)
        m.preview(.noAnswer, health: nil, jobs: [])
        #expect(m.capsule.text == "Can't reach this Mac's server" && m.capsule.tone == .warn)
    }

    @Test func downloadNameNeverOverwrites() {
        let dir = URL(fileURLWithPath: "/tmp/dl")
        let taken: Set<String> = ["/tmp/dl/call.txt", "/tmp/dl/call 2.txt"]
        #expect(HistoryFiles.freeURL(in: dir, name: "call.wav", ext: "txt", exists: taken.contains).path == "/tmp/dl/call 3.txt")
        #expect(HistoryFiles.freeURL(in: dir, name: "Recording 14:25.webm", ext: "txt", exists: { _ in false }).lastPathComponent == "Recording 14-25.txt")
        #expect(HistoryFiles.freeURL(in: dir, name: "a/b.wav", ext: "txt", exists: { _ in false }).lastPathComponent == "a-b.txt")
    }

    // MARK: transcript page (N2, p12d-04)

    @Test func transcriptWordsMatchTheWeb() throws {
        let segs: [ConsoleSegment] = try ConsoleAPI.decode(Data(#"""
            [{"idx": 0, "start": 0, "end": 4.2, "text": " Hello. ", "speaker": "you", "speaker_key": "you", "speaker_name": "You"},
             {"idx": 1, "start": 4.2, "end": 9.8, "text": "Thanks.", "speaker": "others", "speaker_key": "s1", "speaker_name": "Alex"},
             {"idx": 2, "start": 9.8, "end": 12, "text": "Green.", "speaker": "others", "speaker_key": "s1", "speaker_name": "Alex"},
             {"idx": 3, "start": 3725, "end": 3726, "text": "Later.", "speaker": "others"},
             {"idx": 4, "start": 3726, "end": 3727, "text": "No speaker."}]
            """#.utf8))
        #expect(segs.map(\.who) == ["You", "Alex", "Alex", "Others", ""] && segs.map(\.isYou) == [true, false, false, false, false])
        #expect(Transcript.text(segs) == "You: Hello.\nAlex: Thanks.\nGreen.\nOthers: Later.\nNo speaker.")
        #expect(Transcript.withTimestamps(segs) == "[00:00] You: Hello.\n[00:04] Alex: Thanks.\n[00:09] Alex: Green.\n[1:02:05] Others: Later.\n[1:02:06] No speaker.")
        #expect(Transcript.chip(-1) == "00:00" && Transcript.chip(.nan) == "00:00" && Transcript.chip(59.9) == "00:59")
        #expect(Transcript.colours(segs) == ["s1": 0, "Others": 1])
        #expect(Transcript.playing(segs, at: 0) == 0 && Transcript.playing(segs, at: 9.76) == 2 && Transcript.playing(segs, at: 5) == 1)
        #expect(Transcript.playing([], at: 3) == nil && Transcript.playing(Array(segs.dropFirst()), at: 1) == nil)
    }

    @Test func jobHeaderMetaLine() throws {
        var j = try job(#"{"id": "j", "filename": "a.m4a", "source": "upload", "audio_sec": 760, "language": "en", "language_source": "detected", "status": "done", "created_at": "2026-11-17T16:31:00Z", "segment_count": 186, "worker_label": "This Mac", "model": "large-v3"}"#)
        #expect(j.statusLead == "✓ Done")
        #expect(j.metaParts == ["12:40.0", "English (auto-detected)", "186 segments", j.dateLabel(), "on This Mac", "Large-v3"])
        j.audioSec = 42.5
        j.status = "queued"
        j.queuePosition = 2
        #expect(j.statusLead == "Queued · #2" && j.metaParts.prefix(1) == ["42.5 s"] && !j.metaParts.contains("on This Mac"))
    }
}
