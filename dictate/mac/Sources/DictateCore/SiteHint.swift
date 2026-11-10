// Whisper Dictate (macOS) — P8.1 item 2 (tone per app), owner answer Q3 = B: an on-device site hint. When the frontmost
// app is a known browser, the app reads the focused window's title (Accessibility, already granted for ⌘V; no new
// permission) and matches it HERE against a fixed site list. Only the site key leaves the Mac (`X-Dictation-Site`);
// the title (it can hold an e-mail address or a subject) is never kept, logged, stored or sent. Pure and table-tested
// against dictate/testdata/tones.json; the keys are exactly the app's `BUILTIN_SITES`.
import Foundation

public enum SiteHint {
    public struct Site: Equatable, Sendable {
        public let key: String
        public let name: String
        /// The title's last part (after dropping the browser's own name and profile) is one of these, or starts with
        /// `tailPrefix`.
        let tails: [String]
        let tailPrefix: String?
        /// The title's first part, when it is followed by ` | ` (Discord's own `Discord | #general | Server`).
        let barHead: Bool
    }

    /// The fixed list, in the order a match is tried (dictate/testdata/tones.json `sites`).
    public static let sites: [Site] = [
        Site(key: "gmail", name: "Gmail", tails: ["gmail"], tailPrefix: nil, barHead: false),
        Site(key: "outlook", name: "Outlook", tails: ["outlook", "outlook (pwa)"], tailPrefix: nil, barHead: false),
        Site(key: "slack", name: "Slack", tails: ["slack"], tailPrefix: nil, barHead: false),
        Site(key: "whatsapp", name: "WhatsApp", tails: ["whatsapp", "whatsapp web"], tailPrefix: nil, barHead: false),
        Site(key: "teams", name: "Teams", tails: [], tailPrefix: "microsoft teams", barHead: false),
        Site(key: "discord", name: "Discord", tails: ["discord"], tailPrefix: nil, barHead: true),
    ]
    public static let keys = Set(sites.map(\.key))

    /// macOS browsers (the app's built-in `browser` category, mac ids). Matched case-insensitively.
    public static let browsers = ["com.apple.Safari", "com.google.Chrome", "org.mozilla.firefox",
                                  "company.thebrowser.Browser", "com.microsoft.edgemac", "com.brave.Browser"]
    static let browserSet = Set(browsers.map { $0.lowercased() })

    /// A title's trailing parts that name the browser itself (some browsers add them; Edge also adds a profile).
    static let browserNames: Set<String> = [
        "google chrome", "chrome", "chromium", "mozilla firefox", "firefox", "firefox developer edition",
        "firefox nightly", "safari", "microsoft edge", "edge", "brave", "brave browser", "arc",
    ]
    static let separators = [" - ", " – ", " — ", " | ", " · "]

    public static func isBrowser(_ bundleID: String?) -> Bool {
        guard let b = bundleID else { return false }
        return browserSet.contains(b.lowercased())
    }

    /// The site key for a frontmost app: nil unless it is a known browser and its window title matches.
    public static func site(bundleID: String?, title: String?) -> String? {
        guard isBrowser(bundleID), let title else { return nil }
        return match(title: title)
    }

    /// The site key a browser window title points at, or nil.
    public static func match(title: String) -> String? {
        let (parts, firstSep) = split(normalise(title))
        guard !parts.isEmpty else { return nil }
        var segs = parts.map(clean)
        var droppedBrowser = false
        while segs.count > 1, let last = segs.last, browserNames.contains(last.lowercased()) {
            segs.removeLast()
            droppedBrowser = true
        }
        var candidates = [segs.last!.lowercased()]
        if droppedBrowser, segs.count >= 3 { candidates.append(segs[segs.count - 2].lowercased()) }   // `… - Profile`
        for site in sites {
            for c in candidates where site.tails.contains(c) || (site.tailPrefix.map { c.hasPrefix($0) } ?? false) {
                return site.key
            }
            if site.barHead, segs.count >= 2, firstSep == " | ",
               site.tails.contains(segs[0].lowercased()) { return site.key }
        }
        return nil
    }

    /// Format characters (zero-width spaces Edge puts in its name) dropped, white space collapsed.
    static func normalise(_ s: String) -> String {
        let kept = s.unicodeScalars.filter { $0.properties.generalCategory != .format && $0.properties.generalCategory != .control }
        return String(String.UnicodeScalarView(kept)).split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }

    /// The title's parts and the separator after the first one.
    static func split(_ s: String) -> ([String], String?) {
        var parts: [String] = []
        var first: String? = nil
        var rest = Substring(s)
        while true {
            var best: (Range<Substring.Index>, String)? = nil
            for sep in separators {
                if let r = rest.range(of: sep), best == nil || r.lowerBound < best!.0.lowerBound { best = (r, sep) }
            }
            guard let (r, sep) = best else { break }
            parts.append(String(rest[..<r.lowerBound]))
            if first == nil { first = sep }
            rest = rest[r.upperBound...]
        }
        parts.append(String(rest))
        return (parts.map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }, first)
    }

    /// A part without unread counts and markers (`(3) `, `[2] `, `• `, `* `, `! `) and Edge's ` and 3 more pages`.
    static func clean(_ part: String) -> String {
        var s = part
        while true {
            let before = s
            if let r = s.range(of: #"^(\(\d+\+?\)|\[\d+\+?\]|[•*!])\s*"#, options: .regularExpression) { s.removeSubrange(r) }
            if s == before { break }
        }
        if let r = s.range(of: #"\s+and \d+ more pages?$"#, options: [.regularExpression, .caseInsensitive]) {
            s.removeSubrange(r)
        }
        return s.trimmingCharacters(in: .whitespaces)
    }
}
