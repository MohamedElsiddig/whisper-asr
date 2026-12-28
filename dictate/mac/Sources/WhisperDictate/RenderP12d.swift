// `--render-p12d <dir>`: P12 N1 (the native ConsoleShell) for the post-build design check against review-out/p12d — 01 the
// shell on Notes (web fallback), 02 a–d the connecting states (password, certificate changed, can't reach, server newer) +
// server older, 02 f–i p12w-5 (Starting the server…, not set up, can't start, didn't answer), 03 History (and its loading
// / empty states), 04 the transcript page (bubbles + player with a mark, Full text, audio deleted, audio loading) from
// dictate/testdata/console/job.json, 05 the saved copies (Can't reach with Show Saved Copies, History with j1/j2 saved and the
// rest Not saved, a saved transcript, Not saved; a throwaway cache in the temp folder); light + dark, 2×, 1280 × 800 like the approved "small" images; the real window, toolbar included. [sample] data
// only: no server, no Keychain, no browser (Open does nothing).
import AppKit
import DictateConsole
import DictateCore
import SwiftUI

extension RenderUI {
    @MainActor static func runP12d(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        let health = try d.decode(ConsoleHealth.self, from: Data(#"""
            {"status": "healthy", "app": {"version": "0.1.0", "api": 1}, "worker": {"online": true, "device": "mlx", "model": "large-v3-turbo"}}
            """#.utf8))
        // [sample] rows, dated in this Mac's zone so the Date column reads as drawn.
        let iso = ISO8601DateFormatter()
        iso.timeZone = .current
        let year = Calendar.current.component(.year, from: Date())
        func at(_ day: Int, _ h: Int, _ m: Int) -> String {
            iso.string(from: Calendar.current.date(from: DateComponents(year: year, month: 11, day: day, hour: h, minute: m))!)
        }
        let rows = [
            #"{"id": "j1", "filename": "call-1118-1000.wav", "source": "meeting", "audio_sec": 2712, "language": "en", "language_source": "detected", "status": "done", "created_at": "\#(at(18, 10, 0))", "speed_x": 14.2, "segment_count": 300, "model": "large-v3-turbo", "meeting": {"id": "m1", "title": "Q4 launch sync", "platform": "teams", "attendees": 5, "open_action_items": 4}}"#,
            #"{"id": "j2", "filename": "Site visit notes.m4a", "source": "upload", "audio_sec": 760, "language": "en", "language_source": "detected", "status": "done", "created_at": "\#(at(17, 16, 30))", "speed_x": 13.0, "segment_count": 80, "model": "large-v3-turbo"}"#,
            #"{"id": "j3", "filename": "call-1117-0915.wav", "source": "meeting", "audio_sec": 1865, "language": "en", "language_source": "detected", "status": "done", "created_at": "\#(at(17, 9, 15))", "speed_x": 18.4, "segment_count": 200, "model": "large-v3-turbo", "meeting": {"id": "m2", "title": "Design review", "platform": "meet", "attendees": 3, "open_action_items": 0}}"#,
            #"{"id": "j4", "filename": "Recording 14:25.webm", "source": "record", "audio_sec": 482, "language": "ar", "language_source": "detected", "status": "running", "progress": 0.42, "created_at": "\#(at(16, 14, 25))", "model": "large-v3-turbo"}"#,
            #"{"id": "j5", "filename": "podcast-episode-12.mp3", "source": "link", "audio_sec": 3730, "language": "en", "language_source": "detected", "status": "done", "created_at": "\#(at(15, 11, 56))", "speed_x": 23.1, "segment_count": 400, "model": "large-v3-turbo"}"#,
            #"{"id": "j6", "filename": "interview-raw.wav", "source": "upload", "audio_sec": 1367, "language_req": "ar", "status": "failed", "error": "worker offline", "created_at": "\#(at(14, 9, 2))", "model": "large-v3-turbo", "audio_available": true}"#,
        ]
        let jobs = try rows.map { try d.decode(ConsoleJob.self, from: Data($0.utf8)) }
        let fp = { (b: [UInt8]) in TLSFingerprint(sha256: Data(b + [UInt8](repeating: 0, count: 32 - b.count)))! }
        let changed = CertificateIssue.changed(CertificateChange(origin: "https://app.local", pinned: fp([0xA1, 0xB2, 0xC3, 0xD4]),
                                                                 now: fp([0x9F, 0x8E, 0x7D, 0x6C])))
        let states: [(String, ConsoleSection, ConsoleModel.State, [ConsoleJob], Bool)] = [
            ("01-shell-notes", .notes, .connected, jobs, true),
            ("02a-password", .history, .needsPassword(wrong: false), [], true),
            ("02a-password-wrong", .history, .needsPassword(wrong: true), [], true),
            ("02b-certificate-changed", .history, .certificate(changed), [], true),
            ("02c-unreachable", .history, .unreachable("sample"), Array(jobs.prefix(3)), false),
            ("02d-server-newer", .history, .serverNewer, Array(jobs.prefix(3)), true),
            ("02e-server-older", .history, .serverOlder, [], true),
            ("02f-starting", .history, .starting(seconds: 14), [], false),
            ("02g-not-set-up", .history, .notSetUp, [], false),
            ("02h-cannot-start", .history, .cannotStart, [], false),
            ("02i-no-answer", .history, .noAnswer, [], false),
            ("03-history", .history, .connected, jobs, true),
            ("03-history-not-updating", .history, .connected, jobs, false),
            ("03-history-loading", .history, .connecting, [], false),
            ("03-history-empty", .history, .connected, [], true),
        ]
        // p12d-04: the job page vector; the player points at a file that is never read (the render draws, nothing plays).
        let vector = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("testdata/console/job.json")
        let detailJSON = try JSONSerialization.jsonObject(with: Data(contentsOf: vector)) as? [String: Any]
        let detail = try d.decode(JobDetail.self, from: JSONSerialization.data(withJSONObject: detailJSON?["detail"] ?? [:]))
        let sampleAudio = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("p12d-sample-audio.m4a")
        let jobStates: [(String, ConsoleModel.AudioState, Bool)] = [
            ("04-transcript", .ready(sampleAudio), false),
            ("04-full-text", .ready(sampleAudio), true),
            ("04-audio-deleted", .deleted, false),
            ("04-audio-loading", .loading, false),
        ]
        // [sample] saved copies for 05: the History page, and j1 + j2 opened once online.
        let cacheRoot = NSTemporaryDirectory() + "p12d-render-cache"
        try? FileManager.default.removeItem(atPath: cacheRoot)
        defer { try? FileManager.default.removeItem(atPath: cacheRoot) }
        let cache = ConsoleCache(root: cacheRoot, origin: ServerURL.origin(of: "https://app.local") ?? "https://app.local")
        cache.saveJobs(Data(#"{"items": [\#(rows.joined(separator: ","))]}"#.utf8), retentionDays: nil)
        let detailRaw = try JSONSerialization.data(withJSONObject: detailJSON?["detail"] ?? [:])
        for id in ["j1", "j2"] { cache.saveJob(id, detailRaw, retentionDays: nil) }
        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            for (key, section, state, list, live) in states {
                let m = ConsoleModel(appURL: "https://app.local", secrets: MemorySecretStore())
                m.preview(state, health: health, jobs: list, feedLive: live)
                let ui = ConsoleViewState()
                ui.section = section
                if key == "03-history" { ui.selected = "j2" }
                if key.hasPrefix("02a") { ui.typed = "sample-pw" }
                let path = "\(dir)/p12d-\(key)-\(name).png"
                try writeWindow(ConsoleShell(model: m, ui: ui, actions: ConsoleActions(open: { _ in }), inlineSheet: true), appearance, path)
                written.append(path)
            }
            for (key, audio, fullText) in jobStates {
                let m = ConsoleModel(appURL: "https://app.local", secrets: MemorySecretStore())
                m.preview(.connected, health: health, jobs: jobs, openJob: detail, audio: audio)
                let ui = ConsoleViewState()
                ui.fullText = fullText
                ui.player.load(audio)
                ui.player.time = 6                                       // on Alex's line: the playing outline
                let path = "\(dir)/p12d-\(key)-\(name).png"
                try writeWindow(ConsoleShell(model: m, ui: ui, actions: ConsoleActions(open: { _ in })), appearance, path)
                ui.player.load(.none)
                written.append(path)
            }
            // N3 saved copies (p12d-02c banner, p12w-3 words): History, an opened saved transcript, an unsaved job.
            for (key, open, notSaved) in [("05-saved-unreachable", nil, nil), ("05-saved-history", nil, nil), ("05-saved-transcript", detail, nil),
                                          ("05-saved-not-saved", nil, "j3")] as [(String, JobDetail?, String?)] {
                let m = ConsoleModel(appURL: "https://app.local", secrets: MemorySecretStore(), cacheRoot: cacheRoot)
                if key == "05-saved-unreachable" {
                    m.preview(.unreachable("sample"), health: health, jobs: Array(jobs.prefix(3)), feedLive: false)
                } else {
                    m.preview(.connected, health: health, jobs: jobs, feedLive: false, openJob: open, savedMode: true, notSavedID: notSaved)
                }
                let path = "\(dir)/p12d-\(key)-\(name).png"
                try writeWindow(ConsoleShell(model: m, ui: ConsoleViewState(), actions: ConsoleActions(open: { _ in })), appearance, path)
                written.append(path)
            }
        }
        return written
    }

    /// The real console window, toolbar included (the SwiftUI toolbar lives in the title bar, outside the content view),
    /// ordered in far off screen for a moment so AppKit lays the toolbar out, then drawn from its frame view.
    @MainActor static func writeWindow(_ root: some View, _ appearance: NSAppearance.Name, _ path: String) throws {
        let w = KeyRenderWindow(contentRect: NSRect(origin: .zero, size: Theme.consoleSize), styleMask: ConsoleWindowController.style,
                                backing: .buffered, defer: false)
        w.appearance = NSAppearance(named: appearance)
        w.colorSpace = .sRGB
        ConsoleWindowController.dress(w, root)
        w.setFrameOrigin(NSPoint(x: -20000, y: -20000))
        w.orderFrontRegardless()
        defer { w.orderOut(nil) }
        RunLoop.main.run(until: Date().addingTimeInterval(0.4))
        guard let frame = w.contentView?.superview, let rep = frame.bitmapImageRepForCachingDisplay(in: frame.bounds) else {
            throw AppIconError(description: "no bitmap for \(path)")
        }
        frame.cacheDisplay(in: frame.bounds, to: rep)
        guard let png = rep.representation(using: .png, properties: [:]) else { throw AppIconError(description: "no png for \(path)") }
        try png.write(to: URL(fileURLWithPath: path))
    }
}
