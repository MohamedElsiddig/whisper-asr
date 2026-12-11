// Whisper Dictate (macOS) — entry point. No flag: the menu-bar app (status item + #55a menu, #55b pill and mic
// bubble, #55c Settings, #55d first-run permissions window). Launch it with `open -b local.whisper-asr.dictate`
// or launchd, never from a shell (TCC would attribute the prompts to the terminal).
// None of the flags (except --record-test) starts NSApplication, opens the microphone, registers a hot key, touches the pasteboard,
// shows a window or prompts (TCC):
//   --self-test             the device layer end to end with fakes + an in-process fake app on 127.0.0.1; exit 0/1
//   --list-devices          CoreAudio inputs, transport, default, and which the picker hides (listing never prompts)
//   --permissions           the TCC status as permissions.json would carry it (printed, not written). From a shell
//                           this is the *terminal's* status: TCC attributes a child process to the app that launched it.
//   --record-test <seconds> record 0.5–30 s from MIC_DEVICE / the default through the app's recorder (EngineCapture),
//                           write the WAV to a temp file and print + log (dictate.log) its duration, RMS and peak.
//                           No network, no hot key, no window, never prompts (a mic not yet allowed is reported).
//                           Launch it through the bundle so the app's own Microphone grant applies:
//                           open -a ~/Applications/"Whisper Dictate.app" --args --record-test 2
//   --version               "Whisper Dictate <CFBundleShortVersionString> (<CFBundleVersion>)" ("dev" outside the bundle)
//   --render-icons <dir>    the seven menu-bar template PNGs at 2× (design review)
//   --render-ui <dir>       G1-S3: the pill, bubble, menu (facsimile), Settings pages and first-run window drawn
//                           offscreen from [sample] data, light + dark, 2× (design review; no window is shown)
//   --render-p59 <dir>      #59: the single-key Settings states (840 × 620 and 840 × 480), the ▾ menus and the
//                           menu-bar menu (facsimiles), light + dark, 2×.
//   --render-p58 <dir>      GS-5: the #58 clean-up pill states, the cleaning menu, every Settings page at the
//                           window's minimum size (Clean up on/off/no model/cloud, Hold to talk), light + dark, 2×
//   --render-p75 <dir>      P8.1 item 4 (#75): the assistant's pill and answer card states 1–16, Settings → Shortcuts
//                           with the fourth row, and the menu's Ask Assistant / Last Answer… items (light + dark, 2×)
//   --render-p76 <dir>      P8.1 item 5 (#76): the pill's streaming preview states 1–12 and Settings → Recording's
//                           "Show words while speaking" (on / off in the console), light and dark, 2×.
//   --render-p77 <dir>      P8.1 item 6 (#77): Settings → Server, the seven sign-in states, the certificate window and
//                           rows, plain http, the first-run Connect step + Step 2 of 2, the menu states and pills, Clean
//                           up read-only with a key (light + dark, 2×; [sample] data, no network, no Keychain)
//   --render-p79 <dir>      P9 M1 (#79-13 A, #79-15): the Add to Notes pills and the note_add confirm card
//   --render-p80 <dir>      P5 S4 (#80-1..6): the Record this call? panel + notice, the call pill states, the menu
//                           (facsimile), Settings → Permissions For calls and Settings → Calls (light + dark, 2×)
//   --render-p61 <dir>      #61a: Settings → Clean up with the Text model pop-up in every state (840 × 620 and
//                           840 × 480, scrolled to the end) and the menu facsimile, light + dark, 2×
//   --render-p12d <dir>     P12 N1: the native console window — 01 shell (Notes → web console), 02 a–e connecting states,
//                           02 f–i Starting the server… and its endings, 03 History (+ loading, empty, not updating),
//                           04 the transcript page (N2: bubbles + player, full text, audio deleted / loading),
//                           05 the saved copies (N3: History, a saved transcript, Not saved);
//                           1280 × 800, light + dark, 2×; [sample] data
//   --render-app-icon <dir> <dir>/AppIcon.iconset (16…1024 px) for iconutil; prints its path (build.sh)
// Internal: `--relaunched-from <pid>` (Relauncher) makes the single-instance guard wait for that pid to quit.
import AppKit
import DictateCore
import DictateDevices
import Foundation

@main struct WhisperDictateMain {
    static let usage = "usage: WhisperDictate [--self-test | --list-devices | --permissions | --record-test <seconds> | --version | --render-icons <dir> | --render-ui <dir> | --render-p58 <dir> | --render-p59 <dir> | --render-p61 <dir> | --render-p75 <dir> | --render-p76 <dir> | --render-p77 <dir> | --render-p79 <dir> | --render-p80 <dir> | --render-p12d <dir> | --render-app-icon <dir>]"

