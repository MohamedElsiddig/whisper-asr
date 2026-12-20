// Whisper Dictate (macOS) — P8.1 item 3, edit by voice (docs/plans/P8.1-PLAN.md "Item 3", API-CONTRACT "P8.1 — Edit by
// voice", design #74): select text, press ⌃⌥E, say how to change it. The selection is read at the press (Accessibility,
// else a ⌘C that puts the owner's clipboard back at once), the instruction is transcribed (`X-Dictation-Mode: edit`),
// `POST /v1/text/edit` rewrites it, and a good answer is pasted over the selection — only when the same app is in
// front, the same text is still selected, and the app is not copy-only (terminals) or read-only. Shared rules for the
// Linux client: dictate/testdata/edit.json. Nothing here logs, stores or returns the selection in an error.
import Foundation

public enum EditRules {
    /// `MAX_TEXT_CHARS` on the server (code points).
    public static let maxTextChars = 20_000
    public static let timeoutRange = 3...120
    /// EDIT_TIMEOUT_SEC's default (owner, 10 Nov).
    public static let defaultTimeoutSec = 30
    /// The client gives up this long after the server's own deadline.
    public static let clientSlack = 2.0
    /// The pill shows at most this many characters of the selection (listening, `Edit · “first words…”`).
    public static let previewChars = 30
    public static let path = "/v1/text/edit"

    /// Copy-only apps (plan §2.5: a pasted line break could run a command): the result is copied, never pasted.
    /// The same list (with the Linux app ids) is in dictate/testdata/edit.json.
    public static let copyOnlyApps: Set<String> = [
        "com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable", "dev.warp.Warp", "com.mitchellh.ghostty",
        "net.kovidgoyal.kitty", "org.alacritty", "io.alacritty", "org.kde.konsole", "org.gnome.Terminal",
        "com.github.wez.wezterm", "co.zeit.hyper", "org.tabby", "com.raphaelamorim.rio",
    ]

    public static func isCopyOnly(_ bundleID: String?) -> Bool {
        guard let id = bundleID else { return false }
        return copyOnlyApps.contains(id)
    }

    /// EDIT_TIMEOUT_SEC: seconds (Python `float()`), rounded half-to-even, clamped to 3–120; not a number = 30.
    public static func parseTimeout(_ raw: String?) -> Int {
        guard let raw, let v = DictateConfig.parseDecimal(raw) else { return defaultTimeoutSec }
        return clampTimeout(v)
    }

    public static func clampTimeout(_ v: Double) -> Int {
        guard v.isFinite else { return defaultTimeoutSec }
        let r = v.rounded(.toNearestOrEven)
        return Int(min(Double(timeoutRange.upperBound), max(Double(timeoutRange.lowerBound), r)))
    }

    /// The server's cap on the instruction (code points).
    public static let maxInstructionChars = 500

    /// Review S8: an instruction longer than the server takes is cut at the last word boundary within the cap (a
    /// single over-long word is cut at the cap), instead of failing with `413 instruction_too_long`.
    public static func shortenInstruction(_ s: String) -> String {
        let scalars = s.unicodeScalars
        guard scalars.count > maxInstructionChars else { return s }
        let head = String(String.UnicodeScalarView(scalars.prefix(maxInstructionChars)))
        let next = scalars[scalars.index(scalars.startIndex, offsetBy: maxInstructionChars)]
        if next.properties.isWhitespace { return head.trimmingCharacters(in: .whitespacesAndNewlines) }
        guard let space = head.lastIndex(where: { $0.isWhitespace }) else { return head }
        return String(head[..<space]).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Nothing selected: empty or whitespace only.
    public static func isEmptySelection(_ s: String) -> Bool { s.allSatisfy { $0.isWhitespace || $0.isNewline } }

    /// Longer than the server takes (code points, as Python's `len`).
    public static func isTooLong(_ s: String) -> Bool { s.unicodeScalars.count > maxTextChars }

    /// The pill's `“hey can u send me the file…”`: whitespace collapsed, at most `previewChars` characters.
    public static func preview(_ s: String) -> String {
        let one = s.split(whereSeparator: { $0.isWhitespace || $0.isNewline }).joined(separator: " ")
        guard one.count > previewChars else { return "“\(one)”" }
        return "“\(one.prefix(previewChars).trimmingCharacters(in: .whitespaces))…”"
    }

    /// The op's word (#74 §3.2): Formal · Casual · Shorter · Longer · Fix grammar · Bullet points · Translate · Clean up
    /// · Your words.
    public static func opWord(_ op: String?) -> String? {
        switch op {
        case "formal": return "Formal"
        case "casual": return "Casual"
        case "shorter": return "Shorter"
        case "longer": return "Longer"
        case "grammar": return "Fix grammar"
        case "bullets": return "Bullet points"
        case "translate": return "Translate"
        case "cleanup": return "Clean up"
        case "free": return "Your words"
        default: return nil
        }
    }

    /// Why the text was not changed, as the pill's line 2 (#74 §3.2 guard words, sentence case).
    public static func reasonWords(_ reason: String, op: String?) -> String {
        switch reason {
        case "guard:length":
            if op == "shorter" { return "Rewrite wasn't shorter" }
            if op == "longer" { return "Rewrite wasn't longer" }
            return "Changed the length too much"
        case "guard:language": return "Changed the language"
        case "guard:code": return "Changed code"
        case "guard:list": return "Wasn't a list"
        case "guard:echo": return "Echoed the instruction"
        case "guard:empty": return "Answered nothing"
        case "unchanged": return "The model changed nothing"
        case "tone:off": return "Clean-up is off for this app"
        case "tone:plain-unchanged": return "Nothing to clean up"
        default: return "Text unchanged"
        }
    }
}

/// How the selection was read.
public enum SelectionVia: String, Sendable { case ax, copy }

/// The selected text at the press. Memory only, dropped by the next take; never logged (length and `via` only).
public struct EditSelection: Equatable, Sendable {
    public var text: String
    public var via: SelectionVia
    /// AX: whether the selected text can be set (false = read-only: a web page, a PDF). nil = unknown (⌘C path).
    public var editable: Bool?

