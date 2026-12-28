// Whisper Dictate (macOS) — the translate targets. Must stay identical to the server's allowlist
// (`translate.py`) and to dictate_core.py `TRANSLATE_TARGETS` / `TRANSLATE_TARGET_NAMES`.
public enum TranslateTargets {
    public static let defaultCode = "en"
    public static let codes = ["en", "ar", "fr", "es", "de", "it", "pt", "nl", "tr", "ru", "uk", "pl", "fa",
                               "ur", "hi", "zh", "ja", "ko", "he", "sv", "id", "cs", "ro", "el", "vi", "th"]
    public static let names: [String: String] = [
        "en": "English", "ar": "Arabic", "fr": "French", "es": "Spanish", "de": "German",
        "it": "Italian", "pt": "Portuguese", "nl": "Dutch", "tr": "Turkish", "ru": "Russian",
        "uk": "Ukrainian", "pl": "Polish", "fa": "Persian", "ur": "Urdu", "hi": "Hindi",
        "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "he": "Hebrew", "sv": "Swedish",
        "id": "Indonesian", "cs": "Czech", "ro": "Romanian", "el": "Greek", "vi": "Vietnamese",
        "th": "Thai",
    ]

    /// A supported lowercase code; empty or unknown → `en` (never blocks dictation).
    public static func normalise(_ raw: String) -> String {
        let code = ShellConf.trimPython(raw).lowercased()
        return codes.contains(code) ? code : defaultCode
    }

    /// The English name of a code; unknown codes read as English.
    public static func name(_ code: String) -> String {
        names[ShellConf.trimPython(code).lowercased()] ?? names[defaultCode]!
    }

    /// The picker label: the English name, else the code upper-cased.
    public static func displayName(_ code: String) -> String {
        let c = ShellConf.trimPython(code).lowercased()
        return names[c] ?? (c.isEmpty ? names[defaultCode]! : c.uppercased())
    }

    /// (code, name) for the picker: English first, then alphabetical by name.
    public static var ordered: [(code: String, name: String)] {
        let rest = codes.filter { $0 != defaultCode }.map { ($0, displayName($0)) }.sorted { $0.1 < $1.1 }
        return [(defaultCode, displayName(defaultCode))] + rest.map { (code: $0.0, name: $0.1) }
    }

    /// False for English (one /v1/audio/translations call, where the server runs its text model); every other target
    /// transcribes, then /v1/text/translate.
    public static func usesTextModel(_ code: String) -> Bool { normalise(code) != defaultCode }
}
