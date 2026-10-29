// CoreAudio input-device listing (no TCC prompt) and AVAudioEngine capture → 16 kHz mono s16.
// Starting the engine is what triggers the Microphone prompt; listing devices does not.
import AVFoundation
import CoreAudio
import Foundation

struct InputDevice {
    let id: AudioDeviceID; let uid: String; let name: String; let isDefault: Bool
    var transport: UInt32 = 0
}

enum AudioDevices {
    private static func address(_ sel: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: sel, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    }

    private static func string(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector) -> String {
        var addr = address(sel)
        var cf: Unmanaged<CFString>? = nil
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        let st = withUnsafeMutablePointer(to: &cf) { AudioObjectGetPropertyData(obj, &addr, 0, nil, &size, $0) }
        guard st == noErr, let s = cf?.takeRetainedValue() else { return "" }
        return s as String
    }

    static func defaultInputID() -> AudioDeviceID {
        var addr = address(kAudioHardwarePropertyDefaultInputDevice)
        var id = AudioDeviceID(0)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        _ = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &id)
        return id
    }

    static func inputs() -> [InputDevice] {
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices, mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        let sys = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(sys, &addr, 0, nil, &size) == noErr else { return [] }
        var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(sys, &addr, 0, nil, &size, &ids) == noErr else { return [] }
        let def = defaultInputID()
        return ids.compactMap { id in
            var a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreamConfiguration,
                                               mScope: kAudioDevicePropertyScopeInput, mElement: kAudioObjectPropertyElementMain)
            var sz: UInt32 = 0
            guard AudioObjectGetPropertyDataSize(id, &a, 0, nil, &sz) == noErr, sz > 0 else { return nil }
            let raw = UnsafeMutableRawPointer.allocate(byteCount: Int(sz), alignment: 16)
            defer { raw.deallocate() }
            guard AudioObjectGetPropertyData(id, &a, 0, nil, &sz, raw) == noErr else { return nil }
            let list = UnsafeMutableAudioBufferListPointer(raw.assumingMemoryBound(to: AudioBufferList.self))
            let channels = list.reduce(0) { $0 + Int($1.mNumberChannels) }
            guard channels > 0 else { return nil }
            return InputDevice(id: id, uid: string(id, kAudioDevicePropertyDeviceUID),
                               name: string(id, kAudioObjectPropertyName), isDefault: id == def,
                               transport: transportType(id))
        }
    }

    static func transportType(_ id: AudioDeviceID) -> UInt32 {
        var addr = address(kAudioDevicePropertyTransportType)
        var t: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &t) == noErr ? t : 0
    }

    /// Software inputs the picker hides: loopback/virtual drivers (e.g. "Microsoft Teams Audio") and aggregates.
    /// Built-in, USB, Bluetooth (and other hardware) stay. Unknown (0) stays — never hide a real mic by accident.
    static let hiddenTransports: Set<UInt32> = [kAudioDeviceTransportTypeVirtual, kAudioDeviceTransportTypeAggregate,
                                                kAudioDeviceTransportTypeAutoAggregate]

    /// The picker list. The configured device (`keepUID`) always stays, so a chosen virtual input stays visible.
    static func pickable(_ all: [InputDevice], keepUID: String = "") -> [InputDevice] {
        all.filter { !hiddenTransports.contains($0.transport) || (!keepUID.isEmpty && $0.uid == keepUID) }
    }

    static func transportName(_ t: UInt32) -> String {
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
}

final class Recorder {
    private let engine = AVAudioEngine()
    private let lock = NSLock()
    private var samples: [Int16] = []
    private(set) var isRunning = false
    /// Called on the audio thread with the RMS of each converted chunk (feeds SilenceTracker).
    var onLevel: (Double) -> Void = { _ in }

    /// Start capture. `deviceUID` empty = system default; an unknown UID falls back to the default.
    func start(deviceUID: String) throws {
        lock.lock(); samples.removeAll(keepingCapacity: true); lock.unlock()
        let input = engine.inputNode
        if !deviceUID.isEmpty, let dev = AudioDevices.inputs().first(where: { $0.uid == deviceUID }), let unit = input.audioUnit {
            var id = dev.id
            let st = AudioUnitSetProperty(unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0,
                                          &id, UInt32(MemoryLayout<AudioDeviceID>.size))
            DictateLog.write("recorder: select device \(dev.name) status=\(st)")
        }
        let inFormat = input.outputFormat(forBus: 0)
        guard inFormat.sampleRate > 0, inFormat.channelCount > 0 else {
            throw ConfigError(description: "the microphone has no usable format (\(inFormat))")
        }
        guard let outFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: Double(WAV.sampleRate),
                                            channels: 1, interleaved: true),
              let converter = AVAudioConverter(from: inFormat, to: outFormat) else {
            throw ConfigError(description: "cannot convert \(inFormat) to 16 kHz mono")
        }
        DictateLog.write("recorder: input \(Int(inFormat.sampleRate)) Hz × \(inFormat.channelCount) → 16 kHz mono s16")
        input.installTap(onBus: 0, bufferSize: 4096, format: inFormat) { [weak self] buffer, _ in
            guard let self else { return }
            let cap = AVAudioFrameCount(Double(buffer.frameLength) * Double(WAV.sampleRate) / inFormat.sampleRate) + 64
            guard let out = AVAudioPCMBuffer(pcmFormat: outFormat, frameCapacity: cap) else { return }
            var fed = false
            var err: NSError?
            converter.convert(to: out, error: &err) { _, status in
                if fed { status.pointee = .noDataNow; return nil }
                fed = true; status.pointee = .haveData; return buffer
            }
            guard err == nil, let ch = out.int16ChannelData else { return }
            let chunk = UnsafeBufferPointer(start: ch[0], count: Int(out.frameLength))
            self.lock.lock(); self.samples.append(contentsOf: chunk); self.lock.unlock()
            self.onLevel(WAV.rms(chunk))
        }
        engine.prepare()
        do { try engine.start() } catch {
            input.removeTap(onBus: 0)
            throw error
        }
        isRunning = true
    }

    /// Stop and return the take as a WAV (in memory).
    func stop() -> (wav: Data, seconds: Double) {
        if isRunning {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
            isRunning = false
        }
        lock.lock(); let s = samples; lock.unlock()
        return (WAV.encode(samples: s), Double(s.count) / Double(WAV.sampleRate))
    }
}