    @MainActor static func main() {
        let args = Array(CommandLine.arguments.dropFirst())
        if args.contains("--self-test") || args.contains(where: { $0.hasPrefix("--render-") }) {
            // Review C2: fakes only — the login keychain is never read or written by the self-test or a render.
            setenv(KeychainStore.noLoginKeychainEnv, "1", 1)
        }
        if args.contains("--self-test") {
            Task { @MainActor in exit(await SelfTest().run()) }
            RunLoop.main.run()                                   // services the main queue and main-actor jobs
        } else if args.contains("--list-devices") {
            let all = SystemAudioDevices().inputs()
            let shown = Set(AudioDevices.pickable(all).map(\.uid))
            for d in all {
                print("\(d.isDefault ? "*" : " ") \(d.name)\t\(d.uid)\t\(AudioDevices.transportName(d.transport))\(shown.contains(d.uid) ? "" : "\thidden")")
            }
            exit(0)
        } else if args.contains("--permissions") {
            let s = PermissionSnapshot(SystemPermissionProbe())
            let d = PermissionsFile.encode(s, restartNeeded: false, pid: ProcessInfo.processInfo.processIdentifier,
                                           at: Date().timeIntervalSince1970)
            FileHandle.standardOutput.write(d)
            exit(0)
        } else if args.contains("--record-test") {
            guard let v = value(args, "--record-test"), let seconds = Double(v), seconds >= 0.5, seconds <= 30 else {
                fail("--record-test needs a number of seconds from 0.5 to 30")
            }
            Task { @MainActor in exit(await RecordTest.run(seconds: seconds)) }
            RunLoop.main.run()
        } else if args.contains("--version") {
            print(versionLine(Bundle.main.infoDictionary))
            exit(0)
        } else if args.contains("--render-icons") {
            guard let dir = value(args, "--render-icons") else { fail("--render-icons needs a directory") }
            for icon in StatusIcon.allCases {
                guard let png = icon.png(scale: 2),
                      FileManager.default.createFile(atPath: "\(dir)/\(icon.rawValue)@2x.png", contents: png) else {
                    fail("cannot write \(dir)/\(icon.rawValue)@2x.png")
                }
            }
            exit(0)
        } else if args.contains("--render-ui") {
            guard let dir = value(args, "--render-ui") else { fail("--render-ui needs a directory") }
            do { for p in try RenderUI.run(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-p58") {
            guard let dir = value(args, "--render-p58") else { fail("--render-p58 needs a directory") }
            do { for p in try RenderUI.runP58(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-p59") {
            guard let dir = value(args, "--render-p59") else { fail("--render-p59 needs a directory") }
            do { for p in try RenderUI.runP59(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-p61") {
            guard let dir = value(args, "--render-p61") else { fail("--render-p61 needs a directory") }
            do { for p in try RenderUI.runP61(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-p75") {
            guard let dir = value(args, "--render-p75") else { fail("--render-p75 needs a directory") }
            do { for p in try RenderUI.runP75(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-p76") {
            guard let dir = value(args, "--render-p76") else { fail("--render-p76 needs a directory") }
            do { for p in try RenderUI.runP76(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-p77") {
            guard let dir = value(args, "--render-p77") else { fail("--render-p77 needs a directory") }
            do { for p in try RenderUI.runP77(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-p79") {
            guard let dir = value(args, "--render-p79") else { fail("--render-p79 needs a directory") }
            do { for p in try RenderUI.runP79(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-p80") {
            guard let dir = value(args, "--render-p80") else { fail("--render-p80 needs a directory") }
            do { for p in try RenderUI.runP80(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-p12d") {
            guard let dir = value(args, "--render-p12d") else { fail("--render-p12d needs a directory") }
            do { for p in try RenderUI.runP12d(dir: dir) { print(p) } } catch { fail("cannot render the UI: \(error)") }
            exit(0)
        } else if args.contains("--render-app-icon") {
            guard let dir = value(args, "--render-app-icon") else { fail("--render-app-icon needs a directory") }
            do { print(try AppIcon.writeIconset(into: dir)) } catch { fail("cannot write the app icon: \(error)") }
            exit(0)
        }
        // Only the internal relaunch flag (and the -psn_… LaunchServices once passed) may reach the app.
        var rest = args
        if let i = rest.firstIndex(of: SingleInstance.relaunchFlag) { rest.removeSubrange(i..<min(i + 2, rest.count)) }
        if let unknown = rest.first(where: { $0.hasPrefix("--") }) { fail("unknown flag \(unknown)\n\(usage)", code: 2) }
        // The bare build/test binary is not the app: it would take the hot keys from the running one and TCC would
        // name the terminal. Only the bundle (`make dictate`) runs it.
        guard Bundle.main.bundleURL.pathExtension == "app", Bundle.main.bundleIdentifier != nil else {
            fail("the menu-bar app runs only from Whisper Dictate.app (make dictate; open -b local.whisper-asr.dictate)\n\(usage)", code: 2)
        }
        runApp(relaunchedFrom: SingleInstance.relaunchedFrom(args))
    }

    /// Kept for the whole run: NSApplication holds its delegate weakly (S1).
    @MainActor static var delegate: AppDelegate? = nil

    /// The menu-bar app. NSApplication exists first, so the single-instance wait (a relaunch) runs on a timer
    /// with the main thread free (AppDelegate.applicationDidFinishLaunching). Never returns.
    @MainActor static func runApp(relaunchedFrom previous: pid_t?) -> Never {
        let app = NSApplication.shared
        let delegate = AppDelegate(lock: InstanceLock(), relaunchedFrom: previous)
        Self.delegate = delegate
        app.delegate = delegate
        app.setActivationPolicy(.accessory)
        withExtendedLifetime(delegate) { app.run() }
        exit(0)
    }

    static func versionLine(_ info: [String: Any]?) -> String {
        let short = info?["CFBundleShortVersionString"] as? String ?? "dev"
        let build = info?["CFBundleVersion"] as? String
        return "Whisper Dictate \(short)\(build.map { " (\($0))" } ?? "")"
    }

    static func value(_ args: [String], _ flag: String) -> String? {
        guard let i = args.firstIndex(of: flag), i + 1 < args.count, !args[i + 1].hasPrefix("--") else { return nil }
        return args[i + 1]
    }

    static func fail(_ message: String, code: Int32 = 1) -> Never {
        FileHandle.standardError.write(Data("whisper-dictate: \(message)\n".utf8))
        exit(code)
    }
}
