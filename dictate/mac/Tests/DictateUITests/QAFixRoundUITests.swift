// QA (G1-S3 fix round): owner B2 offer/menu conditions, the pill model with the offer (C1: hover never sticks),
// W5/B3 shortcut refusals as a matrix, B6 App URL validation and per-field commit, W2 merge.
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite struct QAFixRoundOfferTests {
    let failed = PillContent.make(PillInput(phase: .failed(.wrongPassword(configPath: ""))))
    let listening = PillContent.make({ var i = PillInput(phase: .listening); i.elapsed = 1; return i }())

    @Test func theOfferIsReplacedByANewTakeAndItsDwellStops() {
        let m = PillModel()
        _ = m.update(phase: .failed(.wrongPassword(configPath: "")), previous: .transcribing, content: failed)
        _ = m.offer(.retryOffer)
        #expect(m.content == .retryOffer && m.dwellLeft == 8)
        _ = m.update(phase: .listening, previous: .failed(.wrongPassword(configPath: "")), content: listening)
        #expect(m.content != .retryOffer && m.dwellLeft == nil && m.shape == .pill && !m.tick(100))
    }

    @Test func theOfferIsReplacedWhenRetryStartsSending() {
        let m = PillModel()
        _ = m.offer(.retryOffer)
        m.hover(true)
        let sending = PillContent.make(PillInput(phase: .transcribing))
        _ = m.update(phase: .transcribing, previous: .failed(.wrongPassword(configPath: "")), content: sending)
        #expect(m.content == sending && m.dwellLeft == nil && m.shape == .pill)
    }

    @Test func theOfferFromRestRepositionsAndHoverPinsItsDwell() {
        let m = PillModel()
        m.bubbleEnabled = false
        _ = m.rest()
        #expect(m.shape == .hidden)
        #expect(m.offer(.retryOffer) == .show(reposition: true) && m.shape == .pill && !m.hovering)
        m.hover(true)
        #expect(!m.tick(20) && m.dwellLeft == 8, "hover pins the offer")
        m.hover(false)
        #expect(m.tick(8.01) && m.shape == .hidden && !m.hovering && m.dwellLeft == nil)
    }

    @Test func theOfferOverAResultDoesNotJump() {
        let m = PillModel()
        _ = m.update(phase: .failed(.wrongPassword(configPath: "")), previous: .transcribing, content: failed)
        #expect(m.shape == .pill)
        #expect(m.offer(.retryOffer) == .show(reposition: false))
    }

    @Test func offersRetryIsBothConditions() {
        for cc in [false, true] { for cr in [false, true] {
            #expect(PillContent.offersRetry(connectionChanged: cc, canRetry: cr) == (cc && cr))
        } }
    }

    /// Never during a live take, whatever canRetry says.
    @Test func theMenuItemIsHiddenInEveryLivePhase() {
        for phase: TakePhase in [.listening, .limitReached, .transcribing, .translating, .typing] {
            var i = MenuContent.Input()
            i.connection = .connected(model: "m", milliseconds: 1)
            i.phase = phase
            i.canRetry = true
            #expect(!MenuContent.make(i).showRetry, "\(phase.name)")
            i.connection = .unreachable
            #expect(!MenuContent.make(i).showRetry, "\(phase.name) while the app is unreachable")
        }
        for phase: TakePhase in [.idle, .pasted, .copied] {
            var i = MenuContent.Input()
            i.connection = .connected(model: "m", milliseconds: 1)
            i.phase = phase
            #expect(!MenuContent.make(i).showRetry, "\(phase.name) with canRetry false")
        }
    }

    // Settings → onSaved(connectionChanged): only APP_URL / PASSWORD count, and only a real change.

    func file(_ text: String) -> String {
        let d = NSTemporaryDirectory() + "dictate-qa-ui-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        let p = d + "/dictate.conf"
        FileManager.default.createFile(atPath: p, contents: Data(text.utf8), attributes: [.posixPermissions: 0o600])
        return p
    }

    @Test func connectionChangedOnlyForAddressOrPassword() {
        let s = SettingsModel(path: file("APP_URL=http://127.0.0.1:9000\nPASSWORD=a\n"))
        var seen: [Bool] = []
        s.onSaved = { _, changed in seen.append(changed) }
        s.language = "ar"
        #expect(s.commit([.language]))
        s.password = "b"
        #expect(s.commit([.password]))
        s.appURL = "http://127.0.0.1:9000"            // unchanged: no save, no callback
        #expect(s.commit([.appURL]))
        s.appURL = " http://127.0.0.1:9000 "          // trims to the same value: no save
        #expect(s.commit([.appURL]))
        s.appURL = "http://192.168.1.50:9000"
        #expect(s.commit([.appURL]))
        #expect(seen == [false, true, true], "\(seen)")
    }

    @Test func aRefusedAddressIsNotAConnectionChange() {
        let s = SettingsModel(path: file("APP_URL=http://127.0.0.1:9000\n"))
        var seen: [Bool] = []
        s.onSaved = { _, changed in seen.append(changed) }
        s.appURL = "127.0.0.1:9000"
        #expect(!s.commit([.appURL]) && s.errors[.appURL] != nil)
        #expect(seen.isEmpty && s.saved.appURL == "http://127.0.0.1:9000")
    }

    /// QA B6 per-field commit: a half-typed address is not written by a switch elsewhere.
    @Test func aSwitchDoesNotWriteAHalfTypedAddress() throws {
        let path = file("APP_URL=http://127.0.0.1:9000\n")
        let s = SettingsModel(path: path)
        s.appURL = "http://192.168."
        s.restoreClipboard = false
        #expect(s.commit([.restoreClipboard]))
        let c = try DictateConfig.load(path: path)
        #expect(c.appURL == "http://127.0.0.1:9000" && !c.restoreClipboard && s.appURL == "http://192.168.")
    }

    /// W2: an outside edit of the password while the address is being typed: the password follows the file, the
    /// typed address is kept, and committing the address does not write the old password back.
    @Test func anOutsidePasswordChangeSurvivesCommittingTheAddress() throws {
        let path = file("APP_URL=http://127.0.0.1:9000\nPASSWORD=old\n")
        let s = SettingsModel(path: path)
        s.appURL = "http://192.168.1.50:9000"
        var c = try DictateConfig.load(path: path)
        c.password = "new"
        try c.save(path: path)
        s.external(try DictateConfig.load(path: path))
        #expect(s.password == "new" && s.appURL == "http://192.168.1.50:9000")
        #expect(s.commit([.appURL]))
        let after = try DictateConfig.load(path: path)
        #expect(after.password == "new" && after.appURL == "http://192.168.1.50:9000")
    }
}

