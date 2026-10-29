// Entry point. CLI flags never start NSApplication, never open the microphone and never prompt (TCC).
//   --self-test               config/chords/WAV/silence/multipart/fake-HTTP/icons; exit 0/1
//   --transcribe-file <wav>   POST a WAV through APIClient to APP_URL (creates one job in the app)
//   --list-devices            CoreAudio input devices + transport; "hidden" = not offered in the picker (no prompt)
//   --permissions             TCC status JSON (no prompt; from a shell this is the *terminal's* status)
//   --render-icons <dir>      write idle/recording template PNGs at 2×
//   --render-app-icon <dir>   write <dir>/AppIcon.iconset (16…1024 px) for iconutil (build.sh)
// No flag: the menu-bar app. Launch it with `open -b local.whisper-asr.dictate` (not from a shell) so TCC
// attributes the prompts to the app and not to Terminal.
import AppKit

let args = Array(CommandLine.arguments.dropFirst())

func flagValue(_ name: String) -> String? {
    guard let i = args.firstIndex(of: name), i + 1 < args.count else { return nil }
    return args[i + 1]
}

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data("whisper-dictate: \(message)\n".utf8))
    exit(1)
}

if args.contains("--self-test") {
    exit(SelfTest().run())
} else if args.contains("--transcribe-file") {
    guard let path = flagValue("--transcribe-file") else { fail("--transcribe-file needs a WAV path") }
    let cfg: DictateConfig
    do { cfg = try DictateConfig.load() } catch { fail("\(error)") }
    guard let audio = FileManager.default.contents(atPath: path), audio.count > 44 else { fail("cannot read \(path)") }
    let t0 = Date()
    let r = APIClient(config: cfg).post(audio: audio, filename: (path as NSString).lastPathComponent,
                                        translate: args.contains("--translate"))
    let ms = Int(Date().timeIntervalSince(t0) * 1000)
    let out: [String: Any] = ["status": r.status.rawValue, "reason": r.reason, "code": r.code ?? 0, "latency_ms": ms,
                              "bytes": audio.count, "chars": r.text.count, "message": r.message,
                              "text": args.contains("--print-text") ? r.text : "(hidden; add --print-text)"]
    let d = (try? JSONSerialization.data(withJSONObject: out, options: [.sortedKeys, .prettyPrinted])) ?? Data()
    print(String(decoding: d, as: UTF8.self))
    exit(r.status == .ok ? 0 : 3)
} else if args.contains("--list-devices") {
    let all = AudioDevices.inputs()
    let shown = AudioDevices.pickable(all)
    for d in all {
        let hidden = shown.contains { $0.uid == d.uid } ? "" : "\thidden"
        print("\(d.isDefault ? "*" : " ") \(d.name)\t\(d.uid)\t\(AudioDevices.transportName(d.transport))\(hidden)")
    }
    exit(0)
} else if args.contains("--permissions") {
    print(Permissions.reportJSON())
    exit(0)
} else if args.contains("--render-icons") {
    guard let dir = flagValue("--render-icons") else { fail("--render-icons needs a directory") }
    for icon in StatusIcon.allCases {
        guard let png = icon.png(scale: 2) else { fail("cannot render \(icon.rawValue)") }
        FileManager.default.createFile(atPath: "\(dir)/\(icon.rawValue)@2x.png", contents: png)
    }
    exit(0)
} else if args.contains("--render-app-icon") {
    guard let dir = flagValue("--render-app-icon") else { fail("--render-app-icon needs a directory") }
    do {
        let set = try AppIcon.writeIconset(into: dir)
        print(set)
    } catch { fail("\(error)") }
    exit(0)
} else if let unknown = args.first(where: { $0.hasPrefix("--") }) {
    fail("unknown flag \(unknown)")
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
