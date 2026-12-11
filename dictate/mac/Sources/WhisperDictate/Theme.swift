// Whisper Dictate (macOS) — design tokens for the G1-S3 windows (#55b pill, #55c D1 Settings, #55d permissions),
// taken from the approved mockups (design/whisper-ui/mockups/p55-*.html). Every colour is a light/dark pair
// (dynamic NSColor), text colours keep ≥ 4.5:1 on their surface in both appearances; sizes in points.
import AppKit
import DictateConsole
import DictateUI
import SwiftUI

@MainActor enum Theme {
    // MARK: sizes
    static let pillSize = NSSize(width: 300, height: 56)
    static let bubbleSize: CGFloat = 56
    /// Transparent room around the pill / bubble for its shadow (the panel is that much larger).
    static let shadowRoom: CGFloat = 14
    /// 55b placement A: the pill's bottom edge this far above the screen's visibleFrame (clears the Dock).
    static let pillGap: CGFloat = 24
    static let stopButton: CGFloat = 36
    static let cancelButton: CGFloat = 32
    static let drainWidth: CGFloat = 260
    static let settingsSize = NSSize(width: 840, height: 620)
    static let sidebarWidth: CGFloat = 200
    static let permissionsWidth: CGFloat = 620
    static let cardRadius: CGFloat = 10
    static let headerRadius: CGFloat = 12
    static let rowMinHeight: CGFloat = 44

    // MARK: colours

    nonisolated static func dynamic(_ light: UInt32, _ dark: UInt32, alpha: CGFloat = 1, darkAlpha: CGFloat? = nil) -> NSColor {
        NSColor(name: nil) { @Sendable a in
            let isDark = a.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            return rgb(isDark ? dark : light, alpha: isDark ? (darkAlpha ?? alpha) : alpha)
        }
    }

    nonisolated static func rgb(_ hex: UInt32, alpha: CGFloat = 1) -> NSColor {
        NSColor(srgbRed: CGFloat((hex >> 16) & 0xff) / 255, green: CGFloat((hex >> 8) & 0xff) / 255,
                blue: CGFloat(hex & 0xff) / 255, alpha: alpha)
    }

    /// Text tones (on the window, card and chip surfaces): light 4.9–6.4:1, dark 5.3–8.1:1.
    static let ok = dynamic(0x1A7F37, 0x4AC26B)
    static let warn = dynamic(0x9A5B00, 0xE3A33B)
    static let error = dynamic(0xC0271F, 0xFF7B72)
    static let link = dynamic(0x0A66D8, 0x5AA7FF)

    /// Surfaces.
    static let windowBackground = dynamic(0xF2F2F4, 0x1E1E20)
    static let sidebarBackground = dynamic(0xE9E9EC, 0x262628)
    static let card = dynamic(0xFFFFFF, 0x2C2C2E)
    static let cardBorder = dynamic(0x000000, 0xFFFFFF, alpha: 0.08, darkAlpha: 0.10)
    static let separator = dynamic(0x000000, 0xFFFFFF, alpha: 0.08, darkAlpha: 0.10)
    static let chip = dynamic(0x000000, 0xFFFFFF, alpha: 0.05, darkAlpha: 0.08)
    static let chipBorder = dynamic(0x000000, 0xFFFFFF, alpha: 0.08, darkAlpha: 0.10)
    static let selection = dynamic(0x0A66D8, 0x2F7CF6)
    /// The off track of the Settings switch (3:1 against the card in both appearances, knob left).
    static let switchOff = dynamic(0x000000, 0xFFFFFF, alpha: 0.18, darkAlpha: 0.24)

