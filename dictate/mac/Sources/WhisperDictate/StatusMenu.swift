// Whisper Dictate (macOS) — #55a (approved 29 Oct): the status item (seven Voice-bars template icons) and its
// menu — `Whisper Dictate · <state>`, Start Dictation ⌃⌥D, Translate into <target> ⌃⌥T, Copy Last Transcript +
// Add Last Dictation to Notes (#79-13 A) + Recent Dictations › (#72-4, 9 Nov: replaces the "Last transcript" quote), Shortcut Mode ›,
// Open Console… (P12 S4), Open Whisper ASR, Open Notes (#79-14), Settings… ⌘,, Quit Whisper Dictate ⌘Q; Stop and
// Transcribe + Cancel esc while recording; Can't reach the app + Try Again while the app does not answer. The
// words come from DictateUI.MenuContent; the items are kept and updated in place, so an open menu ticks.
import AppKit
import DictateCore
import DictateUI

@MainActor final class StatusMenu: NSObject, NSMenuDelegate {
    struct Handlers {
        var dictate: () -> Void = {}
        var translate: () -> Void = {}
        /// P8.1 item 3 (#74-4): Edit Selection by Voice · Copy Last Edit Original.
        var edit: () -> Void = {}
        var copyEditOriginal: () -> Void = {}
        /// P8.1 item 4 (#75-5): Ask Assistant · Last Answer… (reopens the last answer card; memory only).
        var assistant: () -> Void = {}
        var lastAnswer: () -> Void = {}
        var cancel: () -> Void = {}
        var tryAgain: () -> Void = {}
        var copyLast: () -> Void = {}
        /// P9 (#79-13 A, #79-14): Add Last Dictation to Notes · Open Notes.
        var addToNotes: () -> Void = {}
        var openNotes: () -> Void = {}
        var retryLast: () -> Void = {}
        var pasteAsSpoken: () -> Void = {}
        var setMode: (ShortcutMode) -> Void = { _ in }
        var restart: () -> Void = {}
        var openConsole: () -> Void = {}
        /// P12 S4: the native console window (Dock icon while it is open).
        var openConsoleWindow: () -> Void = {}
        var openSettings: () -> Void = {}
        /// #77-12: the remote block's button (Pair Again… / Review Certificate… / Open Settings…).
        var alert: (MenuAlert.Action) -> Void = { _ in }
        /// #72-4: the Recent Dictations submenu (copy a row, Open Dictation History…, Turn On…, Try Again).
        var recent: (RecentDictationsAction) -> Void = { _ in }
        /// P5 S4 (#80-4): Record a Call · Ask to Record Calls · Add Mark · Stop Recording Call · a kept call's
        /// Retry Upload / Show in Finder / Delete Recording… (by PendingCall.id).
        var recordCall: () -> Void = {}
        var askToRecord: (Bool) -> Void = { _ in }
        var addMark: () -> Void = {}
        var stopCall: () -> Void = {}
        var pendingCall: (_ action: PendingAction, _ id: String) -> Void = { _, _ in }
    }

    enum PendingAction { case retry, reveal, delete }

    let menu = NSMenu()
    var handlers = Handlers()
    private(set) var content: MenuContent? = nil

