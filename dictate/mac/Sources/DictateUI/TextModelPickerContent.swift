// Whisper Dictate (macOS) — #61a: the Text model pop-up in Settings → Clean up, as data. The menu (grouped by
// source, variant A), the pop-up's own title and the one status line under it are built here from the app's answers,
// so the view only draws them and the tests read the exact words (spec `mockups/p61-textmodel-picker.md`).
import DictateCore
import Foundation

/// A source's model list (`GET /api/textmodel/models`), as last asked.
public enum TextModelListState: Equatable, Sendable {
    /// Being asked; the previous answer (if any) is still shown.
    case loading(previous: TextModelProbe?)
    case ready(TextModelProbe)
    case failed(String)

    public var probe: TextModelProbe? {
        switch self {
        case let .loading(p): return p
        case let .ready(p): return p
        case .failed: return nil
        }
    }

    public var isLoading: Bool { if case .loading = self { return true } else { return false } }
}

/// Why a pick was not saved (the pop-up has already gone back to the app's model).
public enum TextModelRefusal: Equatable, Sendable {
    case wrongPassword
    /// No answer; `still` = the model the app still uses.
    case noAnswer(still: String)
    case busy
    /// The app's own sentence.
    case other(String)

    public var sentence: String {
        switch self {
        case .wrongPassword: return "Not saved — Whisper ASR refused the password. Check it in General."
        case let .noAnswer(still):
            return still.isEmpty ? "Not saved — Whisper ASR didn't answer."
                                 : "Not saved — Whisper ASR didn't answer. Still using \(still)."
        case .busy: return "Not saved — the worker is busy with a job. Try again in a moment."
        case let .other(why): return "Not saved — \(why)"
        }
    }
}

/// The pop-up's own moment: idle, a pick being saved, the 4 s confirmation, a refusal.
public enum TextModelPhase: Equatable, Sendable {
    case idle
    case saving(TextModelChoice, name: String)
    case saved(name: String)
    case refused(TextModelRefusal)
}

/// One row of the menu.
public enum TextModelMenuEntry: Equatable, Sendable {
    case header(title: String, detail: String, spinner: Bool)
    case item(TextModelMenuItem)
    case separator
    case refresh
    case moreOptions
}

public struct TextModelMenuItem: Equatable, Sendable, Identifiable {
    public var id: String
    public var title: String
    /// Right-aligned words (`15.6 GB · 128K`, `downloaded · 1.4 GB`, `not used for dictation`); `loaded` adds
    /// `● loaded` before them.
    public var meta: String
    public var loaded: Bool
    public var checked: Bool
    public var enabled: Bool
    /// The model id is drawn in mono (LM Studio / Ollama / Cloud ids); Built-in labels are words.
    public var mono: Bool
    /// What picking it writes (nil = not pickable).
    public var choice: TextModelChoice?
    /// The context in `meta` is the model's maximum (not loaded): VoiceOver says "up to".
    public var contextIsMax = false

    public init(id: String, title: String, meta: String = "", loaded: Bool = false, checked: Bool = false,
                enabled: Bool = true, mono: Bool = true, choice: TextModelChoice? = nil, contextIsMax: Bool = false) {
        self.contextIsMax = contextIsMax
        self.id = id
        self.title = title
        self.meta = meta
        self.loaded = loaded
        self.checked = checked
        self.enabled = enabled
        self.mono = mono
        self.choice = choice
    }

