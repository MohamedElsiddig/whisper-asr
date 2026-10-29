// Whisper Dictate (macOS) — CoreAudio input devices (ported from the owner-tested spike): listing never
// triggers a TCC prompt (only starting capture does). The picker hides virtual/aggregate inputs (e.g. "Microsoft
// Teams Audio"); MIC_DEVICE (a CoreAudio UID, empty = system default) falls back to the default when unplugged.
import CoreAudio
import Foundation

public struct InputDevice: Equatable, Sendable {
    public let id: AudioDeviceID
    public let uid: String
    public let name: String
    public let isDefault: Bool
    public let transport: UInt32

    public init(id: AudioDeviceID, uid: String, name: String, isDefault: Bool, transport: UInt32 = 0) {
        self.id = id
        self.uid = uid
        self.name = name
        self.isDefault = isDefault
        self.transport = transport
    }
}

/// What the recorder records from for one take (S3 shows `.fallback` as a pill message).
public enum DeviceChoice: Equatable, Sendable {
    /// MIC_DEVICE empty: the system default input (nil when there is none).
    case systemDefault(InputDevice?)
    /// MIC_DEVICE found.
    case picked(InputDevice)
    /// MIC_DEVICE is not connected (or could not be selected): the system default instead.
    case fallback(missingUID: String, to: InputDevice?)

    /// The device to select, nil = no input at all.
    public var device: InputDevice? {
        switch self {
        case let .systemDefault(d): return d
        case let .picked(d): return d
        case let .fallback(_, d): return d
        }
    }

    public var logDescription: String {
        switch self {
        case let .systemDefault(d): return "system default (\(d?.name ?? "none"))"
        case let .picked(d): return "\(d.name)"
        case let .fallback(uid, d): return "MIC_DEVICE \(uid) is not connected — system default (\(d?.name ?? "none"))"
        }
    }
}

/// The device list, injectable (tests use a fixed list; nothing touches CoreAudio).
public protocol AudioDeviceSource: Sendable {
    func inputs() -> [InputDevice]
}

public enum AudioDevices {
    /// Software inputs the picker hides: loopback/virtual drivers and aggregates. Built-in, USB, Bluetooth (and
    /// other hardware) stay. Unknown (0) stays — never hide a real mic by accident.
    public static let hiddenTransports: Set<UInt32> = [kAudioDeviceTransportTypeVirtual, kAudioDeviceTransportTypeAggregate,
                                                       kAudioDeviceTransportTypeAutoAggregate]

    /// The picker list. The configured device (`keepUID`) always stays, so a chosen virtual input stays visible.
    public static func pickable(_ all: [InputDevice], keepUID: String = "") -> [InputDevice] {
        all.filter { !hiddenTransports.contains($0.transport) || (!keepUID.isEmpty && $0.uid == keepUID) }
    }

    /// MIC_DEVICE → the device for this take. A configured virtual input is honoured (the owner picked it).
    public static func select(uid: String, in all: [InputDevice]) -> DeviceChoice {
        let def = all.first(where: \.isDefault)
        if uid.isEmpty { return .systemDefault(def) }
        if let d = all.first(where: { $0.uid == uid }) { return .picked(d) }
        return .fallback(missingUID: uid, to: def)
    }

    public static func transportName(_ t: UInt32) -> String {
        switch t {
        case kAudioDeviceTransportTypeBuiltIn: return "built-in"
        case kAudioDeviceTransportTypeUSB: return "usb"
        case kAudioDeviceTransportTypeBluetooth: return "bluetooth"
        case kAudioDeviceTransportTypeBluetoothLE: return "bluetooth-le"
        case kAudioDeviceTransportTypeVirtual: return "virtual"
        case kAudioDeviceTransportTypeAggregate: return "aggregate"
        case kAudioDeviceTransportTypeAutoAggregate: return "auto-aggregate"
        case 0: return "unknown"
        default:
            let bytes = [24, 16, 8, 0].map { UInt8((t >> UInt32($0)) & 0xff) }
            let printable = bytes.allSatisfy { (0x20...0x7e).contains($0) }
            return printable ? "'" + String(decoding: bytes, as: UTF8.self) + "'" : "0x" + String(t, radix: 16)
        }
    }