    /// The pill / bubble HUD (#45: shell + rim + shadow; follows Light/Dark).
    static let hud = dynamic(0xF7F7F8, 0x2A2A2D, alpha: 0.98)
    static let hudRim = dynamic(0x000000, 0xFFFFFF, alpha: 0.16, darkAlpha: 0.20)
    static let stopRed = rgb(0xE5484D)
    static let translateBlue = dynamic(0x2F6FEB, 0x5AA7FF)
    static let pillButton = dynamic(0xFFFFFF, 0x3A3A3D)
    static let drain = dynamic(0x000000, 0xFFFFFF, alpha: 0.22, darkAlpha: 0.28)
    /// #58: the clean-up purple as ink (the chip text, the sparkle, the budget bar): light 7.0:1 on white, dark 5.3:1 on the dark card
    /// — the tile purple 0xA855F7 is only 3.9:1 for text.
    static let cleanupInk = dynamic(0x7E22CE, 0xC084FC)
    /// P8.1 item 4 (#75): the assistant's teal as ink (bars, spinner, glyph, bar): light 5.4:1 on the pill, dark 9.6:1.
    static let assistantInk = dynamic(0x0E7C74, 0x40D2C2)
    /// #75-4 A: the answer card (360 pt wide, 18 pt corners) and its filled default button.
    static let cardWidth: CGFloat = 360
    static let cardRadius18: CGFloat = 18
    static let defaultButton = dynamic(0x0A66D8, 0x2F7CF6)
    /// SegmentedChoice: the chosen segment on its track. Dark: a lighter raised grey (the pill-button grey sat on the
    /// track at ~1.1:1 and the choice was hard to see — QA fix round); light: white on the grey track.
    static let segmentOn = dynamic(0xFFFFFF, 0x6C6C70)
    static let segmentTrack = dynamic(0x000000, 0x000000, alpha: 0.06, darkAlpha: 0.28)
    /// #59 warning sub-rows (Input Monitoring off, the 🌐 setting): the warn hue at 7 % / 10 % fill, 22 % / 30 % border.
    static let warnTint = dynamic(0x9A5B00, 0xE3A33B, alpha: 0.07, darkAlpha: 0.10)
    static let warnBorder = dynamic(0x9A5B00, 0xE3A33B, alpha: 0.22, darkAlpha: 0.30)
    /// P12 p12d-02 d: the info banner (*Server is newer*), the link hue at the warn banner's strengths.
    static let infoTint = dynamic(0x0A66D8, 0x5AA7FF, alpha: 0.07, darkAlpha: 0.10)
    static let infoBorder = dynamic(0x0A66D8, 0x5AA7FF, alpha: 0.22, darkAlpha: 0.30)
    /// P12 p12d-01: the console sidebar width.
    static let consoleSidebarWidth: CGFloat = 232
    static let consoleSize = NSSize(width: 1280, height: 800)
    /// P12 p12d-04 (78-1 C bubbles): your lines' bubble, and the other speakers' name inks in order of appearance.
    static let youBubble = dynamic(0xE3EEFC, 0x1F3555)
    static let speakerInks = [dynamic(0xB4421B, 0xFF9B73), dynamic(0x0B7A55, 0x4FD1A0), dynamic(0x7A3FB8, 0xC9A2FF)]

    /// Sidebar page tiles (System Settings style), white glyphs on these.
    static func tile(_ page: DictateUIPage) -> NSColor {
        switch page {
        case .general, .shortcuts: return rgb(0x8E8E93)
        case .server: return rgb(0x14A098)          // #77-6: the teal server tile
        case .languageModel: return rgb(0x2F7CF6)
        case .cleanup: return rgb(0xA855F7)
        case .recording: return rgb(0xF59E0B)
        case .calls: return rgb(0x34C759)            // #80-6 A: the green video tile
        case .paste: return rgb(0x34A853)
        case .permissions: return rgb(0x6366F1)
        }
    }

    /// P12 p12d-01: the console sidebar tiles (Transcribe red, History blue, Notes amber, Dictation purple, People indigo, System grey).
    static func consoleTile(_ s: ConsoleSection) -> NSColor {
        rgb([0xE5484D, 0x2F7CF6, 0xF59E0B, 0xA855F7, 0x6366F1, 0x8E8E93][s.rawValue])
    }

    static let brandStart = AppIcon.gradientStart
    static let brandEnd = AppIcon.gradientEnd
    static let micTile = rgb(0xF59E0B)
    static let axTile = rgb(0x2F7CF6)
    static let imTile = rgb(0x8E8E93)
    /// #80-6 A: the Meeting apps tiles and the prompt glyph, per MeetingApps id (+ "browsers"), as in the approved image.
    static func appTile(_ id: String) -> NSColor {
        switch id {
        case "zoom": return rgb(0x2D8CFF)
        case "teams": return rgb(0x5B5FC7)
        case "webex": return rgb(0x00A0D1)
        case "facetime": return rgb(0x34C759)
        case "slack": return rgb(0x611F69)
        case "discord": return rgb(0x5865F2)
        case "whatsapp": return rgb(0x25D366)
        default: return rgb(0x2F7CF6)
        }
    }
    /// #80-5: System Audio Recording and Calendars (the call rows' red tiles).
    static let callsTile = rgb(0xE5484D)
    /// #77-11: the Connect step's Server (teal) and Pairing code (grey) row tiles.
    static let serverTile = rgb(0x14A098)
    static let keyTile = rgb(0x8E8E93)
}

typealias DictateUIPage = DictateUI.SettingsPage

extension NSColor {
    var color: Color { Color(nsColor: self) }
}
