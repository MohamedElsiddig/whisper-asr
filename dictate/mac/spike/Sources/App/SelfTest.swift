// `--self-test`: no TCC prompt, no display interaction, no network beyond 127.0.0.1 on an ephemeral port.
// Plain assert runner (works with any swiftc; the shipped app does not depend on CLT's Testing.framework).
import AppKit
import CoreAudio
import Foundation

final class SelfTest {
    private var passed = 0
    private var failed: [String] = []
    private let scratch: String

    init() {
        scratch = NSTemporaryDirectory() + "whisper-dictate-selftest-\(ProcessInfo.processInfo.processIdentifier)"
    }

    private func check(_ name: String, _ ok: Bool, _ detail: @autoclosure () -> String = "") {
        if ok { passed += 1; print("  ok    \(name)") } else {
            let d = detail(); failed.append(name); print("  FAIL  \(name)\(d.isEmpty ? "" : " — \(d)")")
        }
    }

    private func throwsError(_ f: () throws -> Void) -> Bool { do { try f(); return false } catch { return true } }

    func run() -> Int32 {
        try? FileManager.default.createDirectory(atPath: scratch, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: scratch) }
        print("Whisper Dictate (mac spike) self-test")
        config(); chords(); wav(); silence(); multipart(); http(); icons(); appIcon(); devices(); accessWatch()
        print("\n\(passed) passed, \(failed.count) failed")
        if !failed.isEmpty { print("failed: " + failed.joined(separator: "; ")) }
        return failed.isEmpty ? 0 : 1
    }

    // MARK: config

    private func writeConf(_ text: String, mode: Int) -> String {
        let p = scratch + "/dictate-\(UUID().uuidString).conf"
        FileManager.default.createFile(atPath: p, contents: Data(text.utf8), attributes: [.posixPermissions: mode])
        return p
    }

    private func config() {
        print("config")
        let sample = """
        # sample dictate.conf (shared keys + Linux-only keys + an unknown key)
        APP_URL=http://127.0.0.1:9000/   # trailing slash and a comment
        PASSWORD='s3cr#t pass'
        MODEL="large-v3"
        LANGUAGE=AR
        TRANSLATE_TARGET=fr
        AUTO_STOP_SILENCE=off
        SILENCE_SEC=1.5
        SILENCE_RMS=0.02
        MAX_SECONDS=120
        SHOW_MIC_BUBBLE=no
        PASTE_PORTAL=off
        PASTE_CHORD=shift+insert
        SOMETHING_ELSE=kept-but-ignored
        export MIC_DEVICE=BuiltInMicrophoneDevice
        RESTORE_CLIPBOARD=off
        """
        let path = writeConf(sample, mode: 0o600)
        do {
            let c = try DictateConfig.load(path: path)
            check("APP_URL trailing slash and comment stripped", c.appURL == "http://127.0.0.1:9000", c.appURL)
            check("PASSWORD single-quoted with # and space", c.password == "s3cr#t pass")
            check("MODEL double-quoted", c.model == "large-v3", c.model)
            check("LANGUAGE lower-cased", c.language == "ar", c.language)
            check("TRANSLATE_TARGET fr", c.translateTarget == "fr")
            check("AUTO_STOP_SILENCE off", c.autoStopSilence == false)
            check("SILENCE_SEC 1.5 / SILENCE_RMS 0.02", c.silenceSec == 1.5 && c.silenceRMS == 0.02)
            check("MAX_SECONDS 120", c.maxSeconds == 120)
            check("SHOW_MIC_BUBBLE no → false", c.showMicBubble == false)
            check("Mac keys MIC_DEVICE (export form) and RESTORE_CLIPBOARD", c.micDevice == "BuiltInMicrophoneDevice" && !c.restoreClipboard)
            check("exists flag set", c.exists)
        } catch { check("sample config loads", false, "\(error)") }

        let missing = (try? DictateConfig.load(path: scratch + "/nope.conf")) ?? DictateConfig(exists: true)
        check("missing file → defaults", !missing.exists && missing == DictateConfig())
        check("defaults: 9000, large-v3-turbo, auto, 300 s, en, 2.5 s, 0.01, restore on",
              missing.appURL == "http://127.0.0.1:9000" && missing.model == "large-v3-turbo" && missing.language == "auto"
              && missing.maxSeconds == 300 && missing.translateTarget == "en" && missing.silenceSec == 2.5
              && missing.silenceRMS == 0.01 && missing.restoreClipboard && missing.autoStopSilence)
        check("group/world-readable file refused", throwsError { _ = try DictateConfig.load(path: writeConf("MODEL=x\n", mode: 0o644)) })
        check("APP_URL without http(s) refused", throwsError { _ = try DictateConfig.parse(text: "APP_URL=ftp://x\n") })
        check("SILENCE_RMS 0 refused", throwsError { _ = try DictateConfig.parse(text: "SILENCE_RMS=0\n") })
        check("MAX_SECONDS -1 refused", throwsError { _ = try DictateConfig.parse(text: "MAX_SECONDS=-1\n") })
        check("MODEL empty refused", throwsError { _ = try DictateConfig.parse(text: "MODEL=''\n") })
        check("unsupported TRANSLATE_TARGET falls back to en",
              (try? DictateConfig.parse(text: "TRANSLATE_TARGET=xx\n").translateTarget) == "en")
        check("shell value: backslash escape and double-quote escape",
              DictateConfig.shellValue(#"a\ b "c\"d""#) == #"a b c"d"#, DictateConfig.shellValue(#"a\ b "c\"d""#))
        check("shell value: unterminated quote kept raw", DictateConfig.shellValue("'oops") == "'oops")
        check("shell value: mid-word # is not a comment", DictateConfig.shellValue("a#b") == "a#b")
    }

    // MARK: chords

    private func chords() {
        print("chords")
        func ok(_ s: String) -> Chord? { try? Chord.parse(s) }
        if let d = ok("Ctrl+Alt+D") {
            check("Ctrl+Alt+D → ⌃⌥D, kVK_ANSI_D, controlKey|optionKey",
                  d.display == "⌃⌥D" && d.keyCode == 0x02 && d.carbonModifiers == 0x1800, "\(d.display) \(d.keyCode) \(d.carbonModifiers)")
        } else { check("Ctrl+Alt+D parses", false) }
        check("Ctrl+Alt+T → ⌃⌥T (translate default)", ok("ctrl+alt+t")?.display == "⌃⌥T")
        check("Meta = ⌘: Meta+Alt+T → ⌥⌘T, cmdKey|optionKey",
              ok("Meta+Alt+T")?.display == "⌥⌘T" && ok("Meta+Alt+T")?.carbonModifiers == 0x0900)
        check("super/win alias Meta", ok("super+shift+K")?.display == "⇧⌘K" && ok("Win+Ctrl+K")?.display == "⌃⌘K")
        check("modifier order normalised, storage keeps Linux spelling",
              ok("Shift+Meta+Ctrl+Alt+x")?.storage == "Ctrl+Alt+Shift+Meta+X")
        check("solo F8 allowed", ok("F8")?.keyCode == 0x64)
        check("solo Pause allowed", ok("Pause") != nil)
        check("Ctrl+esc alias → Escape", ok("ctrl+esc")?.key == "Escape")
        check("⌥-only refused (macOS 15+)", ok("Alt+D") == nil)
        check("⌥⇧-only refused (macOS 15+)", ok("Shift+Alt+D") == nil)
        check("⌃⌥⇧ allowed", ok("Ctrl+Alt+Shift+D") != nil)
        check("bare letter refused", ok("D") == nil)
        check("bare Space refused", ok("Space") == nil)
        check("modifiers only refused", ok("Ctrl+Alt") == nil)
        check("two keys refused", ok("Ctrl+D+E") == nil)
        check("empty part refused", ok("Ctrl++D") == nil)
        check("unknown word refused", ok("Hyper+D") == nil)
        check("F25 refused", ok("F25") == nil)
    }

    // MARK: WAV + silence

    private func u32(_ d: Data, _ o: Int) -> UInt32 { d.subdata(in: o..<o + 4).withUnsafeBytes { $0.loadUnaligned(as: UInt32.self) }.littleEndian }
    private func u16(_ d: Data, _ o: Int) -> UInt16 { d.subdata(in: o..<o + 2).withUnsafeBytes { $0.loadUnaligned(as: UInt16.self) }.littleEndian }

    private func wav() {
        print("wav")
        let samples: [Int16] = [0, 1, -1, 32767, -32768, 1234]
        let d = WAV.encode(samples: samples)
        check("size 44 + 2·n", d.count == 44 + 12, "\(d.count)")
        check("RIFF/WAVE/fmt /data tags", String(decoding: d[0..<4], as: UTF8.self) == "RIFF"
              && String(decoding: d[8..<12], as: UTF8.self) == "WAVE" && String(decoding: d[12..<16], as: UTF8.self) == "fmt "
              && String(decoding: d[36..<40], as: UTF8.self) == "data")
        check("RIFF chunk size = 36 + data", u32(d, 4) == 36 + 12)
        check("fmt: PCM, mono, 16000 Hz, 32000 B/s, align 2, 16 bit",
              u32(d, 16) == 16 && u16(d, 20) == 1 && u16(d, 22) == 1 && u32(d, 24) == 16000
              && u32(d, 28) == 32000 && u16(d, 32) == 2 && u16(d, 34) == 16)
        check("data size and little-endian samples", u32(d, 40) == 12 && u16(d, 44 + 6) == 0x7FFF && u16(d, 44 + 8) == 0x8000)
        check("empty take is a valid 44-byte WAV", WAV.encode(samples: []).count == 44)
    }

    private func sine(_ amp: Double, _ n: Int = 1600) -> [Int16] {
        (0..<n).map { Int16(amp * 32767 * sin(2 * .pi * 440 * Double($0) / 16000)) }
    }

    private func silence() {
        print("silence")
        let loud = WAV.rms(sine(0.5)), quiet = WAV.rms(sine(0.001))
        check("RMS of a 0.5 sine ≈ 0.354", abs(loud - 0.3535) < 0.01, "\(loud)")
        check("RMS of zeros = 0, empty = 0", WAV.rms([Int16](repeating: 0, count: 100)) == 0 && WAV.rms([Int16]()) == 0)
        // 0.1 s chunks: 3 s silence before speech never fires.
        var t = SilenceTracker(threshold: 0.01, seconds: 2.5)
        var fired = false
        for i in 0..<30 { fired = fired || t.update(now: Double(i) * 0.1, rms: quiet) }
        check("silence before speech never stops the take", !fired && !t.speechStarted)
        var firedAt: Double? = nil
        var fires = 0
        for i in 30..<40 { _ = t.update(now: Double(i) * 0.1, rms: loud) }          // 1 s speech
        for i in 40..<90 { if t.update(now: Double(i) * 0.1, rms: quiet) { fires += 1; firedAt = firedAt ?? Double(i) * 0.1 } }
        check("speech then 2.5 s quiet fires once at ~6.5 s", fires == 1 && abs((firedAt ?? 0) - 6.5) < 0.11, "\(fires) \(firedAt ?? -1)")
        var r = SilenceTracker(threshold: 0.01, seconds: 2.5)
        _ = r.update(now: 0, rms: loud)
        _ = r.update(now: 0.1, rms: quiet)
        _ = r.update(now: 2.0, rms: quiet)
        _ = r.update(now: 2.1, rms: loud)                 // speech again resets the wait
        let early = r.update(now: 4.0, rms: quiet) || r.update(now: 6.0, rms: quiet)
        check("speech in the gap restarts the wait", !early && r.quietElapsed(now: 6.0) == 2.0, "\(String(describing: r.quietElapsed(now: 6.0)))")
        var off = SilenceTracker(threshold: 0.01, seconds: 0)
        _ = off.update(now: 0, rms: loud)
        check("SILENCE_SEC 0 never stops", !(0..<100).contains { off.update(now: Double($0), rms: 0) })
    }

    // MARK: multipart + HTTP

    private func multipart() {
        print("multipart")
        let (b, body) = Multipart.build(fields: [("model", "large-v3-turbo"), ("response_format", "json")],
                                        filename: "take.wav", audio: Data([1, 2, 3]), boundary: "BOUND")
        let expected = "--BOUND\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nlarge-v3-turbo\r\n"
            + "--BOUND\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\njson\r\n"
            + "--BOUND\r\nContent-Disposition: form-data; name=\"file\"; filename=\"take.wav\"\r\nContent-Type: audio/wav\r\n\r\n"
        var want = Data(expected.utf8); want.append(contentsOf: [1, 2, 3]); want.append(Data("\r\n--BOUND--\r\n".utf8))
        check("byte-exact body (same as dictate_core._multipart)", b == "BOUND" && body == want)
        let auto = APIClient(config: DictateConfig()).makeRequest(audio: Data(), filename: "t.wav", translate: false)
        let autoBody = String(decoding: auto.httpBody ?? Data(), as: UTF8.self)
        check("language omitted when auto, no prompt when empty", !autoBody.contains("name=\"language\"") && !autoBody.contains("name=\"prompt\""))
        check("no Authorization header without PASSWORD", auto.value(forHTTPHeaderField: "Authorization") == nil)
        var c = DictateConfig(); c.language = "ar"; c.password = "pw"
        let ar = APIClient(config: c).makeRequest(audio: Data(), filename: "t.wav", translate: true, prompt: "Names and terms: X")
        let arBody = String(decoding: ar.httpBody ?? Data(), as: UTF8.self)
        check("language and prompt sent when set", arBody.contains("name=\"language\"\r\n\r\nar\r\n") && arBody.contains("Names and terms: X"))
        check("Bearer header with PASSWORD", ar.value(forHTTPHeaderField: "Authorization") == "Bearer pw")
        check("translate → /v1/audio/translations", ar.url?.path == "/v1/audio/translations")
    }

    private func http() {
        print("http (fake app on 127.0.0.1)")
        guard let server = FakeServer() else { check("fake server starts", false); return }
        defer { server.close() }
        var cfg = DictateConfig(); cfg.appURL = "http://127.0.0.1:\(server.port)"
        let audio = WAV.encode(samples: sine(0.3, 8000))

        server.reply = (200, #"{"text":"  hello \n  world  "}"#)
        let ok = APIClient(config: cfg, timeout: 10).post(audio: audio)
        let req = server.lastRequest
        check("200 → ok, whitespace collapsed", ok.status == .ok && ok.text == "hello world", "\(ok)")
        check("request line POST /v1/audio/transcriptions", req.head.hasPrefix("POST /v1/audio/transcriptions HTTP/1.1"))
        check("multipart Content-Type with boundary", req.head.lowercased().contains("content-type: multipart/form-data; boundary=----whisperdictate"))
        check("no Authorization sent when PASSWORD is empty", !req.head.lowercased().contains("authorization:"))
        check("server got the WAV bytes intact", req.body.range(of: audio) != nil, "\(req.body.count) bytes")

        cfg.password = "pw"
        server.reply = (401, #"{"error":{"message":"invalid API key"}}"#)
        let un = APIClient(config: cfg, timeout: 10).post(audio: audio)
        check("Bearer sent when PASSWORD set", server.lastRequest.head.contains("Authorization: Bearer pw"))
        check("401 → unauthorized", un.status == .unauthorized)
        server.reply = (503, #"{"error":{"message":"transcription worker is offline"}}"#)
        check("503 → worker-offline", APIClient(config: cfg, timeout: 10).post(audio: audio).reason == "worker-offline")
        server.reply = (200, #"{"text":"   "}"#)
        check("blank text → empty", APIClient(config: cfg, timeout: 10).post(audio: audio).status == .empty)
        server.reply = (200, #"{"nope":1}"#)
        check("no text field → no_text", APIClient(config: cfg, timeout: 10).post(audio: audio).status == .noText)
        server.reply = (404, #"{"detail":"Not Found"}"#)
        check("404 on translate → no-endpoint", APIClient(config: cfg, timeout: 10).post(audio: audio, translate: true).reason == "no-endpoint")
        check("translate path requested", server.lastRequest.head.hasPrefix("POST /v1/audio/translations "))
        server.reply = (404, #"{"detail":"Not Found"}"#)
        check("404 on dictate → http-error", APIClient(config: cfg, timeout: 10).post(audio: audio).reason == "http-error")
        let port = server.port
        server.close()
        cfg.appURL = "http://127.0.0.1:\(port)"
        check("closed port → unreachable", APIClient(config: cfg, timeout: 5).post(audio: audio).status == .unreachable)
    }

    private func icons() {
        print("icons (offscreen bitmap, no window)")
        let idle = StatusIcon.idle.coverage(), rec = StatusIcon.recording.coverage()
        check("idle bars draw (sparse)", idle > 0.05 && idle < 0.45, "\(idle)")
        check("recording square draws (dense, bars knocked out)", rec > 0.6 && rec < 0.97, "\(rec)")
        check("icons are template images", StatusIcon.idle.image.isTemplate && StatusIcon.recording.image.isTemplate)
    }

    // MARK: app icon, mic filter, Accessibility watch

    private func rgba(_ rep: NSBitmapImageRep, _ x: Int, _ yFromTop: Int) -> (r: Double, g: Double, b: Double, a: Double) {
        guard let c = rep.colorAt(x: x, y: yFromTop)?.usingColorSpace(.deviceRGB) else { return (0, 0, 0, 0) }
        return (Double(c.redComponent), Double(c.greenComponent), Double(c.blueComponent), Double(c.alphaComponent))
    }

    private func appIcon() {
        print("app icon (offscreen bitmap, no window)")
        let names = AppIcon.iconset.map(\.name)
        check("iconset has the 10 iconutil entries (16…512 pt, @1x + @2x)",
              names == ["icon_16x16.png", "icon_16x16@2x.png", "icon_32x32.png", "icon_32x32@2x.png",
                        "icon_128x128.png", "icon_128x128@2x.png", "icon_256x256.png", "icon_256x256@2x.png",
                        "icon_512x512.png", "icon_512x512@2x.png"], "\(names)")
        check("@2x entries are twice the @1x pixels",
              stride(from: 0, to: AppIcon.iconset.count, by: 2).allSatisfy { AppIcon.iconset[$0 + 1].px == 2 * AppIcon.iconset[$0].px })
        for px in [16, 32, 64, 128, 256, 512, 1024] {
            let rep = AppIcon.png(px: px).flatMap { NSBitmapImageRep(data: $0) }
            check("PNG \(px)×\(px) px", rep?.pixelsWide == px && rep?.pixelsHigh == px,
                  "\(rep?.pixelsWide ?? -1)×\(rep?.pixelsHigh ?? -1)")
        }
        guard let big = AppIcon.bitmap(px: 1024) else { check("1024 px renders", false); return }
        check("corner outside the tile is transparent", rgba(big, 4, 4).a < 0.02, "\(rgba(big, 4, 4))")
        let mid = rgba(big, 512, 512)                       // the tall middle bar
        check("middle bar is white", mid.r > 0.95 && mid.g > 0.95 && mid.b > 0.95 && mid.a > 0.99, "\(mid)")
        let tl = rgba(big, 200, 200), br = rgba(big, 824, 824)
        check("tile is blue/indigo and opaque", tl.a > 0.99 && br.a > 0.99 && tl.b > 0.85 && tl.b > tl.r + 0.3 && br.b > br.g + 0.3,
              "\(tl) \(br)")
        check("gradient runs #3d5af1 (top-left) → #5b4be8 (bottom-right)",
              abs(tl.r - 0x3d / 255.0) < 0.06 && abs(br.r - 0x5b / 255.0) < 0.06 && tl.r < br.r && tl.g > br.g, "\(tl) \(br)")
        if let tiny = AppIcon.bitmap(px: 16) {
            let c = rgba(tiny, 8, 8), side = rgba(tiny, 3, 8)
            check("16 px: centre bar still lighter than the tile", c.g > side.g + 0.2, "\(c) \(side)")
        } else { check("16 px renders", false) }
        do {
            let set = try AppIcon.writeIconset(into: scratch)
            let files = (try? FileManager.default.contentsOfDirectory(atPath: set)) ?? []
            check("writeIconset writes all 10 PNGs", Set(files) == Set(names), "\(files)")
        } catch { check("writeIconset", false, "\(error)") }
    }

    private func devices() {
        print("mic picker filter (synthetic list)")
        func dev(_ name: String, _ uid: String, _ t: UInt32) -> InputDevice {
            InputDevice(id: 0, uid: uid, name: name, isDefault: false, transport: t)
        }
        let list = [dev("MacBook Pro Microphone", "BuiltInMicrophoneDevice", kAudioDeviceTransportTypeBuiltIn),
                    dev("Poly Blackwire 3320 Series", "AppleUSBAudioEngine:Poly", kAudioDeviceTransportTypeUSB),
                    dev("AirPods Pro", "AA-BB:input", kAudioDeviceTransportTypeBluetooth),
                    dev("LE headset", "le", kAudioDeviceTransportTypeBluetoothLE),
                    dev("Microsoft Teams Audio", "MSLoopbackDriverDevice_UID", kAudioDeviceTransportTypeVirtual),
                    dev("Aggregate Device", "agg", kAudioDeviceTransportTypeAggregate),
                    dev("CADefaultDeviceAggregate", "auto", kAudioDeviceTransportTypeAutoAggregate),
                    dev("Odd driver", "odd", 0)]
        let shown = AudioDevices.pickable(list).map(\.uid)
        check("built-in, USB, Bluetooth, Bluetooth LE kept",
              ["BuiltInMicrophoneDevice", "AppleUSBAudioEngine:Poly", "AA-BB:input", "le"].allSatisfy(shown.contains), "\(shown)")
        check("Microsoft Teams Audio (virtual) hidden", !shown.contains("MSLoopbackDriverDevice_UID"))
        check("aggregate and auto-aggregate hidden", !shown.contains("agg") && !shown.contains("auto"))
        check("unknown transport kept (never hide a real mic)", shown.contains("odd"))
        check("order preserved", shown == ["BuiltInMicrophoneDevice", "AppleUSBAudioEngine:Poly", "AA-BB:input", "le", "odd"], "\(shown)")
        check("configured virtual device stays visible",
              AudioDevices.pickable(list, keepUID: "MSLoopbackDriverDevice_UID").contains { $0.uid == "MSLoopbackDriverDevice_UID" })
        check("transport names for the log",
              AudioDevices.transportName(kAudioDeviceTransportTypeVirtual) == "virtual"
              && AudioDevices.transportName(kAudioDeviceTransportTypeUSB) == "usb"
              && AudioDevices.transportName(0x7468756e) == "'thun'" && AudioDevices.transportName(0x01) == "0x1")
    }

    private func accessWatch() {
        print("Accessibility watch")
        var w = AccessWatch()
        check("untrusted → poll, no restart", w.observe(ax: false, postEvent: false) == .init(poll: true, offerRestart: false))
        check("still untrusted → keep polling", w.observe(ax: false, postEvent: false).poll && !w.needsRestart)
        check("flip to trusted without post-event → offer restart once",
              w.observe(ax: true, postEvent: false) == .init(poll: true, offerRestart: true) && w.needsRestart)
        check("next reading: no second alert, item stays",
              w.observe(ax: true, postEvent: false) == .init(poll: true, offerRestart: false) && w.needsRestart)
        check("post-event arrives live → stop polling, item hidden",
              w.observe(ax: true, postEvent: true) == .init(poll: false, offerRestart: false) && !w.needsRestart)
        var granted = AccessWatch()
        check("trusted at launch with post-event → no poll", granted.observe(ax: true, postEvent: true) == .init(poll: false, offerRestart: false))
        var launch = AccessWatch()
        check("trusted at launch, post-event denied → no restart loop",
              launch.observe(ax: true, postEvent: false) == .init(poll: false, offerRestart: false) && !launch.needsRestart)
        var flip = AccessWatch()
        _ = flip.observe(ax: false, postEvent: false)
        check("flip to trusted with post-event → done, no restart",
              flip.observe(ax: true, postEvent: true) == .init(poll: false, offerRestart: false) && !flip.needsRestart)
        check("restart copy", AccessWatch.restartTitle == "Restart Whisper Dictate to finish"
              && AccessWatch.restartBody == "macOS applies the Accessibility permission after a restart.")
    }
}

/// Minimal blocking HTTP/1.1 server on 127.0.0.1:<ephemeral> (BSD sockets, one request per connection).
final class FakeServer {
    struct Request { var head = ""; var body = Data() }
    private var fd: Int32 = -1
    private(set) var port: UInt16 = 0
    private let lock = NSLock()
    private var _reply: (Int, String) = (200, "{}")
    private var _last = Request()
    var reply: (Int, String) { get { lock.lock(); defer { lock.unlock() }; return _reply } set { lock.lock(); _reply = newValue; lock.unlock() } }
    var lastRequest: Request { lock.lock(); defer { lock.unlock() }; return _last }

    init?() {
        fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return nil }
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        addr.sin_port = 0
        let bound = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
        guard bound == 0, listen(fd, 8) == 0 else { Darwin.close(fd); return nil }
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafeMutablePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(fd, $0, &len) } }
        port = UInt16(bigEndian: addr.sin_port)
        let listener = fd
        Thread.detachNewThread { [weak self] in
            while true {
                let c = accept(listener, nil, nil)
                if c < 0 { return }
                self?.serve(c)
                Darwin.close(c)
            }
        }
    }

    private func serve(_ c: Int32) {
        var buf = Data()
        var chunk = [UInt8](repeating: 0, count: 65536)
        var need: Int? = nil
        var headEnd = 0
        while true {
            let n = read(c, &chunk, chunk.count)
            if n <= 0 { break }
            buf.append(contentsOf: chunk[0..<n])
            if need == nil, let r = buf.range(of: Data("\r\n\r\n".utf8)) {
                headEnd = r.upperBound
                let head = String(decoding: buf[..<r.lowerBound], as: UTF8.self)
                let cl = head.split(separator: "\r\n").first { $0.lowercased().hasPrefix("content-length:") }
                need = headEnd + (Int(cl?.split(separator: ":")[1].trimmingCharacters(in: .whitespaces) ?? "0") ?? 0)
            }
            if let need, buf.count >= need { break }
        }
        let req = Request(head: String(decoding: buf[..<max(0, headEnd - 4)], as: UTF8.self), body: buf.count > headEnd ? buf.subdata(in: headEnd..<buf.count) : Data())
        let (code, json) = reply
        lock.lock(); _last = req; lock.unlock()
        let body = Data(json.utf8)
        let resp = "HTTP/1.1 \(code) X\r\nContent-Type: application/json\r\nContent-Length: \(body.count)\r\nConnection: close\r\n\r\n"
        var out = Data(resp.utf8); out.append(body)
        _ = out.withUnsafeBytes { write(c, $0.baseAddress, out.count) }
    }

    func close() {
        if fd >= 0 { shutdown(fd, SHUT_RDWR); Darwin.close(fd); fd = -1 }
    }
}
