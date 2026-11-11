// P8.1 item 5 — #76-1 A (the pill grows upward to two lines with the preview's words) and #76-2 (Settings → Recording →
// Show words while speaking, greyed when the console's master switch is off). Pure models only.
@testable import DictateCore
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite("#76-1 A pill: the streaming preview")
struct PreviewPillTests {
    func pill(_ snap: PreviewSnapshot, _ f: (inout PillInput) -> Void = { _ in }) -> PillContent { at(.listening, snap, f) }

    func at(_ p: TakePhase, _ snap: PreviewSnapshot, _ f: (inout PillInput) -> Void = { _ in }) -> PillContent {
        var i = PillInput(phase: p)
        i.language = "en"
        i.elapsed = 12
        i.preview = snap
        f(&i)
        return PillContent.make(i)
    }

    func live(_ stable: String, _ tentative: String = "", state: PreviewState = .live) -> PreviewSnapshot {
        PreviewSnapshot(state: state, stable: stable, tentative: tentative, seq: 3)
    }

    @Test func offIsExactlyTodaysPill() {
        let today = PillContent.make({ var i = PillInput(phase: .listening); i.language = "en"; i.elapsed = 12; return i }())
        #expect(pill(PreviewSnapshot()) == today)
        #expect(today.preview == nil && today.height == 56 && today.subtitle == "Dictate · English")
    }

    @Test func beforeTheFirstWordsTodaysPillNoEmptyBox() {
        let c = pill(PreviewSnapshot(state: .waiting))
        #expect(c.preview == nil && c.height == 56 && c.subtitle == "Dictate · English")
    }

    @Test func wordsGrowThePillToTwoLines() {
        let c = pill(live("Hi Sam, the report is ready and", "I'll send it"))
        #expect(c.height == 94)
        #expect(c.preview == PillPreview(stable: "Hi Sam, the report is ready and", tentative: "I'll send it", dimmed: false, direction: .ltr))
        // Today's row is unchanged: the timer, the mode line, the bars and the stop button.
        #expect(c.title == "00:12" && c.subtitle == "Dictate · English" && c.glyph == .bars && c.action == .stop && c.cancellable)
        #expect(c.preview?.spoken == "Hi Sam, the report is ready and", "VoiceOver: settled words only")
        #expect(c.tooltip == PillContent.previewTooltip)
    }

    @Test func aLongTakeKeepsTheTailWithAnEllipsis() {
        let long = (1...40).map { "word\($0)" }.joined(separator: " ")
        let c = pill(live(long, "still changing"))
        let p = c.preview!
        #expect(p.stable.hasPrefix("…") && p.tentative == "still changing")
        #expect((p.stable + " " + p.tentative).count <= PreviewRules.pillCharacters)
        #expect(p.stable.hasSuffix("word40"), "the newest words are visible")
    }

    @Test func arabicIsRightToLeft() {
        let c = pill(live("التقرير جاهز وأرسلته للفريق، ويمكنك", "مراجعته قبل الاجتماع")) { $0.language = "ar" }
        #expect(c.preview?.direction == .rtl && c.subtitle == "Dictate · Arabic")
        let mixed = pill(live("أرسل ملف SABIC إلى", "Nawaf"))
        #expect(mixed.preview?.direction == .rtl, "Arabic + English terms: the first strong character")
        let tail = pill(live(String(repeating: "كلمة ", count: 40), "أخيرة"))
        #expect(tail.preview?.direction == .rtl && tail.preview?.stable.hasPrefix("…") == true, "the ellipsis is not a strong character")
    }

    @Test func translateShowsWhatYouSayAndTheHint() {
        let c = pill(live("ذكّرني أتصل بالبنك بخصوص", "التحويل يوم")) { $0.mode = .translate; $0.target = "en" }
        #expect(c.subtitle == "Translate → English · on release" && c.translating && c.preview?.direction == .rtl)
        let before = pill(PreviewSnapshot(state: .waiting)) { $0.mode = .translate }
        #expect(before.subtitle == "Translate → English", "no hint before the words")
    }

    @Test func editShowsTheInstructionUnderTodaysLine() {
        let c = pill(live("make it more formal and", "a bit shorter")) {
            $0.mode = .edit
            $0.selectionPreview = "“hey can u send me the file…”"
        }
        #expect(c.subtitle == "Edit · “hey can u send me the file…”" && c.cleaning && c.preview?.stable == "make it more formal and")
    }

    @Test func pausedDimsTheWords() {
        let c = pill(live("the report is ready", state: .paused))
        #expect(c.preview?.dimmed == true && c.subtitle == "Dictate · preview paused" && c.glyph == .bars)
        let t = pill(live("words", state: .paused)) { $0.mode = .translate }
        #expect(t.subtitle == "Translate · preview paused")
    }