    let header = NSMenuItem(title: "Whisper Dictate · Idle", action: nil, keyEquivalent: "")
    /// #77-12: `🔒 gpu-laptop.local · 42 ms` under the header while connected to another machine.
    let serverLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    let offlineTitle = NSMenuItem(title: "Can't reach the app", action: nil, keyEquivalent: "")
    let offlineDetail = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    let tryAgain = NSMenuItem(title: "Try Again", action: #selector(onTryAgain), keyEquivalent: "")
    let dictate = NSMenuItem(title: "Start Dictation", action: #selector(onDictate), keyEquivalent: "")
    /// No key equivalent on purpose (review S7): esc in an open menu only closes it. "esc" is drawn in the
    /// shortcut column by a right tab stop; the esc hot key is suspended while the menu is open.
    let cancel = NSMenuItem(title: "Cancel", action: #selector(onCancel), keyEquivalent: "")
    /// GS-5: while a take is cleaning up, paste the transcript as spoken now (the pill's "As spoken").
    let pasteAsSpoken = NSMenuItem(title: "Paste as Spoken", action: #selector(onPasteAsSpoken), keyEquivalent: "")
    let translate = NSMenuItem(title: "Translate into English", action: #selector(onTranslate), keyEquivalent: "")
    let edit = NSMenuItem(title: MenuContent.editTitle, action: #selector(onEdit), keyEquivalent: "")
    /// The edit chord (its key equivalent is cleared while the key column says `Needs Accessibility`).
    private var editChord: Chord? = nil
    let assistant = NSMenuItem(title: MenuContent.assistantTitle, action: #selector(onAssistant), keyEquivalent: "")
    private var assistantChord: Chord? = nil
    let lastAnswer = NSMenuItem(title: MenuContent.lastAnswerTitle, action: #selector(onLastAnswer), keyEquivalent: "")
    let lastSep = NSMenuItem.separator()
    let copyEditOriginal = NSMenuItem(title: "Copy Last Edit Original", action: #selector(onCopyEditOriginal), keyEquivalent: "")
    let copyLast = NSMenuItem(title: "Copy Last Transcript", action: #selector(onCopyLast), keyEquivalent: "")
    /// P9 #79-13 A: shown with Copy Last Transcript and always enabled (Q7: an older server answers with a pill).
    let addToNotes = NSMenuItem(title: "Add Last Dictation to Notes", action: #selector(onAddToNotes), keyEquivalent: "")
    /// Owner B2 (B): while a failed take can be retried.
    let retryLast = NSMenuItem(title: "Retry Last Take", action: #selector(onRetryLast), keyEquivalent: "")
    /// #72-4: `Recent Dictations ›` (last 5, click copies, never pastes).
    let recent = NSMenuItem(title: RecentDictationsMenu.title, action: nil, keyEquivalent: "")
    let recentMenu = NSMenu()
    private(set) var recentContent: RecentDictationsMenu? = nil
    let modeSep = NSMenuItem.separator()
    let mode = NSMenuItem(title: "Shortcut Mode", action: nil, keyEquivalent: "")
    let modeToggle = NSMenuItem(title: UIText.modeTitle(.toggle), action: #selector(onModeToggle), keyEquivalent: "")
    let modeHold = NSMenuItem(title: UIText.modeTitle(.hold), action: #selector(onModeHold), keyEquivalent: "")
    /// #59f: the submenu's disabled `Dictation key: Right ⌘` (single key only).
    let modeKeySep = NSMenuItem.separator()
    let modeKey = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    let restartSep = NSMenuItem.separator()
    let restart = NSMenuItem(title: MenuContent.restartTitle, action: #selector(onRestart), keyEquivalent: "")
    let consoleWindow = NSMenuItem(title: "Open Console…", action: #selector(onConsoleWindow), keyEquivalent: "")
    let console = NSMenuItem(title: "Open Whisper ASR", action: #selector(onConsole), keyEquivalent: "")
    let openNotes = NSMenuItem(title: "Open Notes", action: #selector(onOpenNotes), keyEquivalent: "")
    let settings = NSMenuItem(title: "Settings…", action: #selector(onSettings), keyEquivalent: ",")
    let quit = NSMenuItem(title: "Quit Whisper Dictate", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    // P5 S4 (#80-4)
    let addMark = NSMenuItem(title: MenuContent.addMarkTitle, action: #selector(onAddMark), keyEquivalent: "")
    let stopCall = NSMenuItem(title: MenuContent.stopCallTitle, action: #selector(onStopCall), keyEquivalent: "")
    let callSep = NSMenuItem.separator()
    let recordCall = NSMenuItem(title: MenuContent.recordCallTitle, action: #selector(onRecordCall), keyEquivalent: "")
    let askToRecord = NSMenuItem(title: MenuContent.askToRecordTitle, action: #selector(onAskToRecord), keyEquivalent: "")
    let pending = NSMenuItem(title: MenuContent.pendingTitle(0), action: nil, keyEquivalent: "")
    let pendingMenu = NSMenu()

    override init() {
        super.init()
        menu.autoenablesItems = false
        menu.delegate = self
        let tab = NSMutableParagraphStyle()
        tab.tabStops = [NSTextTab(textAlignment: .right, location: 230)]
        let title = NSMutableAttributedString(string: "Cancel", attributes: [.font: NSFont.menuFont(ofSize: 0), .paragraphStyle: tab])
        title.append(NSAttributedString(string: "\tesc", attributes: [.font: NSFont.menuFont(ofSize: 0), .paragraphStyle: tab,
                                                                       .foregroundColor: NSColor.secondaryLabelColor]))
        cancel.attributedTitle = title
        cancel.setAccessibilityLabel("Cancel, esc")
        for i in [tryAgain, dictate, cancel, pasteAsSpoken, translate, edit, assistant, copyEditOriginal, copyLast, addToNotes, lastAnswer, retryLast,
                  modeToggle, modeHold, restart, consoleWindow, console, openNotes, settings, addMark, stopCall, recordCall, askToRecord] { i.target = self }
        pendingMenu.autoenablesItems = false
        pending.submenu = pendingMenu
        for i in [header, serverLine, offlineTitle, offlineDetail] { i.isEnabled = false }
        serverLine.isHidden = true
        recentMenu.autoenablesItems = false
        recent.submenu = recentMenu
        updateRecent(RecentDictationsMenu.make(.loading))
        let sub = NSMenu()
        sub.autoenablesItems = false
        sub.addItem(modeToggle)
        sub.addItem(modeHold)
        sub.addItem(modeKeySep)
        sub.addItem(modeKey)
        modeKey.isEnabled = false
        modeKey.isHidden = true
        modeKeySep.isHidden = true
        mode.submenu = sub
        for i in [header, serverLine, offlineTitle, offlineDetail, tryAgain, addMark, stopCall, NSMenuItem.separator(), dictate, cancel, pasteAsSpoken,
                  translate, edit, assistant, callSep, recordCall, askToRecord, pending, lastSep, retryLast, copyLast, addToNotes, lastAnswer, copyEditOriginal, recent, modeSep, mode, restartSep, restart, NSMenuItem.separator(),
                  consoleWindow, console, openNotes, settings, NSMenuItem.separator(), quit] {
            menu.addItem(i)
        }
    }

    /// The chords shown next to the two actions (display only: the hot keys themselves are Carbon's). A #59 single
    /// key has no key equivalent (NSMenu can't bind a lone modifier): `update` draws it as text in the key column.
    func setChords(dictate d: Chord?, translate t: Chord?, edit e: Chord? = nil, assistant a: Chord? = nil) {
        Self.setKey(dictate, d)
        Self.setKey(translate, t)
        editChord = e
        Self.setKey(edit, content?.editKeyText == nil ? e : nil)
        assistantChord = a
        Self.setKey(assistant, content?.assistantKeyText == nil ? a : nil)
    }

    static func setKey(_ item: NSMenuItem, _ chord: Chord?) {
        guard let chord, let key = keyEquivalent(chord.key) else {
            item.keyEquivalent = ""
            item.keyEquivalentModifierMask = []
            return
        }
        var mask: NSEvent.ModifierFlags = []
        for m in chord.mods {
            switch m {
            case .ctrl: mask.insert(.control)
            case .alt: mask.insert(.option)
            case .shift: mask.insert(.shift)
            case .meta: mask.insert(.command)
            }
        }
        item.keyEquivalent = key
        item.keyEquivalentModifierMask = mask
    }

    /// The NSMenuItem key equivalent for a chord key ("D" → "d", F13 → NSF13FunctionKey, Space → " ").
    static func keyEquivalent(_ key: String) -> String? {
        if key.count == 1 { return key.lowercased() }
        if key.hasPrefix("F"), let n = Int(key.dropFirst()), (1...35).contains(n), let u = UnicodeScalar(0xF704 + n - 1) {
            return String(Character(u))
        }
        let named: [String: Int] = ["Space": 0x20, "Enter": 0x0D, "Tab": 0x09, "Escape": 0x1B, "Backspace": 0x08,
                                    "Delete": 0xF728, "Home": 0xF729, "End": 0xF72B, "PageUp": 0xF72C, "PageDown": 0xF72D,
                                    "Left": 0xF702, "Right": 0xF703, "Up": 0xF700, "Down": 0xF701, "Insert": 0xF727]
        return named[key].flatMap(UnicodeScalar.init).map { String(Character($0)) }
    }

    func update(_ c: MenuContent) {
        content = c
        // #77-12: the remote block (offline, sign-in refused, certificate changed / to approve) replaces the header.
        let block = Self.block(c)
        header.isHidden = c.header == nil || block != nil
        header.title = c.header ?? ""
        if c.callRecording {
            // #80-4: `● Recording call · 12:04` — the red dot never alone (the words say it).
            let t = NSMutableAttributedString(string: "● ", attributes: [.font: NSFont.menuFont(ofSize: 0), .foregroundColor: NSColor.systemRed])
            t.append(NSAttributedString(string: c.header ?? "", attributes: [.font: NSFont.menuFont(ofSize: 0),
                                                                             .foregroundColor: NSColor.secondaryLabelColor]))
            header.attributedTitle = t
        } else if header.attributedTitle != nil {
            header.attributedTitle = nil
            header.title = c.header ?? ""
        }
        addMark.isHidden = !c.callRecording
        stopCall.isHidden = !c.callRecording
        recordCall.isHidden = c.recordCall == nil
        recordCall.isEnabled = c.recordCall?.enabled ?? false
        askToRecord.isHidden = c.askToRecord == nil
        askToRecord.state = c.askToRecord == true ? .on : .off
        callSep.isHidden = c.recordCall == nil && c.pendingCalls.isEmpty
        pending.isHidden = c.pendingCalls.isEmpty
        pending.title = MenuContent.pendingTitle(c.pendingCalls.count)
        updatePending(c.pendingCalls)
        serverLine.isHidden = c.serverLine == nil || block != nil
        if let line = c.serverLine {
            serverLine.attributedTitle = NSAttributedString(string: line, attributes: [
                .font: NSFont.menuFont(ofSize: NSFont.smallSystemFontSize), .foregroundColor: NSColor.secondaryLabelColor])
            serverLine.setAccessibilityLabel(line.replacingOccurrences(of: "🔒 ", with: "Encrypted, "))
        }
        let off = block != nil
        offlineTitle.isHidden = !off
        offlineDetail.isHidden = !off
        tryAgain.isHidden = !off
        if let b = block {
            let t = NSMutableAttributedString(string: b.glyph + " ", attributes: [
                .foregroundColor: b.red ? NSColor.systemRed : NSColor.systemOrange, .font: NSFont.menuFont(ofSize: 0)])
            t.append(NSAttributedString(string: b.title, attributes: [.font: NSFont.menuFont(ofSize: 0),
                                                                      .foregroundColor: NSColor.labelColor]))
            offlineTitle.attributedTitle = t
            offlineTitle.setAccessibilityLabel(b.title)
            offlineDetail.attributedTitle = NSAttributedString(string: b.detail, attributes: [
                .font: NSFont.menuFont(ofSize: NSFont.smallSystemFontSize), .foregroundColor: NSColor.secondaryLabelColor])
            tryAgain.title = b.action
        }
        console.title = c.consoleTitle
        Self.setTitle(dictate, c.dictate, key: c.dictateKeyText)
        Self.setTitle(translate, c.translate, key: c.translateKeyText)
        // #74-4: `Needs Accessibility` (or a single key) in the key column replaces the chord's key equivalent.
        Self.setKey(edit, c.editKeyText == nil ? editChord : nil)
        Self.setTitle(edit, c.edit, key: c.editKeyText)
        copyEditOriginal.isHidden = !c.showCopyEditOriginal
        // #75-5: `Ask Assistant ⌃⌥A` after Edit Selection by Voice; `Last Answer…` after Copy Last Transcript.
        assistant.isHidden = !c.showAssistant
        Self.setKey(assistant, c.assistantKeyText == nil ? assistantChord : nil)
        Self.setTitle(assistant, c.assistant, key: c.assistantKeyText)
        lastAnswer.isHidden = !c.showLastAnswer
        cancel.isHidden = !c.showCancel
        pasteAsSpoken.isHidden = !c.showPasteAsSpoken
        // #72-4: the quote is gone; Copy Last Transcript stays (the fast path) and Recent Dictations › is always there.
        copyLast.isHidden = c.lastQuote == nil
        addToNotes.isHidden = c.lastQuote == nil
        retryLast.isHidden = !c.showRetry
        lastSep.isHidden = false
        modeSep.isHidden = !c.showShortcutMode
        mode.isHidden = !c.showShortcutMode
        modeToggle.state = c.mode == .toggle ? .on : .off
        modeHold.state = c.mode == .hold ? .on : .off
        // 59f: `Shortcut Mode   Hold to Talk ›` (the system draws the ›), the submenu names the single key.
        mode.attributedTitle = MenuKeyColumn.title("Shortcut Mode", key: c.modeValue)
        mode.setAccessibilityLabel("Shortcut Mode, \(c.modeValue)")
        modeKey.title = c.dictationKeyFooter ?? ""
        modeKey.isHidden = c.dictationKeyFooter == nil
        modeKeySep.isHidden = c.dictationKeyFooter == nil
        restart.isHidden = c.restart == nil
        restartSep.isHidden = c.restart == nil
        restart.isEnabled = c.restart?.enabled ?? false
    }

    /// The block drawn at the top: today's offline block, else a #77-12 remote alert. `glyph` is ● or ⊘ (never colour alone:
    /// the title says the state).
    struct Block: Equatable {
        var glyph: String
        var red: Bool
        var title: String
        var detail: String
        var action: String
        var alert: MenuAlert.Action?
    }

    static func block(_ c: MenuContent) -> Block? {
        if let o = c.offline { return Block(glyph: "●", red: true, title: o.title, detail: o.detail, action: "Try Again", alert: nil) }
        guard let a = c.alert else { return nil }
        return Block(glyph: a.kind == .certificateChanged ? "⊘" : "●", red: a.tone == .error, title: a.title, detail: a.detail,
                     action: a.actionTitle, alert: a.action)
    }

    /// The item's words; a single key as text in the key column (59f), else the plain title (+ its key equivalent).
    static func setTitle(_ item: NSMenuItem, _ s: MenuItemState, key: String?) {
        item.isEnabled = s.enabled
        if let key {
            item.title = s.title
            item.attributedTitle = MenuKeyColumn.title(s.title, key: key, enabled: s.enabled)
            item.setAccessibilityLabel("\(s.title), \(key)")
        } else {
            if item.attributedTitle != nil { item.attributedTitle = nil }
            item.title = s.title
            item.setAccessibilityLabel(nil)
        }
    }

    // MARK: #80-4 Calls Not Uploaded ›

    private var pendingRows: [PendingCallRow] = []

    /// Per kept call: its line, Retry Upload, Show in Finder, Delete Recording… (red; AppDelegate confirms first).
    func updatePending(_ rows: [PendingCallRow]) {
        guard rows != pendingRows else { return }
        pendingRows = rows
        pendingMenu.removeAllItems()
        for (n, r) in rows.enumerated() {
            if n > 0 { pendingMenu.addItem(.separator()) }
            let line = NSMenuItem(title: r.line, action: nil, keyEquivalent: "")
            line.isEnabled = false
            pendingMenu.addItem(line)
            for (title, a) in [("Retry Upload", PendingAction.retry), ("Show in Finder", .reveal)] {
                pendingMenu.addItem(CallItem(title, a, r.id, target: self))
            }
            pendingMenu.addItem(.separator())
            let del = CallItem("Delete Recording…", .delete, r.id, target: self)
            del.attributedTitle = NSAttributedString(string: del.title, attributes: [.font: NSFont.menuFont(ofSize: 0),
                                                                                     .foregroundColor: NSColor.systemRed])
            pendingMenu.addItem(del)
        }
    }

    @objc fileprivate func onPending(_ sender: NSMenuItem) {
        guard let i = sender as? CallItem else { return }
        handlers.pendingCall(i.pendingAction, i.callID)
    }
    @objc private func onAddMark() { handlers.addMark() }
    @objc private func onStopCall() { handlers.stopCall() }
    @objc private func onRecordCall() { handlers.recordCall() }
    @objc private func onAskToRecord() { handlers.askToRecord(askToRecord.state != .on) }

    // MARK: #72-4 Recent Dictations ›

    /// Rebuild the submenu (also while it is open: Loading… turns into the rows in place).
    func updateRecent(_ m: RecentDictationsMenu) {
        guard m != recentContent else { return }
        recentContent = m
        recentMenu.removeAllItems()
        for e in m.entries { recentMenu.addItem(Self.item(e, target: self)) }
    }

    static let rowWidth: CGFloat = 400

    static func item(_ e: RecentDictationsMenu.Entry, target: StatusMenu) -> NSMenuItem {
        let font = NSFont.menuFont(ofSize: 0)
        switch e {
        case .separator:
            return .separator()
        case let .header(t):
            let i = NSMenuItem(title: t, action: nil, keyEquivalent: "")
            i.isEnabled = false
            i.attributedTitle = NSAttributedString(string: t, attributes: [
                .font: NSFont.systemFont(ofSize: NSFont.smallSystemFontSize, weight: .semibold),
                .foregroundColor: NSColor.secondaryLabelColor])
            return i
        case let .note(t, error):
            let i = NSMenuItem(title: t, action: nil, keyEquivalent: "")
            i.isEnabled = false
            let s = NSMutableAttributedString()
            if error { s.append(NSAttributedString(string: "● ", attributes: [.font: font, .foregroundColor: NSColor.systemRed])) }
            s.append(NSAttributedString(string: t, attributes: [.font: font, .foregroundColor: NSColor.secondaryLabelColor]))
            i.attributedTitle = s
            i.setAccessibilityLabel(t)
            return i
        case let .action(a, t):
            let i = RecentItem(title: t, action: #selector(onRecent(_:)), keyEquivalent: "")
            i.target = target
            i.recentAction = a
            return i
        case let .row(r):
            let i = RecentItem(title: r.line, action: r.enabled ? #selector(onRecent(_:)) : nil, keyEquivalent: "")
            i.target = target
            i.recentAction = .copy(id: r.id)
            i.isEnabled = r.enabled
            i.attributedTitle = rowTitle(r)
            i.setAccessibilityLabel(r.accessibilityLabel)
            return i
        }
    }

    /// `13:21  Hi Sara, thanks for the notes…        Mail` — the time in tabular digits, the line inside a bidi
    /// isolate (an Arabic line reads right to left without moving the time or the app), the app (or a red `Failed`)
    /// at a right tab stop.
    static func rowTitle(_ r: RecentDictationRow) -> NSAttributedString {
        let font = NSFont.menuFont(ofSize: 0)
        let style = NSMutableParagraphStyle()
        style.tabStops = [NSTextTab(textAlignment: .left, location: 46), NSTextTab(textAlignment: .right, location: rowWidth)]
        style.lineBreakMode = .byClipping
        let muted = NSColor.secondaryLabelColor
        let text: NSColor = r.enabled ? .labelColor : .disabledControlTextColor
        let t = NSMutableAttributedString(string: r.time, attributes: [
            .font: NSFont.monospacedDigitSystemFont(ofSize: font.pointSize, weight: .regular), .foregroundColor: muted,
            .paragraphStyle: style])
        let isolate = r.rtl ? "\u{2067}" : "\u{2068}"          // RLI / FSI … PDI
        t.append(NSAttributedString(string: "\t" + isolate + r.line + "\u{2069}", attributes: [
            .font: font, .foregroundColor: text, .paragraphStyle: style]))
        if r.failed {
            t.append(NSAttributedString(string: "\tFailed", attributes: [
                .font: NSFont.systemFont(ofSize: NSFont.smallSystemFontSize, weight: .semibold),
                .foregroundColor: NSColor.systemRed, .paragraphStyle: style]))
        } else if let app = r.app {
            t.append(NSAttributedString(string: "\t" + app, attributes: [
                .font: NSFont.menuFont(ofSize: NSFont.smallSystemFontSize), .foregroundColor: muted, .paragraphStyle: style]))
        }
        return t
    }

    @objc private func onRecent(_ sender: NSMenuItem) {
        guard let a = (sender as? RecentItem)?.recentAction else { return }
        handlers.recent(a)
    }

    @objc private func onDictate() { handlers.dictate() }
    @objc private func onTranslate() { handlers.translate() }
    @objc private func onEdit() { handlers.edit() }
    @objc private func onCopyEditOriginal() { handlers.copyEditOriginal() }
    @objc private func onAssistant() { handlers.assistant() }
    @objc private func onLastAnswer() { handlers.lastAnswer() }
    @objc private func onCancel() { handlers.cancel() }
    @objc private func onTryAgain() {
        if let c = content, let b = Self.block(c), let a = b.alert, a != .tryAgain { handlers.alert(a) } else { handlers.tryAgain() }
    }
    @objc private func onCopyLast() { handlers.copyLast() }
    @objc private func onAddToNotes() { handlers.addToNotes() }
    @objc private func onOpenNotes() { handlers.openNotes() }
    @objc private func onRetryLast() { handlers.retryLast() }
    @objc private func onPasteAsSpoken() { handlers.pasteAsSpoken() }
    @objc private func onModeToggle() { handlers.setMode(.toggle) }
    @objc private func onModeHold() { handlers.setMode(.hold) }
    @objc private func onRestart() { handlers.restart() }
    @objc private func onConsole() { handlers.openConsole() }
    @objc private func onConsoleWindow() { handlers.openConsoleWindow() }
    @objc private func onSettings() { handlers.openSettings() }

    var onOpen: () -> Void = {}
    var onWillOpen: () -> Void = {}
    var onDidClose: () -> Void = {}
    func menuNeedsUpdate(_ menu: NSMenu) { onOpen() }
    func menuWillOpen(_ menu: NSMenu) { onWillOpen() }
    func menuDidClose(_ menu: NSMenu) { onDidClose() }
}

/// A `Calls Not Uploaded ›` item: which call, which action.
final class CallItem: NSMenuItem {
    var pendingAction = StatusMenu.PendingAction.retry
    var callID = ""
    @MainActor convenience init(_ title: String, _ a: StatusMenu.PendingAction, _ id: String, target: StatusMenu) {
        self.init(title: title, action: #selector(StatusMenu.onPending(_:)), keyEquivalent: "")
        self.target = target
        pendingAction = a
        callID = id
    }
}

/// A submenu item that knows what it does.
final class RecentItem: NSMenuItem {
    var recentAction: RecentDictationsAction? = nil
}