@MainActor @Suite struct QAFixRoundValidationTests {
    @Test(arguments: ["http://127.0.0.1:9000", "https://app.local", "http://gpu-laptop:8010/", "HTTP://127.0.0.1:9000",
                      "http://192.168.1.50:65535", "http://[::1]:9000", "  http://127.0.0.1:9000  "])
    func goodAddresses(_ url: String) {
        #expect(SettingsModel.checkAppURL(url) == nil, "\(url)")
    }

    @Test(arguments: ["", "127.0.0.1:9000", "localhost", "ftp://127.0.0.1", "http://", "http://:9000",
                      "http://127.0.0.1:0", "http://127.0.0.1:65536", "http://127.0.0.1:99999",
                      "http://127.0.0.1:9000?x=1", "http://127.0.0.1:9000#f", "http://u:p@127.0.0.1:9000",
                      "http://127.0.0.1:9000\nAPP_URL=x", "http://exa mple.com", "file:///etc/passwd", "javascript:alert(1)"])
    func badAddresses(_ url: String) {
        #expect(SettingsModel.checkAppURL(url) != nil, "\(url.debugDescription) was accepted")
    }

    /// W5 / B3: every ⌘+letter and ⌘⇧+letter is refused, every ⇧+letter/digit too; ⌘V has its own words.
    @Test func commandAndShiftRefusalMatrix() throws {
        let t = try Chord.parse(Chord.defaultTranslate)
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" {
            let k = String(letter)
            guard case .refused = ShortcutCapture.check("Meta+" + k, for: .dictate, other: t) else {
                Issue.record("Meta+\(k) accepted"); continue
            }
            guard case .refused = ShortcutCapture.check("Shift+Meta+" + k, for: .dictate, other: t) else {
                Issue.record("Shift+Meta+\(k) accepted"); continue
            }
            guard case let .refused(why) = ShortcutCapture.check("Shift+" + k, for: .dictate, other: t) else {
                Issue.record("Shift+\(k) accepted"); continue
            }
            #expect(why.contains("how you type"), "\(why)")
        }
        for k in ["1", "0", "Space", "Tab", "Return"] {
            if case .accepted = ShortcutCapture.check("Shift+" + k, for: .dictate, other: t) { Issue.record("Shift+\(k) accepted") }
            if case .accepted = ShortcutCapture.check("Meta+" + k, for: .dictate, other: t) { Issue.record("Meta+\(k) accepted") }
        }
        #expect(ShortcutCapture.check("Meta+V", for: .translate, other: try Chord.parse(Chord.defaultDictate))
                == .refused("⌘V is how Whisper Dictate pastes — pick another."))
        if case let .refused(why) = ShortcutCapture.check("Shift+Meta+V", for: .dictate, other: t) {
            #expect(why.contains("standard Mac shortcut"))
        } else { Issue.record("⇧⌘V accepted") }
    }

    @Test func modifierCombinationsThatStayAllowed() throws {
        let t = try Chord.parse(Chord.defaultTranslate)
        for ok in ["Shift+F5", "Meta+F13", "Shift+Meta+F6", "Ctrl+Shift+D", "Ctrl+Meta+V", "Alt+Meta+V", "Ctrl+Alt+Shift+Meta+V", "F19"] {
            guard case .accepted = ShortcutCapture.check(ok, for: .dictate, other: t) else {
                Issue.record("\(ok) refused: \(ShortcutCapture.check(ok, for: .dictate, other: t))"); continue
            }
        }
    }

    /// The recorder → storage → check round trip for ⌘V from a real key press (keyCode 9 = V).
    @Test func aCapturedCommandVIsRefused() throws {
        let s = try #require(ShortcutCapture.storage(keyCode: 0x09, control: false, option: false, shift: false, command: true))
        #expect(s == "Meta+V")
        #expect(ShortcutCapture.check(s, for: .dictate, other: nil) == .refused("⌘V is how Whisper Dictate pastes — pick another."))
        let sh = try #require(ShortcutCapture.storage(keyCode: 0x02, control: false, option: false, shift: true, command: false))
        if case .accepted = ShortcutCapture.check(sh, for: .dictate, other: nil) { Issue.record("\(sh) accepted") }
    }
}
