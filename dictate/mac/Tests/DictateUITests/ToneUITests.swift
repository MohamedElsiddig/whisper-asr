// P8.1 item 2 / #73-5 (approved 10 Nov): Settings → Clean up → Style is a pop-up of six (Per app, then Light, Standard,
// Formal, Casual, Plain) with right-hand notes; Per app shows the built-in tones and `Edit Tone per app ↗`; the header
// chip reads `Clean up · Per app`.
import DictateCore
@testable import DictateUI
import Foundation
import Testing

@Suite("P8.1 tone per app: Settings and header (#73-5)")
@MainActor
struct ToneUITests {
    @Test func thePopUpOrderAndNotes() {
        #expect(CleanupStyle.allCases.map(\.title) == ["Per app", "Light", "Standard", "Formal", "Casual", "Plain"])
        #expect(CleanupStyle.allCases.map(SettingsModel.styleMenuNote)
                == ["rules in the console", "today's style", "", "", "", "no text model"])
    }

    @Test func perAppHintAndLink() {
        #expect(SettingsModel.styleHint(.auto) == "Per app — picks the tone from the app you're dictating into:")
        #expect(SettingsModel.styleExample(.auto)
                == "email Formal · chat Casual · code and terminals Plain · others Light.\nThe rules live in the console, shared with the Linux app.")
        #expect(SettingsModel.tonePerAppRoute == "/#/system?tab=text&sec=tone-per-app")
        for s in CleanupStyle.allCases {
            #expect(!SettingsModel.styleHint(s).isEmpty && !SettingsModel.styleExample(s).isEmpty, "\(s)")
        }
    }

    @Test func headerChip() {
        #expect(StatusHeader.cleanupChip(.on, .auto)?.text == "Clean up · Per app")
        #expect(StatusHeader.cleanupChip(.translateOnly, .auto)?.text == "Clean up · Per app · translate key")
        #expect(StatusHeader.cleanupChip(.on, .casual)?.text == "Clean up · Casual")
        #expect(StatusHeader.cleanupChip(.off, .auto) == nil)
    }

    @Test func pickingAStyleWritesDictateConf() throws {
        let dir = NSTemporaryDirectory() + "tone-ui-\(UUID().uuidString)"
        let path = dir + "/dictate.conf"
        let s = SettingsModel(path: path)
        #expect(s.cleanupStyle == .auto, "a new setup")
        for style in [CleanupStyle.plain, .casual, .auto] {
            s.cleanupStyle = style
            #expect(s.commit([.cleanupStyle]))
            #expect(try DictateConfig.load(path: path).cleanupStyle == style)
        }
        try? FileManager.default.removeItem(atPath: dir)
    }

    // Review S1: an unreadable dictate.conf (group/world readable) shows Light, not the new-setup Per app.
    @Test func anUnreadableFileShowsLight() throws {
        let dir = NSTemporaryDirectory() + "tone-ui-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let path = dir + "/dictate.conf"
        try "CLEANUP_STYLE=auto\n".write(toFile: path, atomically: true, encoding: .utf8)
        chmod(path, 0o644)
        let s = SettingsModel(path: path)
        #expect(s.fileError != nil && s.cleanupStyle == .light)
        try? FileManager.default.removeItem(atPath: dir)
    }
}
