// Whisper Dictate (macOS) — Settings' editable fields (55c D1, approved 29 Oct): every field writes the shared
// ~/.config/whisper-asr/dictate.conf through DictateCore (0600, atomic, other lines kept — the Linux format), and
// changes apply at once (no Save): switches and pickers on change, text fields when you press Return, switch
// page, change another setting or leave the window — never on a typing pause (a half-typed APP_URL would be used). The password stays in that 0600 file, not the Keychain (owner, 29 Oct).
import DictateCore
import DictateDevices
import Foundation
import Observation

public struct MicOption: Equatable, Sendable, Identifiable {
    /// The MIC_DEVICE value ("" = system default).
    public var id: String
    public var label: String
}

public enum SettingsField: String, CaseIterable, Sendable {
    case appURL, password, model, language, target, autoStop, silenceSec, maxSeconds, showBubble, micDevice
    case restoreClipboard, launchAtLogin, file
    /// GS-5 Settings → Clean up (CLEANUP, CLEANUP_STYLE, CLEANUP_TIMEOUT_SEC).
    case cleanup, cleanupStyle, cleanupTimeout
    /// P8.1 item 5 (#76-2) Settings → Recording → Show words while speaking (PREVIEW).
    case preview
}

@MainActor @Observable public final class SettingsModel {
    nonisolated public static let modelPresets = ["large-v3-turbo", "large-v3"]
    nonisolated public static let otherModel = "__other__"
    nonisolated public static let languages: [(code: String, name: String)] = [("auto", "Auto"), ("ar", "Arabic"), ("en", "English")]

    // The fields (strings while edited; numbers checked on commit).
    public var appURL = ""
    public var password = ""
    /// A preset, or `otherModel` with `customModel`.
    public var modelChoice = "large-v3-turbo"
    public var customModel = ""
    public var language = "auto"
    public var target = TranslateTargets.defaultCode
    public var autoStop = true
    public var silenceSec = "2.5"
    public var maxSeconds = "300"
    public var showBubble = true
    public var micDevice = ""
    public var restoreClipboard = true
    public var launchAtLogin = true
    public var cleanup = CleanupMode.off
    public var cleanupStyle = CleanupStyle.light
    public var cleanupTimeout = String(CleanupTimeout.defaultSeconds)
    public var preview = true

    /// Field → why it was not saved (shown under the field; the file keeps the last good value).
    public private(set) var errors: [SettingsField: String] = [:]
    /// The file could not be read (mode, syntax) or written.
    public private(set) var fileError: String? = nil
    /// dictate.conf could not be READ (a group/world-readable mode, a bad value such as MAX_SECONDS=abc). The fields
    /// then show the defaults, so nothing may be written until the file is fixed and reloaded (round 4, W-A): a save
    /// would replace the owner's APP_URL and PASSWORD with the defaults. Separate from a failed write.
    public private(set) var loadFailed = false
    public static let fixFileFirst = "Fix dictate.conf first (see above)"
    public private(set) var saves = 0
    /// The config the fields were loaded from (and last saved).
    public private(set) var saved = DictateConfig()

    @ObservationIgnored public let path: String
    /// After every successful save (the app applies it to the next take and re-checks the connection).
    @ObservationIgnored public var onSaved: (@MainActor (DictateConfig, _ connectionChanged: Bool) -> Void)? = nil

    public init(path: String = DictatePaths.config) {
        self.path = path
        reload()
    }

    /// Re-read the file into every field (Settings opens while it was closed). Field messages are kept (S3).
    public func reload() {
        do {
            load(try DictateConfig.load(path: path))
            fileError = nil
            loadFailed = false
        } catch {
            load(DictateConfig.unreadableDefaults)
            fileError = error.description
            loadFailed = true
        }
    }

    public func load(_ c: DictateConfig) {
        saved = c
        apply(Fields(c))
    }

    /// The file changed on disk (the watcher: the console, an editor, the other app) while Settings may be open
    /// (review W2): `saved` always follows the file, and every field you are not editing takes the new value, so
    /// the next commit never writes an old value back. A field you changed and have not committed keeps your edit.
    public func external(_ c: DictateConfig) {
        let old = Fields(saved), new = Fields(c), now = Fields(self)
        saved = c
        apply(now.merging(old: old, new: new))
        fileError = nil
        // GS-5 (G1-S3 review open item): the file is readable again — writes are allowed, and the "Fix dictate.conf
        // first" hints it left under the fields are gone (other field messages, e.g. a bad App URL, stay).
        if loadFailed {
            loadFailed = false
            errors = errors.filter { $0.value != Self.fixFileFirst }
        }
    }

