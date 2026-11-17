// P5 S4a spike: Core Audio process-tap APIs. Detection runs; capture path is compiled+linked only
// (never executed: creating a tap / starting IO can raise a TCC prompt). Build:
//   swiftc -swift-version 6 -target arm64-apple-macos27.0 -framework CoreAudio -framework AudioToolbox TapSpike.swift
import CoreAudio
import Foundation

func addr(_ s: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: s, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
}

func get<T>(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector, _ zero: T) -> T? {
    var a = addr(sel), v = zero, n = UInt32(MemoryLayout<T>.size)
    let st = withUnsafeMutableBytes(of: &v) { AudioObjectGetPropertyData(obj, &a, 0, nil, &n, $0.baseAddress!) }
    return st == noErr ? v : nil
}

func processObjects() -> [AudioObjectID] {
    var a = addr(kAudioHardwarePropertyProcessObjectList), n: UInt32 = 0
    let sys = AudioObjectID(kAudioObjectSystemObject)
    guard AudioObjectGetPropertyDataSize(sys, &a, 0, nil, &n) == noErr else { return [] }
    var ids = [AudioObjectID](repeating: 0, count: Int(n) / MemoryLayout<AudioObjectID>.size)
    guard AudioObjectGetPropertyData(sys, &a, 0, nil, &n, &ids) == noErr else { return [] }
    return ids
}

/// Bundle ids of processes whose input (mic) is running. No TCC needed.
func micUsers() -> [String] {
    processObjects().compactMap { p in
        guard (get(p, kAudioProcessPropertyIsRunningInput, UInt32(0)) ?? 0) != 0,
              let b: Unmanaged<CFString> = get(p, kAudioProcessPropertyBundleID, nil as Unmanaged<CFString>?) ?? nil
        else { return nil }
        return b.takeRetainedValue() as String
    }
}

func objectID(forPID pid: pid_t) -> AudioObjectID? {
    var a = addr(kAudioHardwarePropertyTranslatePIDToProcessObject), p = pid, out = AudioObjectID(0)
    var n = UInt32(MemoryLayout<AudioObjectID>.size)
    let s = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &a,
                                       UInt32(MemoryLayout<pid_t>.size), &p, &n, &out)
    return s == noErr && out != kAudioObjectUnknown ? out : nil
}

// Capture path: compiled, NOT called by main. Returns (tap, aggregate, ioProc) to the caller to stop/destroy.
func startTap(pids: [pid_t], inputUID: String, queue: DispatchQueue) throws
    -> (tap: AudioObjectID, agg: AudioObjectID, io: AudioDeviceIOProcID) {
    // NS_REFINED_FOR_SWIFT: the ObjC init is exposed as __init...; this is the spelling that compiles.
    let ids = pids.compactMap(objectID(forPID:)).map { NSNumber(value: $0) }
    let desc = CATapDescription(__stereoMixdownOfProcesses: ids)
    desc.uuid = UUID()
    desc.isPrivate = true
    desc.muteBehavior = .unmuted
    var tap = AudioObjectID(0)
    var st = AudioHardwareCreateProcessTap(desc, &tap)
    guard st == noErr else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(st)) }

    let dict: [String: Any] = [
        kAudioAggregateDeviceNameKey: "WhisperDictateTap",
        kAudioAggregateDeviceUIDKey: UUID().uuidString,
        kAudioAggregateDeviceMainSubDeviceKey: inputUID,
        kAudioAggregateDeviceIsPrivateKey: true,
        kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: inputUID]],
        kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: desc.uuid.uuidString,
                                           kAudioSubTapDriftCompensationKey: true]],
    ]
    var agg = AudioObjectID(0)
    st = AudioHardwareCreateAggregateDevice(dict as CFDictionary, &agg)
    guard st == noErr else { _ = AudioHardwareDestroyProcessTap(tap); throw NSError(domain: NSOSStatusErrorDomain, code: Int(st)) }

    var io: AudioDeviceIOProcID?
    // The block runs on the IO thread: touch only Sendable/locked state in the real code.
    st = AudioDeviceCreateIOProcIDWithBlock(&io, agg, queue) { _, inData, _, _, _ in
        _ = inData.pointee.mNumberBuffers // real code: copy mBuffers[0] into a ring buffer
    }
    guard st == noErr, let io else {
        _ = AudioHardwareDestroyAggregateDevice(agg); _ = AudioHardwareDestroyProcessTap(tap)
        throw NSError(domain: NSOSStatusErrorDomain, code: Int(st))
    }
    // AudioDeviceStart(agg, io) is where the TCC prompt appears: deliberately not called here.
    return (tap, agg, io)
}

func stopTap(_ t: (tap: AudioObjectID, agg: AudioObjectID, io: AudioDeviceIOProcID)) {
    _ = AudioDeviceDestroyIOProcID(t.agg, t.io)
    _ = AudioHardwareDestroyAggregateDevice(t.agg)
    _ = AudioHardwareDestroyProcessTap(t.tap)
}

// Detection demo. The listener block fires on the given queue; its body only prints.
let q = DispatchQueue(label: "tap.spike")
var la = addr(kAudioHardwarePropertyProcessObjectList)
let st = AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &la, q) { _, _ in
    print("process list changed; mic users:", micUsers())
}
print("listener status:", st)
let all = processObjects()
print("audio processes:", all.count)
print("mic users (bundle ids):", micUsers())
_ = startTap // referenced so the capture path is type-checked and linked, never run
