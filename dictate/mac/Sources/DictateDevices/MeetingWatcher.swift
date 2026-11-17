// Whisper Dictate (macOS) — P5 S4: which processes use the microphone right now (Core Audio process objects; no
// TCC permission, never reads audio). The state machine (DictateCore/Meeting.swift) decides what that means.
import CoreAudio
import DictateCore
import Foundation

@MainActor public protocol MicUseSource: AnyObject {
    func users() -> [MicUser]
}

/// The real source: API spellings from dictate/mac/spike/tap/TapSpike.swift. Own process is skipped.
@MainActor public final class CoreAudioMicUsers: MicUseSource {
    /// shortcut: poll every 2 s (the owner's cap on wake-ups), no property listener; add a listener if prompts feel late.
    public static let pollSeconds = 2.0

    public init() {}

    private func addr(_ s: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: s, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    }

    private func get<T>(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector, _ zero: T) -> T? {
        var a = addr(sel), v = zero, n = UInt32(MemoryLayout<T>.size)
        let st = withUnsafeMutableBytes(of: &v) { AudioObjectGetPropertyData(obj, &a, 0, nil, &n, $0.baseAddress!) }
        return st == noErr ? v : nil
    }

    public func users() -> [MicUser] {
        var a = addr(kAudioHardwarePropertyProcessObjectList), n: UInt32 = 0
        let sys = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(sys, &a, 0, nil, &n) == noErr else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(n) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(sys, &a, 0, nil, &n, &ids) == noErr else { return [] }
        let me = getpid()
        return ids.compactMap { p in
            guard let pid: pid_t = get(p, kAudioProcessPropertyPID, pid_t(0)), pid != me,
                  let b: Unmanaged<CFString> = get(p, kAudioProcessPropertyBundleID, nil as Unmanaged<CFString>?) ?? nil
            else { return nil }
            let input = (get(p, kAudioProcessPropertyIsRunningInput, UInt32(0)) ?? 0) != 0
            let output = (get(p, kAudioProcessPropertyIsRunningOutput, UInt32(0)) ?? 0) != 0
            guard input || output else { return nil }
            return MicUser(bundleID: b.takeRetainedValue() as String, pid: pid, input: input, output: output)
        }
    }
}