    /// The fields as plain values (what is compared to find the ones being edited).
    struct Fields: Equatable {
        var appURL, password, modelChoice, customModel, language, target, silenceSec, maxSeconds, micDevice: String
        var autoStop, showBubble, restoreClipboard, launchAtLogin, preview: Bool
        var cleanup: CleanupMode
        var cleanupStyle: CleanupStyle
        var cleanupTimeout: String

        init(_ c: DictateConfig) {
            appURL = c.appURL
            password = c.password
            if SettingsModel.modelPresets.contains(c.model) { modelChoice = c.model; customModel = "" }
            else { modelChoice = SettingsModel.otherModel; customModel = c.model }
            language = c.language
            target = TranslateTargets.normalise(c.translateTarget)
            silenceSec = ShellConf.formatG(c.silenceSec)
            maxSeconds = String(c.maxSeconds)
            micDevice = c.micDevice
            autoStop = c.autoStopSilence
            showBubble = c.showMicBubble
            restoreClipboard = c.restoreClipboard
            launchAtLogin = c.launchAtLogin
            cleanup = c.cleanup
            cleanupStyle = c.cleanupStyle
            cleanupTimeout = String(c.cleanupTimeoutSec)
            preview = c.preview
        }

        @MainActor init(_ m: SettingsModel) {
            appURL = m.appURL; password = m.password; modelChoice = m.modelChoice; customModel = m.customModel
            language = m.language; target = m.target; silenceSec = m.silenceSec; maxSeconds = m.maxSeconds
            micDevice = m.micDevice; autoStop = m.autoStop; showBubble = m.showBubble
            restoreClipboard = m.restoreClipboard; launchAtLogin = m.launchAtLogin
            cleanup = m.cleanup; cleanupStyle = m.cleanupStyle; cleanupTimeout = m.cleanupTimeout
            preview = m.preview
        }

        /// Per field: still equal to the old file value (not edited) → the new file value; edited → kept.
        func merging(old: Fields, new: Fields) -> Fields {
            func pick<T: Equatable>(_ k: KeyPath<Fields, T>) -> T { self[keyPath: k] == old[keyPath: k] ? new[keyPath: k] : self[keyPath: k] }
            var out = self
            out.appURL = pick(\.appURL); out.password = pick(\.password)
            // The model is one value spread over two fields: take both from the same side.
            if modelChoice == old.modelChoice && customModel == old.customModel {
                out.modelChoice = new.modelChoice; out.customModel = new.customModel
            }
            out.language = pick(\.language); out.target = pick(\.target); out.silenceSec = pick(\.silenceSec)
            out.maxSeconds = pick(\.maxSeconds); out.micDevice = pick(\.micDevice); out.autoStop = pick(\.autoStop)
            out.showBubble = pick(\.showBubble); out.restoreClipboard = pick(\.restoreClipboard)
            out.launchAtLogin = pick(\.launchAtLogin)
            out.cleanup = pick(\.cleanup); out.cleanupStyle = pick(\.cleanupStyle); out.cleanupTimeout = pick(\.cleanupTimeout)
            out.preview = pick(\.preview)
            return out
        }
    }

    private func apply(_ f: Fields) {
        if appURL != f.appURL { appURL = f.appURL }
        if password != f.password { password = f.password }
        if modelChoice != f.modelChoice { modelChoice = f.modelChoice }
        if customModel != f.customModel { customModel = f.customModel }
        if language != f.language { language = f.language }
        if target != f.target { target = f.target }
        if silenceSec != f.silenceSec { silenceSec = f.silenceSec }
        if maxSeconds != f.maxSeconds { maxSeconds = f.maxSeconds }
        if micDevice != f.micDevice { micDevice = f.micDevice }
        if autoStop != f.autoStop { autoStop = f.autoStop }
        if showBubble != f.showBubble { showBubble = f.showBubble }
        if restoreClipboard != f.restoreClipboard { restoreClipboard = f.restoreClipboard }
        if launchAtLogin != f.launchAtLogin { launchAtLogin = f.launchAtLogin }
        if cleanup != f.cleanup { cleanup = f.cleanup }
        if cleanupStyle != f.cleanupStyle { cleanupStyle = f.cleanupStyle }
        if cleanupTimeout != f.cleanupTimeout { cleanupTimeout = f.cleanupTimeout }
        if preview != f.preview { preview = f.preview }
    }

