// P8.1 item 2 — tone per app, Mac task S4 (API-CONTRACT "P8.1 — Tone per app"): the new styles in dictate.conf (a new
// setup is Per app, an existing file keeps its value), the app / site headers on /v1/text/cleanup and
// /v1/text/translate only with `auto`, the browser site matcher against dictate/testdata/tones.json, the window title
// never in a request or the log, `tone:off` / `tone:plain-unchanged` pasted silently, an older app's `422 bad_style`
// retried once with light. Fakes only: no model, no live app.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

enum ToneData {
    nonisolated(unsafe) static let v: [String: Any] = try! TestData.json("tones.json")
}

@Suite("P8.1 tone per app: shared vectors (dictate/testdata/tones.json)")
struct ToneVectorTests {
    let v = ToneData.v

    @Test func stylesAndTitles() {
        let c = v["config"] as! [String: Any]
        #expect(CleanupStyle.allCases.map(\.rawValue) == c["styles"] as! [String], "the pop-up order")
        for (raw, title) in c["titles"] as! [String: String] { #expect(CleanupStyle(rawValue: raw)?.title == title) }
        #expect(DictateConfig().storedValues["CLEANUP_STYLE"] == (c["new_setup"] as! [String: String])["CLEANUP_STYLE"])
    }

    @Test func configFiles() throws {
        let s = Scratch(); defer { s.cleanup() }
        for f in (v["config"] as! [String: Any])["files"] as! [[String: Any]] {
            let cfg = try DictateConfig.load(path: s.write(f["text"] as! String))
            #expect(cfg.storedValues["CLEANUP_STYLE"] == f["expect"] as? String, "\(f["name"]!)")
        }
    }

    @Test func aNewSetupIsPerAppAndSavesIt() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.dir + "/new/dictate.conf"
        var c = try DictateConfig.load(path: p)
        #expect(!c.exists && c.cleanupStyle == .auto)
        try c.save(path: p)
        #expect(try String(contentsOfFile: p, encoding: .utf8).contains("\nCLEANUP_STYLE=auto\n"))
        #expect(try DictateConfig.load(path: p).cleanupStyle == .auto)
    }

    @Test func anExistingStyleStays() throws {
        let s = Scratch(); defer { s.cleanup() }
        for style in ["light", "standard", "formal"] {
            let p = s.write("APP_URL=http://127.0.0.1:9000\nCLEANUP=off\nCLEANUP_STYLE=\(style)\n")
            var c = try DictateConfig.load(path: p)
            try c.save(path: p)
            #expect(try DictateConfig.load(path: p).cleanupStyle.rawValue == style, "the owner's \(style) stays")
        }
    }

    // Review S1: an unreadable dictate.conf is not a new setup — the style stays light.
    @Test func anUnreadableFileIsNotANewSetup() {
        #expect(DictateConfig.unreadableDefaults.cleanupStyle == .light)
        var c = DictateConfig.unreadableDefaults
        c.cleanupStyle = .auto
        #expect(c == DictateConfig(), "only the style differs from the new-setup defaults")
    }

    @Test func theSiteListIsTheAppsList() {
        let sites = v["sites"] as! [[String: Any]]
        #expect(SiteHint.sites.map(\.key) == sites.map { $0["key"] as! String })
        for (mine, want) in zip(SiteHint.sites, sites) {
            #expect(mine.name == want["name"] as! String)
            #expect(mine.tails == want["tails"] as! [String], "\(mine.key)")
            #expect(mine.tailPrefix == want["tail_prefix"] as? String, "\(mine.key)")
            #expect(mine.barHead == ((want["bar_head"] as? Bool) ?? false), "\(mine.key)")
            #expect(mine.key.range(of: #"^[a-z0-9-]{1,32}$"#, options: .regularExpression) != nil)
        }
        #expect(SiteHint.browsers == (v["browsers"] as! [String: Any])["mac"] as! [String])
    }

    @Test func titles() {
        for c in v["titles"] as! [[String: Any]] {
            let title = c["title"] as! String
            #expect(SiteHint.match(title: title) == c["site"] as? String, "\(title)")
        }
    }

