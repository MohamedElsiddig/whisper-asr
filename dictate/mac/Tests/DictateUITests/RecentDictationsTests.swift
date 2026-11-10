// #72-4 (approved 9 Nov): the menu's Recent Dictations ›: 5 rows (time · one line · app), a failed row disabled with a
// red Failed, Open Dictation History…, the Loading / No dictations yet / history off / can't reach states, Arabic right
// to left, the `Copied · Mail 13:21` pill (2 s); the loader against the in-process fake app (never the live app).
import DictateCore
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

enum RDData {
    nonisolated(unsafe) static let vectors: [String: Any] = {
        let here = URL(fileURLWithPath: #filePath)     // …/dictate/mac/Tests/DictateUITests/RecentDictationsTests.swift
        let p = here.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("testdata/dictation.json")
        return try! JSONSerialization.jsonObject(with: Data(contentsOf: p)) as! [String: Any]
    }()
    static var list: [String: Any] { vectors["list"] as! [String: Any] }
    static var answerBody: String {
        String(decoding: try! JSONSerialization.data(withJSONObject: list["answer"]!), as: UTF8.self)
    }
    static var items: [RecentDictation] {
        guard case let .list(items, _) = AppClient.classifyDictations(HTTPResponse(status: 200, body: Data(answerBody.utf8))) else {
            fatalError("vector answer")
        }
        return items
    }
    static let utc = TimeZone(identifier: "UTC")!
}

func flat(_ m: RecentDictationsMenu) -> [String] {
    m.entries.map { e in
        switch e {
        case let .header(t): return "header:\(t)"
        case let .row(r): return "row:\(r.id):\(r.enabled ? "enabled" : "disabled")"
        case let .note(t, error): return "note:\(t)\(error ? ":error" : "")"
        case let .action(a, t): return "action:\(a):\(t)"
        case .separator: return "separator"
        }
    }
}

@Suite("#72-4 Recent Dictations: words and states")
struct RecentDictationsContentTests {
    @Test func fiveRowsFromTheSharedVector() throws {
        let m = RecentDictationsMenu.make(.loaded(items: RDData.items, keepHistory: true), timeZone: RDData.utc)
        #expect(flat(m) == ["header:Click to copy", "row:d-0001-aaaa:enabled", "row:d-0002-bbbb:enabled",
                            "row:d-0003-cccc:disabled", "row:d-0004-dddd:enabled", "row:d-0005-eeee:enabled",
                            "separator", "action:openHistory:Open Dictation History…"])
        let rows = m.entries.compactMap { if case let .row(r) = $0 { return r } else { return nil } }
        for (r, v) in zip(rows, try #require(RDData.list["rows"] as? [[String: Any]])) {
            #expect(r.id == v["id"] as? String)
            #expect(r.time == v["time"] as? String && r.line == v["line"] as? String, "\(r.id): \(r.line)")
            #expect(r.app == v["app"] as? String && r.failed == v["failed"] as? Bool && r.rtl == v["rtl"] as? Bool, "\(r.id)")
            #expect(r.accessibilityLabel == v["label"] as? String, "\(r.id): \(r.accessibilityLabel)")
            #expect(r.line.count <= RecentDictationsMenu.lineLimit)
        }
    }

    @Test func aRunningTakeIsADisabledTranscribingRow() throws {
        let v = try #require(RDData.list["running"] as? [String: Any])
        let item = try #require(RDData.items.last)
        let r = RecentDictationsMenu.row(item, timeZone: RDData.utc)
        let want = v["row"] as! [String: Any]
        #expect(r.running && !r.enabled && !r.failed)
        #expect(r.line == want["line"] as? String && r.app == want["app"] as? String && r.accessibilityLabel == want["label"] as? String)
    }

    @Test func theStates() {
        #expect(flat(.make(.loading)) == ["note:Loading…", "separator", "action:openHistory:Open Dictation History…"])
        #expect(flat(.make(.loaded(items: [], keepHistory: true))) == ["note:No dictations yet", "separator",
                                                                        "action:openHistory:Open Dictation History…"])
        #expect(flat(.make(.loaded(items: RDData.items, keepHistory: false))) == ["note:Dictation history is off",
                                                                                   "action:turnOn:Turn On in Whisper ASR…"])
        #expect(flat(.make(.unreachable)) == ["note:Can't reach Whisper ASR:error", "action:tryAgain:Try Again"])
        #expect(flat(.make(.failed("wrong password"))) == ["note:Couldn't load dictations:error", "action:tryAgain:Try Again"])
    }

    @Test func neverMoreThanFiveRows() {
        let many = (0..<9).map { RecentDictation(id: "id-\($0)-0000", createdAt: Date(), status: .ok, copy: "[sample] \($0)",
                                                 client: "mac", appName: nil) }
        let m = RecentDictationsMenu.make(.loaded(items: many, keepHistory: true))
        #expect(m.entries.filter { if case .row = $0 { return true } else { return false } }.count == 5)
    }

    @Test func oneLineAndDirection() {
        #expect(RecentDictationsMenu.oneLine("a\n\nb\tc  ", limit: 48) == "a b c")
        #expect(RecentDictationsMenu.oneLine(String(repeating: "x", count: 60), limit: 48) == String(repeating: "x", count: 47) + "…")
        #expect(RecentDictationsMenu.isRightToLeft("سأتأخر عشر دقائق"))
        #expect(RecentDictationsMenu.isRightToLeft("  «שלום»"))
        #expect(!RecentDictationsMenu.isRightToLeft("13 Hello مرحبا"), "the first strong letter decides")
        #expect(!RecentDictationsMenu.isRightToLeft("[sample] docker"))
    }

    @Test func bidiControlsFromTheServerAreDropped() {
        let evil = "\u{202E}[sample] abc\u{2066} def\u{2069}\u{202A}"
        #expect(RecentDictationsMenu.oneLine(evil, limit: 48) == "[sample] abc def")
        let d = RecentDictation(id: "bidi-0001", createdAt: nil, status: .ok, copy: evil, client: "mac", appName: "\u{202E}Mail\u{202C}")
        let r = RecentDictationsMenu.row(d)
        #expect(r.line == "[sample] abc def" && r.app == "Mail" && !r.rtl)
        #expect(!r.line.unicodeScalars.contains { (0x202A...0x202E).contains($0.value) || (0x2066...0x2069).contains($0.value) })
        let only = RecentDictation(id: "bidi-0002", createdAt: nil, status: .ok, copy: "x", client: "linux", appName: "\u{2067}\u{2069}")
        #expect(RecentDictationsMenu.row(only).app == "Linux", "a name of only controls counts as none")
    }

    @Test func theCopiedPill() throws {
        let rows = RecentDictationsMenu.make(.loaded(items: RDData.items, keepHistory: true), timeZone: RDData.utc).entries
            .compactMap { if case let .row(r) = $0 { return r } else { return nil } }
        let p = RecentDictationsMenu.copiedPill(rows[0])
        #expect(p.title == "Copied · Mail 13:21" && p.subtitle.isEmpty && p.dwell == 2 && p.action == nil)
        let noApp = RecentDictationRow(id: "x", time: "09:05", line: "x", app: nil, failed: false, running: false, rtl: false,
                                       accessibilityLabel: "")
        #expect(RecentDictationsMenu.copiedPill(noApp).title == "Copied · 09:05")
    }
}