    /// One line per device for the log / `--list-devices` (name, transport, shown or hidden).
    public static func describe(_ all: [InputDevice], keepUID: String = "") -> String {
        let shown = Set(pickable(all, keepUID: keepUID).map(\.uid))
        return all.map { d in
            "\(d.name) [\(transportName(d.transport))]\(d.isDefault ? " default" : "")\(shown.contains(d.uid) ? "" : " HIDDEN")"
        }.joined(separator: ", ")
    }
}

/// The real list from the HAL (no TCC prompt).
public struct SystemAudioDevices: AudioDeviceSource {
    public init() {}

    static func address(_ sel: AudioObjectPropertySelector,
                        scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: sel, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    }

    static func string(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector) -> String {
        var addr = address(sel)
        var cf: Unmanaged<CFString>? = nil
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        let st = withUnsafeMutablePointer(to: &cf) { AudioObjectGetPropertyData(obj, &addr, 0, nil, &size, $0) }
        guard st == noErr, let s = cf?.takeRetainedValue() else { return "" }
        return s as String
    }

    public static func defaultInputID() -> AudioDeviceID {
        var addr = address(kAudioHardwarePropertyDefaultInputDevice)
        var id = AudioDeviceID(0)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        let st = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &id)
        return st == noErr ? id : 0
    }

    static func inputChannels(_ id: AudioDeviceID) -> Int {
        var a = address(kAudioDevicePropertyStreamConfiguration, scope: kAudioDevicePropertyScopeInput)
        var sz: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(id, &a, 0, nil, &sz) == noErr, sz > 0 else { return 0 }
        let raw = UnsafeMutableRawPointer.allocate(byteCount: Int(sz), alignment: 16)
        defer { raw.deallocate() }
        guard AudioObjectGetPropertyData(id, &a, 0, nil, &sz, raw) == noErr else { return 0 }
        let list = UnsafeMutableAudioBufferListPointer(raw.assumingMemoryBound(to: AudioBufferList.self))
        return list.reduce(0) { $0 + Int($1.mNumberChannels) }
    }

    static func transportType(_ id: AudioDeviceID) -> UInt32 {
        var addr = address(kAudioDevicePropertyTransportType)
        var t: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &t) == noErr ? t : 0
    }

    public func inputs() -> [InputDevice] {
        var addr = Self.address(kAudioHardwarePropertyDevices)
        var size: UInt32 = 0
        let sys = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(sys, &addr, 0, nil, &size) == noErr else { return [] }
        var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(sys, &addr, 0, nil, &size, &ids) == noErr else { return [] }
        let def = Self.defaultInputID()
        return ids.compactMap { id in
            guard Self.inputChannels(id) > 0 else { return nil }
            return InputDevice(id: id, uid: Self.string(id, kAudioDevicePropertyDeviceUID),
                               name: Self.string(id, kAudioObjectPropertyName), isDefault: id == def,
                               transport: Self.transportType(id))
        }
    }
}

/// Hot-plug: calls `onChange` on the main actor when the device list or the default input changes
/// (S3 refreshes the picker; the next take re-selects, falling back to the default when MIC_DEVICE is gone).
@MainActor public final class AudioDeviceWatcher {
    public var onChange: (@MainActor () -> Void)? = nil
    private var installed: [(AudioObjectPropertyAddress, AudioObjectPropertyListenerBlock)] = []

    public init() {}

    public func start() {
        guard installed.isEmpty else { return }
        for sel in [kAudioHardwarePropertyDevices, kAudioHardwarePropertyDefaultInputDevice] {
            var addr = SystemAudioDevices.address(sel)
            let block: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
                MainActor.assumeIsolated { self?.onChange?() }
            }
            if AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &addr, DispatchQueue.main, block) == noErr {
                installed.append((addr, block))
            }
        }
    }

    public func stop() {
        for (a, block) in installed {
            var addr = a
            AudioObjectRemovePropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &addr, DispatchQueue.main, block)
        }
        installed.removeAll()
    }
}