    @Test func apps() {
        for c in v["apps"] as! [[String: Any]] {
            #expect(SiteHint.site(bundleID: c["app_id"] as? String, title: c["title"] as? String) == c["site"] as? String,
                    "\(c["app_id"] ?? "nil") · \(c["title"] ?? "nil")")
        }
    }

    @Test func answers() {
        for a in v["answers"] as! [[String: Any]] {
            let name = a["name"] as! String
            let ans = AppClient.cleanupAnswer(jsonBody(a["status"] as! Int, a["body"]!))
            let pasted = a["pasted"] as! String
            switch ans.result {
            case let .cleaned(text, _): #expect(text == pasted && a["pill"] as? String == "Done · cleaned up", "\(name)")
            case let .guarded(text, _): #expect(text == pasted && a["pill"] as? String == "Done · pasted", "\(name)")
            default: Issue.record("\(name): \(ans.result)")
            }
            let body = a["body"] as! [String: Any]
            #expect(ans.resolvedStyle == body["style"] as? String, "\(name)")
            #expect(ans.toneSource == (body["tone"] as? [String: Any])?["source"] as? String, "\(name)")
        }
    }
}

@Suite("P8.1 tone per app: the headers and the take", .serialized)
@MainActor
struct ToneTakeTests {
    nonisolated static let title = "Re: [sample] salary review - someone@example.com - Gmail"
    static let mail = DictationApp(id: "com.google.Chrome", name: "Google Chrome",
                                   site: SiteHint.site(bundleID: "com.google.Chrome", title: title))

    func rig(_ t: DictationTransport, style: CleanupStyle, configure: (inout DictateConfig) -> Void = { _ in }) -> Rig {
        let r = Rig(http: t) { $0.cleanup = .on; $0.cleanupStyle = style; configure(&$0) }
        r.take.frontmostApp = { Self.mail }
        return r
    }

    nonisolated static func cleanupReply(_ body: [String: Any]) -> HTTPResponse {
        HTTPResponse(status: 200, body: try! JSONSerialization.data(withJSONObject: body))
    }

