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
        }
    }

    /// True when the audio is worth keeping for the pill's Retry (the app, not the take, failed).
    public var keepsAudio: Bool {
        switch self {
        case .unreachable, .wrongPassword, .rateLimited, .workerOffline, .historyClearing, .noTranslateEndpoint,
             .http, .noText, .pasteFailed:
            return true
        case .tooLarge, .noSpeech, .tooShort, .noAudio, .recorderFailed, .microphoneDenied, .translateFailed,
             .dictionaryEcho:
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