@MainActor @Suite("#72-4 Recent Dictations: the loader", .serialized)
struct RecentDictationsLoaderTests {
    final class Clock { var t = 100.0 }

    func loader(_ url: String, password: String = "", clock: Clock = Clock()) -> RecentDictationsLoader {
        var c = DictateConfig()
        c.appURL = url
        c.password = password
        return RecentDictationsLoader(client: { AppClient(config: c, transport: URLSessionTransport()) },
                                      timeZone: RDData.utc, now: { clock.t })
    }

    @Test func opensLoadingThenTheRowsAndCachesUntilTheNextTake() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        app.update { $0.dictationsBody = RDData.answerBody; $0.password = "pw" }
        let clock = Clock()
        let l = loader(url, password: "pw", clock: clock)
        var seen: [[String]] = []
        l.onChange = { seen.append(flat($0)) }
        #expect(l.state == .loading && flat(l.menu).first == "note:Loading…")
        await l.menuWillOpen()?.value
        #expect(seen.count == 1 && seen[0].first == "header:Click to copy")
        let get = try #require(app.requests(path: "/v1/dictations").first)
        #expect(get.method == "GET" && get.query == "limit=5" && get.header("authorization") == "Bearer pw")
        #expect(l.menuWillOpen() == nil && l.fetches == 1, "a fresh list is not read again")
        clock.t += 61
        await l.menuWillOpen()?.value
        #expect(l.fetches == 2, "older than a minute: read again")
        l.invalidate()
        app.update { $0.dictationsBody = #"{"items": [], "keep_history": true}"# }
        let task = l.menuWillOpen()
        if case .loaded = l.state {} else { Issue.record("the cached rows stay while the refresh runs: \(l.state)") }
        await task?.value
        #expect(l.fetches == 3 && flat(l.menu).first == "note:No dictations yet")
    }

