// Whisper Dictate (macOS) — every way a take can fail, typed. `outcome` is the Linux state name the pill,
// the log and the tests use (dictate_core.py `_ERROR_OUTCOMES` + TakeEngine); `message` is the Linux
// wording with the Mac's ⌘V and paths.
import Foundation

public enum DictateError: Error, Equatable, Sendable, CustomStringConvertible {
    /// The app did not answer at all (refused, DNS, timeout).
    case unreachable(appURL: String, detail: String)
    /// 401: PASSWORD is wrong or missing.
    case wrongPassword(configPath: String)
    /// 429: the app's lockout after repeated wrong passwords (`Retry-After` seconds when sent).
    case rateLimited(retryAfter: Int?)
    /// 503 with no worker online.
    case workerOffline(detail: String)
    /// 503 while the owner clears the history (API contract: not the worker's fault, retry shortly).
    case historyClearing
    /// 404/405 on /v1/audio/translations: an app build without the route.
    case noTranslateEndpoint
    /// 413: the take is larger than the app accepts.
    case tooLarge(detail: String)
    /// Any other HTTP status.
    case http(code: Int, detail: String)
    /// 200 without a `text` string.
    case noText
    /// 200 with empty text: Whisper heard nothing.
    case noSpeech
    /// The take is below WAV.minBytes.
    case tooShort
    /// The recorder produced no audio at all.
    case noAudio
    /// The microphone could not start (device gone, engine error).
    case recorderFailed(detail: String)
    /// Microphone permission is denied (TCC).
    case microphoneDenied
    /// /v1/text/translate failed after a good transcription; the transcript is kept for Retry.
    case translateFailed(detail: String)
    /// Neither paste nor the clipboard took the text.
    case pasteFailed(detail: String)
    /// GS-5: the transcript is only the dictionary list recited back (the client's echo guard, or the clean-up's
    /// 422 `dictionary_echo`). Nothing is pasted.
    case dictionaryEcho

    // P8.1 item 6, a remote server. None of these ever sends audio, text or a secret.
    /// First connection to an https server whose certificate no CA vouches for (trust on first use): the take is kept
    /// and the owner approves the fingerprint in Settings.
    case untrustedCertificate(origin: String, spki: TLSFingerprint, subject: String, notAfter: Date?)
    /// A pinned server presented another key: a hard stop for every request, never accepted automatically.
    case certificateChanged(origin: String, pinned: TLSFingerprint, now: TLSFingerprint)
    /// The console password would cross the network unencrypted and the owner has not said `Send anyway`.
    case plainPasswordBlocked(origin: String)

    // P8.1 item 3, edit by voice. The selection is never part of an error.
    /// Nothing selected (AX empty and ⌘C copied nothing): no recording.
    case noSelection
    /// The focused field is a password field: nothing was read.
    case secureField
    /// Secure event input is on (another app protects typing): nothing was read.
    case secureInput
    /// The selection is longer than `EditRules.maxTextChars`: no recording.
    case selectionTooLong
    /// ⌘C fallback: the shortcut's keys were still held after 1.5 s (a ⌘C would arrive as ⌃⌥⌘C).
    case keysHeld
    /// Edit needs Accessibility (it reads the selection and pastes).
    case editNeedsAccessibility
    /// `422 not_an_edit`: the instruction is a question or a command, not a way to rewrite the text.
    case notAnEdit
    /// The edit took longer than EDIT_TIMEOUT_SEC (the server's 504, or the client gave up 2 s later).
    case editTimeout(seconds: Int)
    /// `/v1/text/edit` failed: `code` = the server's code (`no_text_model`, `model_failed`, …, or "" for none).
    case editFailed(code: String, detail: String)

    /// The certificate matter behind this error, if it is one.
    public var certificateIssue: CertificateIssue? {
        switch self {
        case let .untrustedCertificate(origin, spki, subject, notAfter):
            return .untrusted(CertificateApproval(origin: origin, fingerprint: spki, subject: subject, notAfter: notAfter))
        case let .certificateChanged(origin, pinned, now):
            return .changed(CertificateChange(origin: origin, pinned: pinned, now: now))
        default: return nil
        }
    }

    /// The Linux state name for this failure.
    public var outcome: String {
        switch self {
        case .unreachable: return "app-unreachable"
        case .wrongPassword: return "wrong-password"
        case .rateLimited: return "rate-limited"
        case .workerOffline: return "worker-offline"
        case .historyClearing, .tooLarge, .http, .noText: return "http-error"
        case .noTranslateEndpoint: return "no-translate"
        case .noSpeech, .tooShort: return "nothing-heard"
        case .noAudio, .recorderFailed: return "recorder-failed"
        case .microphoneDenied: return "mic-unavailable"
        case .translateFailed: return "translate-failed"
        case .pasteFailed: return "typing-failed"
        case .dictionaryEcho: return "dictionary-echo"
        case .untrustedCertificate: return "certificate-untrusted"
        case .certificateChanged: return "certificate-changed"
        case .plainPasswordBlocked: return "password-blocked"
        case .noSelection: return "edit-no-selection"
        case .secureField: return "edit-secure-field"
        case .secureInput: return "edit-secure-input"
        case .selectionTooLong: return "edit-too-long"
        case .keysHeld: return "edit-keys-held"
        case .editNeedsAccessibility: return "edit-needs-accessibility"
        case .notAnEdit: return "edit-not-an-edit"
        case .editTimeout: return "edit-timeout"
        case .editFailed: return "edit-failed"
        }
    }

