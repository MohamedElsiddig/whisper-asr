// `--record-test <seconds>`: the real microphone through the app's own recorder (AudioRecorder → EngineCapture),
// for checking a device on the owner's Mac. Records MIC_DEVICE (or the system default), writes the 16 kHz mono
// WAV to a temp file and reports duration, RMS and peak on stdout and in dictate.log (`open -a` hides stdout).
// No network, no hot key, no pasteboard, no window; never prompts — a Microphone permission that is off or not
// yet asked is reported instead. Exit 0 = recorded, 1 = the recorder failed, 3 = no Microphone permission.
import DictateCore
import DictateDevices
import Foundation

@MainActor enum RecordTest {
    static func run(seconds: Double) async -> Int32 {
        let logger = DeviceLogger()
        func report(_ fields: [String: Any]) {
            let d = (try? JSONSerialization.data(withJSONObject: fields, options: [.sortedKeys])) ?? Data()
            let line = String(decoding: d, as: UTF8.self)
            print(line)
            logger("record-test: \(line)")
        }
        let config: DictateConfig
        do { config = try DictateConfig.load() } catch {
            logger("record-test: dictate.conf not loaded (\(error.description)) — using the system default microphone")
            config = DictateConfig()
        }
        let probe = SystemPermissionProbe()
        let mic = probe.microphone()
        guard mic == .granted else {
            report(["ok": false, "error": "microphone permission is \(mic.rawValue) (launch the bundle with open -a, and allow it)",
                    "pid": Int(getpid())])
            return 3
        }
        let recorder = AudioRecorder(devices: SystemAudioDevices(), permissions: probe, log: logger.closure)
        logger("record-test: \(String(format: "%.1f", seconds)) s from \(config.micDevice.isEmpty ? "the system default" : "MIC_DEVICE \(config.micDevice)")")
        do {
            try recorder.start(deviceUID: config.micDevice)
        } catch {
            report(["ok": false, "error": error.message, "outcome": error.outcome])
            return 1
        }
        try? await Task.sleep(nanoseconds: UInt64(seconds * 1e9))
        let audio = recorder.stop()
        let samples = audio.wav.count > 44
            ? audio.wav.dropFirst(44).withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) } : []
        let path = NSTemporaryDirectory() + "whisper-dictate-record-test-\(getpid()).wav"
        do { try audio.wav.write(to: URL(fileURLWithPath: path)) } catch {
            report(["ok": false, "error": "cannot write \(path): \(error.localizedDescription)"])
            return 1
        }
        let peak = samples.map { abs(Int($0)) }.max() ?? 0
        report(["ok": !samples.isEmpty, "seconds": (audio.seconds * 100).rounded() / 100,
                "rms": (WAV.rms(samples) * 10_000).rounded() / 10_000, "peak": peak,
                "device": recorder.lastChoice?.logDescription ?? "?", "wav": path])
        return samples.isEmpty ? 1 : 0
    }
}