    /// The meta as one line (`● loaded · 15.6 GB · 128K`).
    public var fullMeta: String { [loaded ? "● loaded" : "", meta].filter { !$0.isEmpty }.joined(separator: " · ") }
    /// VoiceOver: `loaded · 15.6 GB · 128K context`.
    public var accessibilityHint: String {
        var parts = meta.components(separatedBy: " · ")
        if let ctx = parts.last, ctx.hasSuffix("K") {
            parts[parts.count - 1] = contextIsMax ? "up to \(ctx) context" : "\(ctx) context"
        }
        let m = parts.joined(separator: " · ")
        return [loaded ? "loaded" : "", m].filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

/// The pop-up button itself (closed).
public struct TextModelPopupContent: Equatable, Sendable {
    public var title: String
    /// `Choose a model…` / `—` / `Checking…` (secondary colour, not mono).
    public var placeholder: Bool
    /// `Built-in`, `Ollama` or `Cloud` (none for LM Studio, the usual source).
    public var tag: String?
    /// Amber ⚠ in front (Cloud, LM Studio not running).
    public var warn: Bool
    public var enabled: Bool
    public var accessibilityLabel: String { "Text model, \(placeholder ? "none" : title)" }
    /// Tooltip: the full id when it may be truncated.
    public var help: String? { !placeholder && title.count > 28 ? title : nil }
}

/// The one status line under the pop-up (`Open Text model ↗` sits on its right).
public struct TextModelLine: Equatable, Sendable {
    public enum Icon: Equatable, Sendable { case okDot, ring, spinner, tick, warn, cross }
    public enum Tone: Equatable, Sendable { case plain, ok, warn, error }
    public var icon: Icon
    public var tone: Tone
    /// Text before `bold` (or the whole line).
    public var text: String
    /// The model name in bold, then `after` (`Saved — … now use <b>lfm3-1.7b</b>.`).
    public var bold: String? = nil
    public var after: String = ""
    /// Announced (role=status): Saving / Saved / Not saved / Loading.
    public var live = false
    /// While a model is being loaded: the moment it started (the view counts the seconds).
    public var loadingSince: Date? = nil

    /// The words as one string (VoiceOver, tests).
    public var plain: String { text + (bold ?? "") + after }
}

public enum TextModelPicker {
    public static let defaultLMStudioHost = "localhost:1234"
    public static let defaultOllamaHost = "localhost:11434"
    /// How long `Saved — …` stays before the normal line comes back.
    public static let savedSeconds = 4.0

    static func sourceName(_ s: String) -> String { TextModelStatus.sourceLabel(s) }

    /// The name a pick is shown under (`lfm3-1.7b`, `Qwen3.5 2B`).
    public static func name(_ choice: TextModelChoice, info: TextModelInfo?) -> String {
        switch choice {
        case let .local(_, m): return m
        case let .builtin(k): return info?.builtinLabel(k) ?? k
        }
    }

    // MARK: the menu (variant A: grouped by source)

    public static func menu(info: TextModelInfo?, lists: [String: TextModelListState],
                            phase: TextModelPhase = .idle) -> [TextModelMenuEntry] {
        var out: [TextModelMenuEntry] = []
        let pending: TextModelChoice? = { if case let .saving(c, _) = phase { return c } else { return nil } }()
        func checked(_ c: TextModelChoice) -> Bool { pending.map { $0 == c } ?? (info?.isCurrent(c) ?? false) }

        // LM Studio — always listed (it is the usual source); Ollama only when it answered.
        out += local("lmstudio", info: info, state: lists["lmstudio"], always: true, checked: checked)
        let ollama = local("ollama", info: info, state: lists["ollama"], always: false, checked: checked)
        if !ollama.isEmpty { out.append(.separator); out += ollama }

        if let info, !info.builtinModels.isEmpty {
            out.append(.separator)
            out.append(.header(title: "Built-in", detail: "· on the worker", spinner: false))
            for b in info.builtinModels {
                let choice = TextModelChoice.builtin(key: b.key)
                let meta: String
                let enabled: Bool
                if !b.installed {
                    meta = "not downloaded"; enabled = false
                } else if b.allowed == false {
                    meta = "doesn't fit this Mac"; enabled = false
                } else {
                    meta = ["downloaded", TextModelFormat.size(b.sizeBytes)].compactMap { $0 }.joined(separator: " · ")
                    enabled = info.builtinAvailable
                }
                out.append(.item(TextModelMenuItem(id: "builtin:\(b.key)", title: b.label, meta: meta,
                                                   loaded: b.installed && info.builtinLoaded == b.key,
                                                   checked: checked(choice), enabled: enabled, mono: false,
                                                   choice: enabled ? choice : nil)))
            }
        }

        // Cloud: listed so the owner sees why it is not offered (D3), never pickable.
        if let info, info.source == "cloud" || info.cloudAvailable {
            out.append(.separator)
            out.append(.header(title: "Cloud", detail: "", spinner: false))
            let title = info.source == "cloud" && !info.model.isEmpty ? info.model : "Cloud model"
            out.append(.item(TextModelMenuItem(id: "cloud", title: title, meta: "not used for dictation",
                                               checked: info.source == "cloud" && pending == nil, enabled: false,
                                               mono: title != "Cloud model")))
        }
        out += [.separator, .refresh, .moreOptions]
        return out
    }

    private static func local(_ source: String, info: TextModelInfo?, state: TextModelListState?, always: Bool,
                              checked: (TextModelChoice) -> Bool) -> [TextModelMenuEntry] {
        let name = sourceName(source)
        let fallback = source == "ollama" ? defaultOllamaHost : defaultLMStudioHost
        let saved = info?.source == source ? (info?.model ?? "") : ""
        let probe = state?.probe
        let host = TextModelFormat.hostPort(probe?.baseURL ?? (info?.source == source ? info?.baseURL : nil),
                                            fallback: fallback)
        let loading = state?.isLoading ?? true
        func savedItem(_ meta: String) -> TextModelMenuEntry {
            let c = TextModelChoice.local(source: source, model: saved)
            return .item(TextModelMenuItem(id: "\(source):\(saved)", title: saved, meta: meta, checked: checked(c),
                                           choice: c))
        }

        guard let probe else {
            if case let .failed(why) = state {
                guard always else { return [] }
                return [.header(title: name, detail: "· can't check", spinner: false),
                        .item(TextModelMenuItem(id: "\(source):failed", title: "Couldn't ask Whisper ASR (\(why))",
                                                enabled: false, mono: false))]
            }
            // Not asked yet / first answer pending: the saved model stays checked, one disabled line says why.
            guard always || !saved.isEmpty else { return [] }
            var e: [TextModelMenuEntry] = [.header(title: name, detail: "· \(host)", spinner: true)]
            if !saved.isEmpty { e.append(savedItem("")) }
            e.append(.item(TextModelMenuItem(id: "\(source):looking", title: "Looking for models…", enabled: false, mono: false)))
            return e
        }
        if probe.auth != nil {
            guard always || !saved.isEmpty else { return [] }
            return [.header(title: name, detail: "· needs its token", spinner: loading),
                    .item(TextModelMenuItem(id: "\(source):auth", title: "Set the LM Studio token in Text model", enabled: false,
                                            mono: false))]
        }
        if !probe.running {
            guard always || !saved.isEmpty else { return [] }
            return [.header(title: name, detail: "· not running", spinner: loading),
                    .item(TextModelMenuItem(id: "\(source):down", title: "No answer from \(host)", enabled: false, mono: false))]
        }
        var e: [TextModelMenuEntry] = [.header(title: name, detail: "· \(host)", spinner: loading)]
        if !saved.isEmpty, !probe.models.contains(where: { $0.id == saved }) { e.append(savedItem("not in the list")) }
        for m in probe.models {
            let c = TextModelChoice.local(source: source, model: m.id)
            let meta = [TextModelFormat.size(m.sizeBytes), TextModelFormat.context(m.contextTokens)].compactMap { $0 }
                .joined(separator: " · ")
            e.append(.item(TextModelMenuItem(id: "\(source):\(m.id)", title: m.id, meta: meta,
                                             loaded: probe.isLoaded(m.id) == true, checked: checked(c), choice: c,
                                             contextIsMax: m.contextIsMax && m.contextTokens != nil)))
        }
        if probe.models.isEmpty {
            e.append(.item(TextModelMenuItem(id: "\(source):empty", title: "No models in \(name)", enabled: false, mono: false)))
        }
        return e
    }

    // MARK: the pop-up (closed)

    public static func popup(status: TextModelStatus?, info: TextModelInfo?, lists: [String: TextModelListState],
                             phase: TextModelPhase = .idle) -> TextModelPopupContent {
        if case let .saving(choice, name) = phase {
            return TextModelPopupContent(title: name, placeholder: false, tag: tag(for: choice), warn: false, enabled: false)
        }
        switch status {
        case nil: return TextModelPopupContent(title: "Checking…", placeholder: true, tag: nil, warn: false, enabled: false)
        case .unknown: return TextModelPopupContent(title: "—", placeholder: true, tag: nil, warn: false, enabled: false)
        default: break
        }
        guard let info else {
            return TextModelPopupContent(title: "Choose a model…", placeholder: true, tag: nil, warn: false, enabled: true)
        }
        switch info.source {
        case "cloud":
            return TextModelPopupContent(title: info.model.isEmpty ? "Cloud model" : info.model, placeholder: false,
                                         tag: "Cloud", warn: true, enabled: true)
        case "builtin":
            guard let key = info.builtinKey, !key.isEmpty else {
                return TextModelPopupContent(title: "Choose a model…", placeholder: true, tag: nil, warn: false, enabled: true)
            }
            return TextModelPopupContent(title: info.builtinLabel(key) ?? key, placeholder: false, tag: "Built-in",
                                         warn: !info.ready, enabled: true)
        default:
            guard !info.model.isEmpty else {
                return TextModelPopupContent(title: "Choose a model…", placeholder: true, tag: nil, warn: false, enabled: true)
            }
            let p = lists[info.source]?.probe
            let down = p.map { !$0.running || $0.auth != nil } ?? false
            return TextModelPopupContent(title: info.model, placeholder: false,
                                         tag: info.source == "lmstudio" ? nil : sourceName(info.source),
                                         warn: down, enabled: true)
        }
    }

    static func tag(for c: TextModelChoice) -> String? {
        switch c {
        case let .local(s, _): return s == "lmstudio" ? nil : sourceName(s)
        case .builtin: return "Built-in"
        }
    }

    // MARK: the status line

    public static func line(status: TextModelStatus?, info: TextModelInfo?, lists: [String: TextModelListState],
                            phase: TextModelPhase = .idle, cleaningUpSince: Date? = nil) -> TextModelLine {
        switch phase {
        case .saving:
            return TextModelLine(icon: .spinner, tone: .plain, text: "Saving…", live: true)
        case let .saved(name):
            return TextModelLine(icon: .tick, tone: .ok, text: "Saved — dictation and Whisper ASR now use ", bold: name,
                                 after: ".", live: true)
        case let .refused(r):
            return TextModelLine(icon: .cross, tone: .error, text: r.sentence, live: true)
        case .idle: break
        }
        switch status {
        case nil:
            return TextModelLine(icon: .spinner, tone: .plain, text: "Reading the text model from Whisper ASR…")
        case let .unknown(why):
            if why == "wrong password" {
                return TextModelLine(icon: .warn, tone: .plain,
                                     text: "Can't read it — Whisper ASR refused the password. Check it in General.")
            }
            return TextModelLine(icon: .warn, tone: .plain, text: "Can't reach Whisper ASR (\(why)).")
        case .cloud:
            return TextModelLine(icon: .warn, tone: .warn, text: "Cloud isn't used for dictation — pick a local model.")
        default: break
        }
        let noModel = TextModelLine(icon: .warn, tone: .warn, text: "No text model yet — takes are pasted as spoken.")
        guard let info else { return noModel }
        if info.source == "builtin" {
            guard let key = info.builtinKey, !key.isEmpty else { return noModel }
            if !info.ready {
                let why = info.reason.isEmpty ? "The Built-in model isn't ready." : info.reason
                return TextModelLine(icon: .warn, tone: .warn, text: why)
            }
            if info.builtinLoaded == key {
                return TextModelLine(icon: .okDot, tone: .plain, text: "Loaded on the worker")
            }
            return TextModelLine(icon: .ring, tone: .plain, text: "On the worker · loads when a clean-up starts")
        }
        guard !info.model.isEmpty else { return noModel }
        let name = sourceName(info.source)
        guard let state = lists[info.source], let probe = state.probe else {
            if case let .failed(why) = lists[info.source] {
                return TextModelLine(icon: .warn, tone: .plain, text: "Can't check \(name) right now (\(why)).")
            }
            return TextModelLine(icon: .spinner, tone: .plain, text: "Looking for models in \(name)…")
        }
        if probe.auth != nil {
            return TextModelLine(icon: .warn, tone: .warn,
                                 text: "\(name) wants its token — set it in System → Text model.")
        }
        if !probe.running {
            return TextModelLine(icon: .warn, tone: .warn, text: "\(name) isn't running — start it, or pick a Built-in model.")
        }
        let listed = probe.models.first { $0.id == info.model }
        if listed == nil, !probe.models.isEmpty {
            return TextModelLine(icon: .warn, tone: .warn, text: "\(name) doesn't list this model — pick another one.")
        }
        let ctx = TextModelFormat.context(listed?.contextTokens).map { " · \($0) context" } ?? ""
        switch probe.isLoaded(info.model) {
        case true?:
            return TextModelLine(icon: .okDot, tone: .plain, text: "Loaded in \(name)\(ctx)")
        case false?:
            if let since = cleaningUpSince {
                return TextModelLine(icon: .spinner, tone: .plain, text: "Loading into \(name)…",
                                     after: " · the first clean-up waits for it", live: true, loadingSince: since)
            }
            return TextModelLine(icon: .ring, tone: .plain,
                                 text: "Not loaded · \(name) loads it on the first clean-up (a few seconds)")
        case nil:
            return TextModelLine(icon: .okDot, tone: .plain, text: "\(name) is running\(ctx)")
        }
    }
}

/// #61a: orders the text model's reads and writes like `GpuPolicySync` (the same rules, its own counters): a GET that
/// started before or while a PUT is pending is dropped, only the LATEST pick's reply is applied, and a refusal or an
/// out-of-order reply re-reads the app instead of restoring a stale value.
@MainActor public final class TextModelSync {
    private var writes = 0
    private var pending = 0
    private var finished = 0
    public init() {}

    public func beginRead() -> Int { pending > 0 ? -1 : writes }
    public func accept(read token: Int) -> Bool { token >= 0 && token == writes && pending == 0 }

    @discardableResult
    public func beginWrite() -> Int { writes += 1; pending += 1; return writes }

    public enum Reply: Equatable, Sendable {
        case show(TextModelInfo)
        case failed(TextModelRefusal)
        case drop
        case reread
    }

    /// Settle pick `id`; `still` = the model the app used before it (for the "didn't answer" sentence).
    public func finishWrite(_ id: Int, _ answer: TextModelPutAnswer, still: String) -> Reply {
        pending = max(0, pending - 1)
        guard id == writes else { return finished == writes ? .reread : .drop }
        finished = id
        switch answer {
        case let .saved(info): return .show(info)
        case .wrongPassword: return .failed(.wrongPassword)
        case .busy: return .failed(.busy)
        case let .refused(why): return .failed(.other(why))
        case .noAnswer: return .failed(.noAnswer(still: still))
        }
    }
}