    public init(text: String, via: SelectionVia, editable: Bool?) {
        self.text = text
        self.via = via
        self.editable = editable
    }
}

/// What reading the selection came to.
public enum SelectionRead: Equatable, Sendable {
    case found(EditSelection)
    /// Nothing selected (or the app doesn't say through Accessibility).
    case empty
    /// The focused field is a password field: nothing was read.
    case secure
    /// Review S7: secure event input is on (some app protects what you type): nothing was read.
    case secureInput
    /// ⌘C fallback: the keys were still held after 1.5 s.
    case keysHeld
    /// No Accessibility: nothing can be read (or pasted).
    case noAccess
}

/// Reads the selection of the app in front (DictateDevices.SelectionReader; tests use a fake).
@MainActor public protocol SelectionSource: AnyObject {
    /// The secure check, then Accessibility's selected text (`.empty` when it has none).
    func read() async -> SelectionRead
    /// The ⌘C fallback: wait until no modifier is held (≤ 1.5 s), post ⌘C, take the string, and put the owner's
    /// clipboard back at once.
    func readByCopy() async -> SelectionRead
    /// Right before the paste: is the same text still selected in the same element? The ⌘C path can't be re-read
    /// without another ⌘C, so there it means "no key press or click since the selection was read and for the last
    /// `quietFor` seconds" (review W2: the recording stopped that long ago).
    func stillSelected(_ s: EditSelection, quietFor: Double) async -> Bool
    /// Drop the kept element (the take ended).
    func forget()
}

/// Why the result was copied instead of pasted (the pill's line 2, the report's `kept-original`).
public enum EditCopyReason: String, Equatable, Sendable {
    /// The app in front is copy-only (a terminal).
    case terminal
    /// Accessibility says the selected text can't be set.
    case readOnly = "read-only"
    /// Another app came to the front, or the selection changed, while the edit ran.
    case moved
    /// No post-event access: the paster left it on the clipboard.
    case noAccess = "no-access"

    /// The report's `paste.reason`.
    public var reportReason: DictationReport.PasteReason {
        switch self {
        case .terminal: return .terminal
        case .readOnly: return .readonly
        case .moved: return .moved
        case .noAccess: return .access
        }
    }
}

/// What `POST /v1/text/edit` came to.
public enum EditResult: Equatable, Sendable {
    /// 200 `edited: true`: paste `text` (kept exactly as answered: the server re-attached the edge whitespace).
    case edited(text: String, op: String?, model: String?)
    /// 200 `edited: false`: a guard refused the rewrite; the document stays as it is. `rejected` = the refused
    /// rewrite (`rejected_text`, when the app sends it): the pill's Result copies it, never pastes.
    case unchanged(reason: String, op: String?, rejected: String? = nil)
    /// 422 `not_an_edit`.
    case notAnEdit
    /// The server's 504, or nothing within EDIT_TIMEOUT_SEC + 2 s.
    case tooSlow
    /// Anything else: the server's code (`no_text_model`, `model_failed`, …; "" = none) and its reason.
    case failed(code: String, detail: String)
}

extension AppClient {
    public static let editPath = EditRules.path

    /// The edit's result and whether the app itself answered (false = the client's own deadline, a transport error or
    /// a cancel: the report then says `client-timeout`).
    public struct EditAnswer: Equatable, Sendable {
        public var result: EditResult
        public var answered: Bool
        public init(result: EditResult, answered: Bool) {
            self.result = result
            self.answered = answered
        }
    }