    @Test func unavailableIsTodaysPillWithANote() {
        let c = pill(PreviewSnapshot(state: .failed(reason: "cloud")))
        #expect(c.preview == nil && c.height == 56 && c.subtitle == "Dictate · English · no preview")
        let q = pill(PreviewSnapshot(state: .failed(reason: "cloud"))) { $0.quiet = 1.2 }
        #expect(q.subtitle == "Dictate · English · quiet 1.2 s", "the auto-stop countdown wins")
    }

    @Test func theMicNoticeStillWins() {
        let c = pill(live("words")) { $0.micNotice = "Using MacBook Pro Microphone"; $0.elapsed = 1; $0.micNoticeDetail = "why" }
        #expect(c.subtitle == "Using MacBook Pro Microphone" && c.tooltip == "why" && c.preview != nil)
    }

    @Test func releasedKeepsTheWordsDimmedUnderTranscribing() {
        let snap = live("the report is ready", "and shared")
        let c = at(.transcribing, snap) { $0.elapsed = 14.2 }
        #expect(c.title == "Transcribing…" && c.subtitle == "14 s of audio · large-v3-turbo")
        #expect(c.preview?.dimmed == true && c.height == 94)
        let limit = at(.limitReached, snap)
        #expect(limit.preview?.dimmed == true)
        // Then today's result pill, unchanged.
        let done = at(.pasted, snap) { $0.text = "The report is ready and shared." }
        #expect(done.preview == nil && done.height == 56 && done.title == "Done · pasted")
        let cleaning = at(.cleaningUp, snap) { $0.cleanupStyle = .light }
        #expect(cleaning.preview == nil)
        let failed = at(.transcribing, PreviewSnapshot(state: .failed(reason: "timeout")))
        #expect(failed.preview == nil)
    }

    @Test func thePanelIsResizedInPlace() {
        let m = PillModel()
        let small = pill(PreviewSnapshot(state: .waiting)), big = pill(live("hello", "there"))
        #expect(m.update(phase: .listening, previous: .idle, content: small) == .show(reposition: true))
        #expect(m.update(phase: .listening, previous: .listening, content: small) == .none)
        #expect(m.update(phase: .listening, previous: .listening, content: big) == .show(reposition: false), "grows upward, same place")
        #expect(m.update(phase: .listening, previous: .listening, content: big) == .none)
        let tr = at(.transcribing, live("hello", "there"))
        #expect(m.update(phase: .transcribing, previous: .listening, content: tr) == .none, "same height")
        let done = at(.pasted, live("hello")) { $0.text = "Hello there." }
        #expect(m.update(phase: .pasted, previous: .typing, content: done) == .show(reposition: false), "back to 56 pt")
    }
}

@MainActor @Suite("#76-2 Settings → Recording: Show words while speaking", .serialized)
struct PreviewSettingsTests {
    @Test func theRowsWords() {
        #expect(SettingsModel.previewTitle == "Show words while speaking")
        #expect(SettingsModel.previewRow(master: true) == (SettingsModel.previewHint, true))
        #expect(SettingsModel.previewRow(master: nil) == (SettingsModel.previewHint, true), "unknown: left as it is")
        #expect(SettingsModel.previewRow(master: false) == ("Turned off in the console — System → Dictation → Live preview.", false))
    }

    @Test func theSwitchWritesPreview() throws {
        let dir = NSTemporaryDirectory() + "preview-settings-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        FileManager.default.createFile(atPath: path, contents: Data("APP_URL=http://127.0.0.1:9000\nCUSTOM=keep\n".utf8),
                                       attributes: [.posixPermissions: 0o600])
        let s = SettingsModel(path: path)
        #expect(s.preview, "on by default")
        s.preview = false
        #expect(s.commit([.preview]))
        let text = try String(contentsOfFile: path, encoding: .utf8)
        #expect(text.contains("\nPREVIEW=off\n") && text.contains("CUSTOM=keep"))
        #expect(try DictateConfig.load(path: path).preview == false)
        // An edit made outside Settings (the console, the other app) reaches the switch.
        var c = try DictateConfig.load(path: path)
        c.preview = true
        try c.save(path: path)
        s.external(try DictateConfig.load(path: path))
        #expect(s.preview)
    }

    @Test func theKeyParsesLikeTheOtherSwitches() throws {
        #expect(try DictateConfig.parse(text: "APP_URL=http://127.0.0.1:9000\n").preview)
        #expect(try DictateConfig.parse(text: "PREVIEW=no\n").preview == false)
        #expect(try DictateConfig.parse(text: "PREVIEW=maybe\n").preview, "a bad value keeps the default (on)")
        #expect(DictateConfig().storedValues["PREVIEW"] == "on")
    }
}