    /// True when the audio is worth keeping for the pill's Retry (the app, not the take, failed).
    public var keepsAudio: Bool {
        switch self {
        case .unreachable, .wrongPassword, .rateLimited, .workerOffline, .historyClearing, .noTranslateEndpoint,
             .http, .noText, .pasteFailed, .untrustedCertificate, .certificateChanged, .plainPasswordBlocked:
            return true
        case .tooLarge, .noSpeech, .tooShort, .noAudio, .recorderFailed, .microphoneDenied, .translateFailed,
             .dictionaryEcho, .noSelection, .secureField, .secureInput, .selectionTooLong, .keysHeld, .editNeedsAccessibility,
             .notAnEdit, .editTimeout, .editFailed:
            return false
        }
    }

    public var message: String {
        switch self {
        case let .unreachable(url, detail):
            return "cannot reach the app at \(url)" + (detail.isEmpty ? "" : " (\(detail))") + " — is it running? (make status)"
        case let .wrongPassword(path):
            return "the app rejected the password — set PASSWORD in \(path) (chmod 600)"
        case let .rateLimited(after):
            return "the app is refusing this address after too many wrong passwords — try again in \(after ?? 30) s"
        case let .workerOffline(detail):
            return "the app has no transcription worker online" + (detail.isEmpty ? "" : " (\(detail))")
                + " — is the GPU worker up? (make status)"
        case .historyClearing:
            return "the app is clearing its history — try again in a moment"
        case .noTranslateEndpoint:
            return "this app build has no /v1/audio/translations yet — use the plain dictation key for now"
        case let .tooLarge(detail):
            return "the take is too large for the app" + (detail.isEmpty ? "" : " (\(detail))")
        case let .http(code, detail):
            return "the app returned HTTP \(code)" + (detail.isEmpty ? "" : ": \(detail)")
        case .noText:
            return "the app's reply had no text (unexpected response)"
        case .noSpeech:
            return "nothing was heard — press the key, speak, then press it again"
        case .tooShort:
            return "that was too short — press the key, speak, then press it again"
        case .noAudio:
            return "no audio was recorded (is the microphone available?)"
        case let .recorderFailed(detail):
            return "the microphone didn't start" + (detail.isEmpty ? "" : " (\(detail))")
        case .microphoneDenied:
            return "the microphone is off for Whisper Dictate — allow it in System Settings → Privacy & Security → Microphone"
        case let .translateFailed(detail):
            return Self.translateMessage(detail)
        case let .pasteFailed(detail):
            return "could not paste or copy the text" + (detail.isEmpty ? "" : " (\(detail))")
        case .dictionaryEcho:
            return "Heard only your dictionary words — nothing pasted"
        case let .untrustedCertificate(origin, spki, _, _):
            return "the certificate of \(ServerURL.displayHost(of: origin)) is not trusted yet (\(spki.short)) — approve it in Settings → Server; nothing was sent"
        case let .certificateChanged(origin, _, _):
            return "the certificate of \(ServerURL.displayHost(of: origin)) changed — nothing was sent; review it in Settings → Server"
        case let .plainPasswordBlocked(origin):
            return "this would send the console password unencrypted to \(ServerURL.displayHost(of: origin)) — pair with a key instead, or choose Send Anyway in Settings → Server"
        case .noSelection:
            return "select some text first, then press the edit key and say the change"
        case .secureField:
            return "can't edit a password field — nothing was read"
        case .secureInput:
            return "secure input is on (an app is protecting what you type) — nothing was read"
        case .selectionTooLong:
            return "the selection is too long to edit (max \(EditRules.maxTextChars) characters)"
        case .keysHeld:
            return "release the keys, then try again (the selection is copied with ⌘C once they are up)"
        case .editNeedsAccessibility:
            return "edit by voice needs Accessibility — it reads the selection and pastes (System Settings → Privacy & Security → Accessibility)"
        case .notAnEdit:
            return "That isn't an edit — try 'make it shorter'"
        case let .editTimeout(seconds):
            return "the edit took longer than \(seconds) s — the text is unchanged"
        case let .editFailed(code, detail):
            if code == "no_text_model" { return "no text model — set one in Whisper ASR → System → Text model (the text is unchanged)" }
            return "couldn't edit" + (detail.isEmpty ? "" : ": \(detail)") + " — the text is unchanged"
        }
    }

    public var description: String { "\(outcome): \(message)" }

    /// dictate_core.py `translate_error_message`: `Couldn't translate — <reason>`, never doubled.
    public static func translateMessage(_ error: String) -> String {
        let detail = error.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        let d = detail.isEmpty ? "the app didn't answer" : detail
        if d.lowercased().hasPrefix("couldn't translate") { return d }
        return "Couldn't translate — \(d)"
    }
}