    @Test func theSiteIsMatchedAndOnlyItsKeyKept() {
        #expect(Self.mail.site == "gmail")
        let h = DictationTag.appHeaders(Self.mail)
        #expect(h == ["X-Dictation-App-Id": "com.google.Chrome", "X-Dictation-App-Name": "Google%20Chrome",
                      "X-Dictation-Site": "gmail"])
        #expect(DictationTag.appHeaders(DictationApp(id: "x", name: nil, site: "evil.example")) == ["X-Dictation-App-Id": "x"],
                "a key outside the fixed list is never sent")
    }

    @Test func perAppSendsTheAppOnTheCleanupAndTheAudio() async throws {
        let t = DictationTransport(healthyRoutes().merging(["/v1/text/cleanup": Self.cleanupReply(
            ["text": "Hello world.", "cleaned": true, "style": "formal", "model": "sample-model",
             "tone": ["source": "site", "match": "site:gmail"]])]) { _, b in b })
        let r = rig(t, style: .auto)
        await r.dictate()
        #expect(r.take.phase == .pasted && r.paster.delivered.map(\.text) == ["Hello world."])
        let c = try #require(t.requests("/v1/text/cleanup").first)
        #expect(c.headers["X-Dictation-App-Id"] == "com.google.Chrome" && c.headers["X-Dictation-Site"] == "gmail")
        #expect(c.headers["X-Dictation-App-Name"] == "Google%20Chrome")
        #expect((try JSONSerialization.jsonObject(with: c.body) as! [String: Any])["style"] as? String == "auto")
        let up = try #require(t.audio.first)
        #expect(up.headers["X-Dictation-Site"] == "gmail", "the audio upload carries the site too")
        let log = r.logs.lines.joined(separator: "\n")
        #expect(log.contains("cleaned (auto → formal (site site:gmail)"), "\(log)")
        Self.noTitleAnywhere(t, log)
    }

    @Test(arguments: [CleanupStyle.light, .standard, .formal, .casual, .plain])
    func anExplicitStyleSendsNoAppOnTextCalls(style: CleanupStyle) async throws {
        let t = DictationTransport(healthyRoutes().merging(["/v1/text/cleanup": cleanedReply()]) { _, b in b })
        let r = rig(t, style: style)
        await r.dictate()
        let c = try #require(t.requests("/v1/text/cleanup").first)
        #expect(c.headers.keys.filter { $0.hasPrefix("X-Dictation-App") || $0 == "X-Dictation-Site" }.isEmpty)
        #expect((try JSONSerialization.jsonObject(with: c.body) as! [String: Any])["style"] as? String == style.rawValue)
        #expect(t.audio.first?.headers["X-Dictation-App-Id"] == "com.google.Chrome", "item 1 headers stay on the audio")
    }

    @Test func perAppSendsTheAppOnTheTranslate() async throws {
        let t = DictationTransport(healthyRoutes().merging(["/v1/text/translate": Self.cleanupReply(
            ["text": "Bonjour.", "style": "casual", "tone": ["source": "category", "match": "chat"]])]) { _, b in b })
        let r = rig(t, style: .auto) { $0.translateTarget = "fr" }
        await r.dictate(.menu(.translate))
        let c = try #require(t.requests("/v1/text/translate").first)
        #expect(c.headers["X-Dictation-App-Id"] == "com.google.Chrome" && c.headers["X-Dictation-Site"] == "gmail")
        #expect((try JSONSerialization.jsonObject(with: c.body) as! [String: Any])["style"] as? String == "auto")
        #expect(r.paster.delivered.map(\.text) == ["Bonjour."])
        #expect(r.logs.lines.joined(separator: "\n").contains("style auto → casual"))
        Self.noTitleAnywhere(t, r.logs.lines.joined(separator: "\n"))
    }

    @Test func translateWithoutCleanupSendsNoApp() async throws {
        let t = DictationTransport()
        let r = rig(t, style: .auto) { $0.translateTarget = "fr"; $0.cleanup = .off }
        await r.dictate(.menu(.translate))
        let c = try #require(t.requests("/v1/text/translate").first)
        #expect(c.headers["X-Dictation-App-Id"] == nil && c.headers["X-Dictation-Site"] == nil)
    }

    @Test(arguments: ["tone:off", "tone:plain-unchanged"])
    func aToneAnswerPastesTheInputSilently(reason: String) async throws {
        let t = DictationTransport(healthyRoutes().merging(["/v1/text/cleanup": Self.cleanupReply(
            ["text": "hello world", "cleaned": false, "reason": reason, "style": reason == "tone:off" ? "off" : "plain",
             "tone": ["source": "rule", "match": "com.google.Chrome"]])]) { _, b in b })
        let r = rig(t, style: .auto)
        await r.dictate()
        #expect(r.take.phase == .pasted, "no fallback reason: a plain Done · pasted")
        #expect(r.paster.delivered.map(\.text) == ["hello world"] && !r.take.canRetryCleanup)
        #expect(r.take.history == ["listening", "transcribing", "cleaning-up", "typing", "done-pasted"])
        #expect(r.logs.lines.contains { $0.contains("\(reason) (auto → ") && $0.contains("pasting the text as it is") })
    }

    @Test func anOlderAppRefusingAutoIsAskedAgainWithLight() async throws {
        let hits = Counter()
        let t2 = FakeTransport { req throws(TransportError) in
            let all = healthyRoutes()
            if req.url.path == "/v1/text/cleanup" {
                return hits.next() == 1 ? json(422, #"{"error": "unsupported style: auto", "code": "bad_style"}"#) : cleanedReply()
            }
            return all[req.url.path] ?? json(404, "{}")
        }
        let r2 = Rig(transport: t2) { $0.cleanup = .on; $0.cleanupStyle = .auto }
        r2.take.frontmostApp = { Self.mail }
        await r2.dictate()
        let calls = t2.requests("/v1/text/cleanup")
        #expect(calls.count == 2 && r2.paster.delivered.map(\.text) == [cleanedText])
        let styles = calls.map { (try! JSONSerialization.jsonObject(with: $0.body) as! [String: Any])["style"] as? String }
        #expect(styles == ["auto", "light"])
        #expect(calls[1].headers["X-Dictation-App-Id"] == nil, "light is explicit: no app headers")
        #expect(r2.logs.lines.contains { $0.contains("no Per app style — used light") })
    }

    @Test func retryCleanupReusesTheTakesApp() async throws {
        let hits = Counter()
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/cleanup" {
                return hits.next() == 1 ? json(504, #"{"error": "slow", "code": "timeout"}"#) : cleanedReply()
            }
            return healthyRoutes()[req.url.path] ?? json(404, "{}")
        }
        let r = Rig(transport: t) { $0.cleanup = .on; $0.cleanupStyle = .auto }
        r.take.frontmostApp = { Self.mail }
        await r.dictate()
        #expect(r.take.phase == .pastedRaw(.tooSlow))
        r.take.frontmostApp = { DictationApp(id: "com.apple.Terminal", name: "Terminal") }   // the user moved on
        #expect(r.take.retryCleanup())
        await r.take.waitForWork()
        #expect(r.take.phase == .cleanedCopied)
        let calls = t.requests("/v1/text/cleanup")
        #expect(calls.count == 2 && calls.allSatisfy { $0.headers["X-Dictation-App-Id"] == "com.google.Chrome" && $0.headers["X-Dictation-Site"] == "gmail" })
    }

    @Test func retryCleanupWithToneOffStaysAsSpoken() async throws {
        let hits = Counter()
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/cleanup" {
                return hits.next() == 1 ? json(504, #"{"error": "slow", "code": "timeout"}"#)
                    : Self.cleanupReply(["text": "hello world", "cleaned": false, "reason": "tone:off", "style": "off"])
            }
            return healthyRoutes()[req.url.path] ?? json(404, "{}")
        }
        let r = Rig(transport: t) { $0.cleanup = .on; $0.cleanupStyle = .auto }
        await r.dictate()
        #expect(r.take.retryCleanup())
        await r.take.waitForWork()
        #expect(r.take.phase == .pastedRaw(.failed("clean-up is off for this app")))
        #expect(r.paster.delivered.count == 1, "never pasted twice")
    }

    // Review W1: the site hint runs after the recorder started, off the main actor, and only the upload waits.
    @Test func theSiteHintNeverHoldsTheRecordingUp() async throws {
        let t = DictationTransport()
        let r = Rig(http: t) { $0.cleanup = .on; $0.cleanupStyle = .auto }
        let box = HintBox()
        let recorder = r.recorder
        r.take.frontmostApp = { DictationApp(id: "com.google.Chrome", name: "Google Chrome") }
        r.take.siteHint = { app in
            let started = await MainActor.run { recorder.startedWith.count }
            box.record(startedBefore: started, onMain: onMainThread(), app: app.id)
            try? await Task.sleep(nanoseconds: 150_000_000)
            box.done()
            return SiteHint.site(bundleID: app.id, title: Self.title)
        }
        r.take.pressed(.menu(.dictate))
        #expect(r.take.phase == .listening && r.recorder.startedWith.count == 1, "recording started without waiting")
        #expect(!box.returned)
        r.take.released(.menu(.dictate))
        r.clock.advance(1)
        r.take.pressed(.menu(.dictate)); r.take.released(.menu(.dictate))
        await r.take.waitForWork()
        #expect(box.calls == 1 && box.startedBefore == 1 && !box.onMain && box.app == "com.google.Chrome")
        let up = try #require(t.audio.first)
        #expect(up.headers["X-Dictation-Site"] == "gmail", "the upload waited for the slow hint")
        #expect(t.requests("/v1/text/cleanup").first?.headers["X-Dictation-Site"] == "gmail")
        #expect(r.take.takeApp?.site == "gmail")
        Self.noTitleAnywhere(t, r.logs.lines.joined(separator: "\n"))
    }

    @Test func noSiteHintForAnAppThatIsNotABrowser() async throws {
        let t = DictationTransport()
        let r = Rig(http: t) { $0.cleanup = .on; $0.cleanupStyle = .auto }
        let box = HintBox()
        r.take.frontmostApp = { DictationApp(id: "com.apple.mail", name: "Mail") }
        r.take.siteHint = { app in box.record(startedBefore: 0, onMain: false, app: app.id); return "gmail" }
        await r.dictate()
        #expect(box.calls == 0 && t.audio.first?.headers["X-Dictation-Site"] == nil)
    }

    @Test func aHintOutsideTheListIsDropped() async throws {
        let t = DictationTransport()
        let r = Rig(http: t) { $0.cleanup = .on; $0.cleanupStyle = .auto }
        r.take.frontmostApp = { DictationApp(id: "com.apple.Safari", name: "Safari") }
        r.take.siteHint = { _ in "Inbox - Gmail" }
        await r.dictate()
        #expect(t.audio.first?.headers["X-Dictation-Site"] == nil && r.take.takeApp?.site == nil)
    }

    // Review S3: an older app refusing casual / plain is asked again with light too.
    @Test(arguments: [CleanupStyle.casual, .plain])
    func anOlderAppRefusingANewStyleIsAskedAgainWithLight(style: CleanupStyle) async throws {
        let hits = Counter()
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/cleanup" {
                return hits.next() == 1 ? json(422, #"{"error": "unsupported style", "code": "bad_style"}"#) : cleanedReply()
            }
            return healthyRoutes()[req.url.path] ?? json(404, "{}")
        }
        let r = Rig(transport: t) { $0.cleanup = .on; $0.cleanupStyle = style }
        await r.dictate()
        let styles = t.requests("/v1/text/cleanup").map { (try! JSONSerialization.jsonObject(with: $0.body) as! [String: Any])["style"] as? String }
        #expect(styles == [style.rawValue, "light"] && r.paster.delivered.map(\.text) == [cleanedText])
        #expect(r.logs.lines.contains { $0.contains("no \(style.title) style — used light") })
    }

    @Test func anExplicitOldStyleIsNeverRetried() async throws {
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/cleanup" { return json(422, #"{"error": "unsupported style", "code": "bad_style"}"#) }
            return healthyRoutes()[req.url.path] ?? json(404, "{}")
        }
        let r = Rig(transport: t) { $0.cleanup = .on; $0.cleanupStyle = .formal }
        await r.dictate()
        #expect(t.requests("/v1/text/cleanup").count == 1)
    }

    @Test func anOlderAppRefusingAutoOnTranslateIsAskedAgainWithLight() async throws {
        let hits = Counter()
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/translate" {
                return hits.next() == 1 ? json(422, #"{"error": "unsupported style", "code": "bad_style"}"#) : textReply("Bonjour.")
            }
            return healthyRoutes()[req.url.path] ?? json(404, "{}")
        }
        let r = Rig(transport: t) { $0.cleanup = .on; $0.cleanupStyle = .auto; $0.translateTarget = "fr" }
        r.take.frontmostApp = { Self.mail }
        await r.dictate(.menu(.translate))
        let calls = t.requests("/v1/text/translate")
        #expect(calls.count == 2 && calls[1].headers["X-Dictation-App-Id"] == nil && r.paster.delivered.map(\.text) == ["Bonjour."])
    }

    // Review S2: plain-unchanged is `cleaned: false` on both paths — the input as it is, never marked cleaned.
    @Test func retryCleanupWithPlainUnchangedCopiesTheInputAsItIs() async throws {
        let hits = Counter()
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/cleanup" {
                return hits.next() == 1 ? json(504, #"{"error": "slow", "code": "timeout"}"#)
                    : Self.cleanupReply(["text": "hello world", "cleaned": false, "reason": "tone:plain-unchanged", "style": "plain"])
            }
            return healthyRoutes()[req.url.path] ?? json(404, "{}")
        }
        let r = Rig(transport: t) { $0.cleanup = .on; $0.cleanupStyle = .plain }
        await r.dictate()
        #expect(r.take.retryCleanup())
        await r.take.waitForWork()
        #expect(r.take.phase == .copied && r.take.last?.cleaned == false && r.take.last?.text == "hello world")
        #expect(r.paster.copied == ["hello world"] && r.paster.delivered.count == 1, "copied, never pasted twice")
    }

    static func noTitleAnywhere(_ t: DictationTransport, _ log: String) {
        for req in t.requests {
            let all = req.headers.values.joined(separator: "\n") + String(decoding: req.body, as: UTF8.self)
            #expect(!all.contains("salary") && !all.contains("someone@example.com") && !all.contains("Gmail"))
        }
        #expect(!log.contains("salary") && !log.contains("someone@example.com"))
    }
}

final class Counter: @unchecked Sendable {
    private let lock = NSLock()
    private var n = 0
    func next() -> Int { lock.withLock { n += 1; return n } }
}

final class HintBox: @unchecked Sendable {
    private let lock = NSLock()
    private var _calls = 0, _started = -1, _onMain = true, _app: String? = nil, _returned = false
    func record(startedBefore: Int, onMain: Bool, app: String?) {
        lock.withLock { _calls += 1; _started = startedBefore; _onMain = onMain; _app = app }
    }
    var calls: Int { lock.withLock { _calls } }
    var startedBefore: Int { lock.withLock { _started } }
    var onMain: Bool { lock.withLock { _onMain } }
    var app: String? { lock.withLock { _app } }
    var returned: Bool { lock.withLock { _returned } }
    func done() { lock.withLock { _returned = true } }
}

/// Thread.isMainThread from a synchronous context (not allowed directly in async code).
func onMainThread() -> Bool { Thread.isMainThread }