    @Test func aClickCopiesOnlyARowWithText() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        app.update { $0.dictationsBody = RDData.answerBody }
        let l = loader(url)
        await l.fetch()?.value
        let ok = try #require(l.item("d-0001-aaaa"))
        #expect(ok.text == "[sample] Hi Sara, thanks for the notes. I'll send the revised plan by Friday.")
        #expect(ok.row.app == "Mail" && ok.row.time == "13:21")
        #expect(l.item("d-0002-bbbb")?.text == "[sample] can we move the\nstand-up to ten thirty", "the whole text, not the line")
        #expect(l.item("d-0003-cccc") == nil, "a failed take has nothing to copy")
        #expect(l.item("gone-0000") == nil)
        #expect(app.requests.allSatisfy { $0.method == "GET" }, "copying never calls the app (and never pastes)")
    }

    @Test func historyOff() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        app.update { $0.dictationHistory = false }
        let l = loader(url)
        await l.fetch()?.value
        #expect(flat(l.menu) == ["note:Dictation history is off", "action:turnOn:Turn On in Whisper ASR…"])
        #expect(l.item("d-0001-aaaa") == nil)
    }

    @Test func unreachableAndErrorsReadAgainOnTheNextOpening() async throws {
        let app = FakeApp()
        let url = try await app.start()
        app.stop()
        let l = loader(url)
        await l.menuWillOpen()?.value
        #expect(l.state == .unreachable && flat(l.menu) == ["note:Can't reach Whisper ASR:error", "action:tryAgain:Try Again"])
        #expect(l.menuWillOpen() != nil, "a failed read is tried again")

        let app2 = FakeApp()
        let url2 = try await app2.start()
        defer { app2.stop() }
        app2.update { $0.dictationsStatus = 500; $0.dictationsBody = #"{"error": "boom"}"# }
        let l2 = loader(url2)
        await l2.fetch()?.value
        #expect(l2.state == .failed("boom") && flat(l2.menu).first == "note:Couldn't load dictations:error")
        app2.update { $0.dictationsStatus = 200; $0.dictationsBody = RDData.answerBody }
        await l2.fetch()?.value                     // Try Again
        if case .loaded = l2.state {} else { Issue.record("\(l2.state)") }
    }

    @Test func anOlderAnswerNeverOverwritesANewerOne() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        app.update { $0.dictationsBody = RDData.answerBody }
        let l = loader(url)
        let first = l.fetch()
        let second = l.fetch()
        await first?.value
        await second?.value
        #expect(l.fetches == 2)
        if case let .loaded(items, _) = l.state { #expect(items.count == 6) } else { Issue.record("\(l.state)") }
    }
}