    public var model: String { modelChoice == Self.otherModel ? customModel : modelChoice }

    /// The language picker: Auto · Arabic · English, plus a code set elsewhere (kept, never dropped).
    public var languageOptions: [(code: String, name: String)] {
        Self.languages.contains(where: { $0.code == language }) ? Self.languages
            : Self.languages + [(language, language.uppercased())]
    }

    /// The App URL check (QA B6): http or https, a host, an optional port 1–65535, nothing after the path.
    public static func checkAppURL(_ raw: String) -> String? {
        let url = ShellConf_trim(raw)
        if url.contains(where: { $0.isNewline }) { return "One line only" }
        let example = "Use a full address, e.g. http://127.0.0.1:9000"
        guard let c = URLComponents(string: url), let scheme = c.scheme?.lowercased(), scheme == "http" || scheme == "https"
        else { return example }
        guard let host = c.host, !host.isEmpty else { return example }
        if let port = c.port, !(1...65535).contains(port) { return "The port must be 1–65535" }
        if c.query != nil || c.fragment != nil || c.user != nil { return example }
        // P8.1 item 6 (#77-10): plain http to a real domain name is refused (macOS blocks it); the value is not saved.
        if case let .refuse(why) = ServerURL.evaluate(url) { return why }
        return nil
    }

    /// P8.1 item 6: change the server settings that have no text field of their own (`APP_URL` with its pin and
    /// credential, `AUTH`, `TLS_PIN`, `ALLOW_PLAIN_PASSWORD`, `PASSWORD`) in one atomic save, on top of what is on disk.
    /// Returns false (and says why in `fileError`) when the file cannot be read or written.
    @discardableResult
    public func updateServer(_ change: (inout DictateConfig) -> Void) -> Bool {
        if loadFailed {
            if let disk = try? DictateConfig.load(path: path) {
                external(disk)
                loadFailed = false
                fileError = nil
            } else {
                fileError = Self.fixFileFirst
                return false
            }
        }
        if let disk = try? DictateConfig.load(path: path), disk != saved, disk.exists || !saved.exists { external(disk) }
        var next = saved
        change(&next)
        do { try next.validate(path: path) } catch {
            fileError = error.description
            return false
        }
        guard next != saved else { return true }
        let connectionChanged = next.appURL != saved.appURL || next.password != saved.password || next.auth != saved.auth
            || next.tlsPin != saved.tlsPin || next.allowPlainPassword != saved.allowPlainPassword
        do { try next.save(path: path) } catch {
            fileError = error.description
            return false
        }
        fileError = nil
        saved = next
        apply(Fields(next))
        saves += 1
        onSaved?(next, connectionChanged)
        return true
    }

    // P5 S4 Settings → Calls (#80-6 A): switches and pickers only, so each saves at once through `updateServer` (on top of
    // the file, like the server keys). `ids` turns several apps at once (the Browsers row).
    public func setMeetingDetect(_ on: Bool) { updateServer { $0.meetingDetect = on } }
    public func setMeetingTap(_ tap: String) { updateServer { $0.meetingTap = tap } }
    public func setAppleCalendar(_ id: String) { updateServer { $0.appleCalendar = id } }
    public func setMeetingApps(_ ids: [String], on: Bool) {
        updateServer { c in c.meetingApps = MeetingApps.allIDs.filter { ids.contains($0) ? on : c.meetingApps.contains($0) } }
    }