    /// The JSON body (exposed for tests): `{text, instruction, timeout_sec}` — the selection exactly as selected.
    public static func editBody(_ text: String, instruction: String, timeoutSec: Int) -> Data {
        let payload: [String: Any] = ["text": text, "instruction": instruction, "timeout_sec": timeoutSec]
        return (try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])) ?? Data()
    }

    /// The request (exposed for tests): `X-Dictation-Id` + the take's app headers (an `op: cleanup` resolves the
    /// item-2 tone from them).
    public func editRequest(_ text: String, instruction: String, timeoutSec: Int, wait: Double,
                            dictationID: String?, app: DictationApp?) throws(DictateError) -> HTTPRequest {
        HTTPRequest(method: "POST", url: try url(Self.editPath),
                    headers: authorised(["Content-Type": "application/json", "Accept": "application/json"]
                        .merging(Self.dictationHeader(dictationID)) { a, _ in a }
                        .merging(DictationTag.appHeaders(app)) { a, _ in a }),
                    body: Self.editBody(text, instruction: instruction, timeoutSec: timeoutSec), timeout: wait)
    }

    /// POST /v1/text/edit. The server enforces `timeoutSec`; this side gives up `timeoutSec + 2` s after sending
    /// (`deadline` overrides that for tests). Never throws.
    public func edit(_ text: String, instruction: String, timeoutSec: Int, deadline: Double? = nil,
                     dictationID: String? = nil, app: DictationApp? = nil) async -> EditAnswer {
        let wait = deadline ?? (Double(timeoutSec) + EditRules.clientSlack)
        let req: HTTPRequest
        do {
            req = try editRequest(text, instruction: instruction, timeoutSec: timeoutSec, wait: wait,
                                  dictationID: dictationID, app: app)
        } catch {
            return EditAnswer(result: .failed(code: "", detail: "APP_URL is not a valid address"), answered: false)
        }
        let transport = self.transport
        let race = ReplyRace<EditAnswer>()
        return await withTaskCancellationHandler {
            await withCheckedContinuation { (cont: CheckedContinuation<EditAnswer, Never>) in
                race.begin(cont)
                race.add(Task {
                    let r: EditAnswer
                    do { r = EditAnswer(result: Self.classifyEdit(try await transport.send(req)), answered: true) } catch {
                        r = EditAnswer(result: (error as? TransportError)?.description == "timed out" ? .tooSlow
                                           : .failed(code: "", detail: "the app didn't answer"), answered: false)
                    }
                    race.finish(r)
                })
                race.add(Task {
                    try? await Task.sleep(nanoseconds: UInt64(max(0, wait) * 1_000_000_000))
                    if !Task.isCancelled { race.finish(EditAnswer(result: .tooSlow, answered: false)) }
                })
            }
        } onCancel: {
            race.finish(EditAnswer(result: .failed(code: "", detail: "cancelled"), answered: false))
        }
    }

    /// The answer, classified (API-CONTRACT "P8.1 — Edit by voice"; errors are `{error, code, detail}`).
    public static func classifyEdit(_ resp: HTTPResponse) -> EditResult {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        let code = json?["code"] as? String ?? ""
        let op = (json?["op"] as? String).flatMap(toneWord)
        switch resp.status {
        case 200:
            guard let t = json?["text"] as? String else { return .failed(code: "", detail: "the app returned no text") }
            if (json?["edited"] as? Bool) != true {
                let reason = (json?["reason"] as? String).flatMap(toneWord) ?? "unchanged"
                let rejected = (json?["rejected_text"] as? String).flatMap { EditRules.isEmptySelection($0) ? nil : $0 }
                return .unchanged(reason: reason, op: op, rejected: reason == "guard:empty" ? nil : rejected)
            }
            guard !EditRules.isEmptySelection(t) else { return .unchanged(reason: "guard:empty", op: op, rejected: nil) }
            return .edited(text: t, op: op, model: json?["model"] as? String)
        case 422 where code == "not_an_edit":
            return .notAnEdit
        case 409 where code == "no_text_model" || code.isEmpty:
            return .failed(code: "no_text_model", detail: "no text model")
        case 504:
            return .tooSlow
        case 401:
            return .failed(code: "unauthorized", detail: "the app rejected the password")
        case 404, 405:
            return .failed(code: "no_edit_endpoint", detail: "this app build has no edit by voice yet")
        default:
            let d = errorDetail(json).split(whereSeparator: \.isWhitespace).joined(separator: " ")
            return .failed(code: toneWord(code) ?? "", detail: d.isEmpty ? "the app answered HTTP \(resp.status)" : d)
        }
    }
}
