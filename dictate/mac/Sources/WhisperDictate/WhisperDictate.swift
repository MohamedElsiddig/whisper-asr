// Whisper Dictate (macOS) — entry point. G1-S2 provides the headless flags; G1-S3 adds the menu-bar app
// (no flag) and G1-S4 the bundle, `--status`, `--version` and the single-instance socket verbs.
// None of these flags starts NSApplication, opens the microphone, registers a hot key, touches the pasteboard
// or prompts (TCC):
//   --self-test       the device layer end to end with fakes + an in-process fake app on 127.0.0.1; exit 0/1
//   --list-devices    CoreAudio inputs, transport, default, and which the picker hides (listing never prompts)
//   --permissions     the TCC status as permissions.json would carry it (printed, not written). From a shell this
//                     is the *terminal's* status: TCC attributes a child process to the app that launched it.
import DictateCore
import DictateDevices
import Foundation

@main struct WhisperDictateMain {
    static func main() async {
        let args = Array(CommandLine.arguments.dropFirst())
        if args.contains("--self-test") {
            exit(await SelfTest().run())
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
        }
        let unknown = args.first { $0.hasPrefix("--") } ?? "(none)"
        FileHandle.standardError.write(Data("""
            whisper-dictate: \(unknown == "(none)" ? "the menu-bar app arrives in G1-S3" : "unknown flag \(unknown)")
            usage: WhisperDictate --self-test | --list-devices | --permissions\n
            """.utf8))
        exit(2)
    }
}