    /// Check and write. `only` = the fields to take from the window (a switch, a picker, the field you pressed
    /// Return in); the others stay as the file has them, so a half-typed address is never written by another
    /// change (QA B6). nil = every field (closing the window, a page switch). A field that doesn't check keeps the
    /// last good value in the file and says why; the others are still saved.
    @discardableResult
    public func commit(_ only: Set<SettingsField>? = nil) -> Bool {
        let take = only ?? Set(SettingsField.allCases)
        // Review round 2: the watcher reports an outside edit only ~1 s later. Read the file now, so a save made
        // inside that second builds on what is on disk and never writes an old APP_URL / PASSWORD back.
        // Not while the file is unreadable: nothing is written over it (W-A).
        if loadFailed {
            if let disk = try? DictateConfig.load(path: path) {
                external(disk)                // fixed on disk meanwhile: its values, plus what was changed here
                loadFailed = false
                fileError = nil
            } else {
                for f in take where f != .file { errors[f] = Self.fixFileFirst }
                return false
            }
        }
        // A file deleted while Settings is open keeps the settings already loaded (as DeviceSession.reload does,
        // S-a): the defaults are not merged in, and this save writes the file again from what was loaded.
        if let disk = try? DictateConfig.load(path: path), disk != saved, disk.exists || !saved.exists { external(disk) }
        var next = saved
        var errs = errors
        for f in take { errs[f] = nil }

        if take.contains(.appURL) {
            if let why = Self.checkAppURL(appURL) { errs[.appURL] = why } else { next.appURL = ShellConf_trim(appURL) }
        }
        if take.contains(.password) {
            if password.contains(where: { $0.isNewline }) || password.contains("\0") {
                errs[.password] = "The password can't contain a line break"
            } else {
                next.password = password
            }
        }
        if take.contains(.model) {
            let m = ShellConf_trim(model)
            if m.isEmpty { errs[.model] = "Type a model name, or pick one" } else { next.model = m }
        }
        if take.contains(.language) { next.language = language }
        if take.contains(.target) { next.translateTarget = TranslateTargets.normalise(target) }
        if take.contains(.autoStop) { next.autoStopSilence = autoStop }
        if take.contains(.silenceSec) {
            if let v = Double(silenceSec.replacingOccurrences(of: ",", with: ".").trimmingCharacters(in: .whitespaces)),
               v.isFinite, v >= 0, v <= 600 {
                next.silenceSec = v
            } else {
                errs[.silenceSec] = "Seconds from 0 to 600 (0 = never stop)"
            }
        }
        if take.contains(.maxSeconds) {
            if let n = Int(maxSeconds.trimmingCharacters(in: .whitespaces)), n >= 0 {
                next.maxSeconds = n
            } else {
                errs[.maxSeconds] = "Whole seconds, 0 or more (0 = no limit)"
            }
        }
        if take.contains(.showBubble) { next.showMicBubble = showBubble }
        if take.contains(.micDevice) { next.micDevice = micDevice }
        if take.contains(.restoreClipboard) { next.restoreClipboard = restoreClipboard }
        if take.contains(.launchAtLogin) { next.launchAtLogin = launchAtLogin }
        if take.contains(.cleanup) { next.cleanup = cleanup }
        if take.contains(.preview) { next.preview = preview }
        if take.contains(.cleanupStyle) { next.cleanupStyle = cleanupStyle }
        if take.contains(.cleanupTimeout) {
            if let n = Int(cleanupTimeout.trimmingCharacters(in: .whitespaces)), CleanupTimeout.range.contains(n) {
                next.cleanupTimeoutSec = n
            } else {
                errs[.cleanupTimeout] = "Whole seconds from 3 to 120"
            }
        }
        errors = errs

        var check = next
        do { try check.validate(path: path) } catch {
            fileError = error.description
            return false
        }
        let ok = take.allSatisfy { errs[$0] == nil }
        // Nothing changed: no write (opening Settings never creates or touches the file by itself).
        guard check != saved else { return ok }
        let connectionChanged = check.appURL != saved.appURL || check.password != saved.password
        do {
            try check.save(path: path)
        } catch {
            fileError = error.description
            return false
        }
        fileError = nil
        saved = check
        saves += 1
        onSaved?(check, connectionChanged)
        return ok
    }

    // MARK: Recording page (#76-2, verbatim from the approved sheet)

    public static let previewTitle = "Show words while speaking"
    public static let previewHint = "Words appear in the pill as you talk; the pasted text is still checked first."
    public static let previewOffInConsole = "Turned off in the console — System → Dictation → Live preview."

    /// The row's sub line and whether the switch can be used: greyed with the reason when the console's master switch
    /// is off (`master == false`); unknown (no answer, an older app) leaves it as it is.
    public static func previewRow(master: Bool?) -> (hint: String, enabled: Bool) {
        master == false ? (previewOffInConsole, false) : (previewHint, true)
    }

    // MARK: Clean up page (#58a copy, verbatim from the approved sheet)

    public static func styleHint(_ s: CleanupStyle) -> String {
        switch s {
        case .auto: return "Per app — picks the tone from the app you're dictating into:"
        case .light: return "Punctuation and capitals; removes um, uh and stutters. No rewording."
        case .standard: return "Light, plus false starts, repeats and “no, I mean…” fixes."
        case .formal: return "Standard, plus a polished formal tone. Same meaning."
        case .casual: return "Punctuation, um and uh; keeps your own phrasing and contractions."
        case .plain: return "Removes um, uh and stutters only. No text model needed."
        }
    }

    public static func styleExample(_ s: CleanupStyle) -> String {
        switch s {
        case .auto: return "email Formal · chat Casual · code and terminals Plain · others Light.\nThe rules live in the console, shared with the Linux app."
        case .light: return "e.g. “um so we uh we meet tuesday” → “So we meet Tuesday.”"
        case .standard: return "e.g. “we meet tuesday no I mean wednesday” → “We meet Wednesday.”"
        case .formal: return "e.g. “can you send it” → “Could you please send it?”"
        case .casual: return "e.g. “um yeah I'll be there in like ten” → “Yeah, I'll be there in like ten.”"
        case .plain: return "e.g. “um git push uh origin main” → “git push origin main”"
        }
    }

    /// #73-5: the Style pop-up's right-hand notes (`rules in the console` · `today's style` · `no text model`).
    public static func styleMenuNote(_ s: CleanupStyle) -> String {
        switch s {
        case .auto: return "rules in the console"
        case .light: return "today's style"
        case .plain: return "no text model"
        case .standard, .formal, .casual: return ""
        }
    }

    /// #73-5: the console's Tone per app section (System → Text & documents; web/src/lib/systemSections.ts).
    public static let tonePerAppRoute = "/#/system?tab=text&sec=tone-per-app"

    public static func modeTitle(_ m: CleanupMode) -> String {
        switch m {
        case .off: return "Off"
        case .on: return "On"
        case .translateOnly: return "Only the translate key"
        }
    }

    public static func gpuTitle(_ p: GpuPolicy) -> String {
        switch p {
        case .off: return "Off"
        case .smart: return "Smart"
        case .always: return "Always swap"
        }
    }

    /// The bold lead of the GPU sharing hint (`Smart — frees Whisper only when the text model doesn't fit.`).
    public static func gpuHint(_ p: GpuPolicy?) -> (lead: String, rest: String) {
        switch p {
        case .off: return ("Off", " — never frees memory for the text model.")
        case .always: return ("Always swap", " — frees Whisper before every clean-up.")
        case .smart, nil: return ("Smart", " — frees Whisper only when the text model doesn't fit.")
        }
    }

    // MARK: lists

    /// `System default (MacBook Pro Microphone)` first, then the pickable inputs (virtual/aggregate hidden, the
    /// configured one kept); a configured device that is unplugged stays in the list, marked.
    public static func micOptions(_ devices: [InputDevice], selected: String) -> [MicOption] {
        let def = devices.first(where: \.isDefault)
        var out = [MicOption(id: "", label: "System default" + (def.map { " (\($0.name))" } ?? ""))]
        for d in AudioDevices.pickable(devices, keepUID: selected) {
            out.append(MicOption(id: d.uid, label: d.name.isEmpty ? d.uid : d.name))
        }
        if !selected.isEmpty, !devices.contains(where: { $0.uid == selected }) {
            out.append(MicOption(id: selected, label: "Saved microphone (not connected — the default is used)"))
        }
        return out
    }
}

/// Python `str.strip()` is internal to DictateCore; for a field, plain whitespace trimming is enough (the
/// config's own `validate` applies the exact rule on save).
func ShellConf_trim(_ s: String) -> String { s.trimmingCharacters(in: .whitespacesAndNewlines) }
