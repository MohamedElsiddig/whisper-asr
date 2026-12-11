// Whisper Dictate (macOS) — P5 S4: call capture (mic + the meeting app's audio into stereo WAV parts): a private
// aggregate device (the mic as sub-device + a private, unmuted process tap with drift compensation), one IOProc, a
// locked ring, and a writer queue that resamples to 16 kHz and writes `CallPartsWriter` parts. API spellings:
// dictate/mac/spike/tap/TapSpike.swift. Starting the device is what raises the System Audio Recording prompt:
// tests use FakeCallCapture, never this class.
import AVFoundation
import CoreAudio
import DictateCore
import Foundation

/// Which audio goes to the R (Others) channel: the processes whose bundle id starts with any prefix, or everything.
public enum CallTap: Equatable, Sendable {
    case app(prefixes: [String])
    case all
}

@MainActor public protocol CallCapture: AnyObject {
    /// dBFS of You (L) and Others (R), about 10 times a second; may run on any thread.
    var onLevels: (@Sendable (_ you: Float, _ others: Float) -> Void)? { get set }
    /// Writes `part-NNN.wav` into `dir`. `micUID` empty = the system default input.
    func start(dir: String, micUID: String, tap: CallTap) throws(DictateError)
    /// The writer hit a disk error and stopped writing; fired once, from the main actor. What exists stays on disk.
    var onFailure: (@MainActor () -> Void)? { get set }
    func stop()
    func addMark()
}

/// The realtime side's hand-off: the IOProc writes mono Float frames (You, Others) under a lock, the writer queue
/// drains them. Preallocated; a full ring drops the oldest frames and counts them.
/// shortcut: an NSLock, not a lock-free ring; the drain is a short memcpy every 100 ms, upgrade if glitches show up.
final class CallRing: @unchecked Sendable {
    private let lock = NSLock()
    private let cap: Int
    private let mic: UnsafeMutablePointer<Float>
    private let others: UnsafeMutablePointer<Float>
    private var head = 0, count = 0
    private(set) var dropped = 0

    init(capacity: Int) {
        cap = capacity
        mic = .allocate(capacity: capacity)
        others = .allocate(capacity: capacity)
        scratchYou = .allocate(capacity: capacity)
        scratchOthers = .allocate(capacity: capacity)
    }
    deinit { mic.deallocate(); others.deallocate(); scratchYou.deallocate(); scratchOthers.deallocate() }

    /// The aggregate's input: `micChannels` channels of the sub-device first, then the tap's; each side is averaged to mono.
    func write(_ list: UnsafeMutableAudioBufferListPointer, micChannels: Int, tapChannels: Int) {
        guard let first = list.first, first.mNumberChannels > 0 else { return }
        let frames = Int(first.mDataByteSize) / (MemoryLayout<Float>.size * Int(first.mNumberChannels))
        guard frames > 0, frames <= cap else { return }
        lock.lock(); defer { lock.unlock() }
        let over = count + frames - cap
        if over > 0 { head = (head + over) % cap; count -= over; dropped += over }
        let start = (head + count) % cap
        for f in 0..<frames { mic[(start + f) % cap] = 0; others[(start + f) % cap] = 0 }
        // shortcut: a multichannel mic is averaged to mono (a mic on one channel of several reads quieter), upgrade if a pro interface shows up.
        var ch = 0
        for b in list {
            guard let raw = b.mData else { ch += Int(b.mNumberChannels); continue }
            let n = Int(b.mNumberChannels), data = raw.assumingMemoryBound(to: Float.self)
            let have = min(frames, Int(b.mDataByteSize) / (MemoryLayout<Float>.size * max(n, 1)))
            for k in 0..<n {
                let isMic = ch + k < micChannels
                let dst = isMic ? mic : others, scale = 1 / Float(isMic ? micChannels : tapChannels)
                for f in 0..<have { dst[(start + f) % cap] += data[f * n + k] * scale }
            }
            ch += n
        }
        count += frames
    }

    // Writer-side scratch, preallocated: the lock is held only for a copy, never for an allocation. Writer queue only.
    private let scratchYou: UnsafeMutablePointer<Float>, scratchOthers: UnsafeMutablePointer<Float>

    func drain() -> (you: [Float], others: [Float]) {
        lock.lock()
        let n = count
        for i in 0..<n { scratchYou[i] = mic[(head + i) % cap]; scratchOthers[i] = others[(head + i) % cap] }
        head = 0; count = 0
        lock.unlock()
        return (Array(UnsafeBufferPointer(start: scratchYou, count: n)), Array(UnsafeBufferPointer(start: scratchOthers, count: n)))
    }
}

/// The writer queue's half: Float frames → 16 kHz s16 (the dictation `Resampler`) → stereo parts; levels in dBFS.
/// Used only on its queue.
final class CallSink: @unchecked Sendable {
    private let writer: CallPartsWriter
    private let you: Resampler, others: Resampler
    private var youPending: [Int16] = [], othersPending: [Int16] = []
    private let format: AVAudioFormat
    private let levels: (@Sendable (Float, Float) -> Void)?
    private let log: @Sendable (String) -> Void
    private var failed = false
    private let onFailure: @Sendable () -> Void

    init(writer: CallPartsWriter, rate: Double, levels: (@Sendable (Float, Float) -> Void)?,
         log: @escaping @Sendable (String) -> Void, onFailure: @escaping @Sendable () -> Void = {}) throws(DictateError) {
        guard let f = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: rate, channels: 1, interleaved: false) else {
            throw .recorderFailed(detail: "no usable call audio format at \(Int(rate)) Hz")
        }
        format = f
        you = try Resampler(from: f)
        others = try Resampler(from: f)
        self.writer = writer; self.levels = levels; self.log = log; self.onFailure = onFailure
    }

    private func convert(_ r: Resampler, _ x: [Float]) -> [Int16] {
        guard !x.isEmpty, let buf = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(x.count)),
              let dst = buf.floatChannelData?[0] else { return [] }
        x.withUnsafeBufferPointer { dst.update(from: $0.baseAddress!, count: x.count) }
        buf.frameLength = AVAudioFrameCount(x.count)
        return r.convert(buf) ?? []
    }

    static func dB(_ s: [Int16]) -> Float {
        guard !s.isEmpty else { return -120 }
        let ms = s.reduce(0.0) { $0 + Double($1) * Double($1) } / Double(s.count)
        return max(-120, Float(10 * log10(max(ms, 1e-12) / (32768 * 32768))))
    }

    func write(_ chunk: (you: [Float], others: [Float])) {
        guard !failed else { return }
        let y = convert(you, chunk.you), o = convert(others, chunk.others)
        youPending += y; othersPending += o
        let n = min(youPending.count, othersPending.count)
        guard n > 0 else { return }
        let ys = Array(youPending.prefix(n)), os = Array(othersPending.prefix(n))
        youPending.removeFirst(n); othersPending.removeFirst(n)
        do { try writer.append(you: ys, others: os) } catch {
            failed = true            // the parts written so far stay on disk; the controller ends the call and uploads them
            log("call: \(error.message); recording stopped writing")
            onFailure()
            return
        }
        levels?(Self.dB(ys), Self.dB(os))
    }

    func finish() {
        do { try writer.close() } catch { log("call: \(error.message)") }
    }
}

@MainActor public final class CoreAudioCallCapture: CallCapture {
    public var onLevels: (@Sendable (Float, Float) -> Void)? = nil
    public var onFailure: (@MainActor () -> Void)? = nil

    private struct Run {
        var tap: AudioObjectID, agg: AudioObjectID, io: AudioDeviceIOProcID?
        var timer: DispatchSourceTimer?
        var ring: CallRing
        var sink: CallSink
        var dir: String
        var started: Double
    }
    private var run: Run? = nil
    private let queue = DispatchQueue(label: "whisper-dictate.call-writer", qos: .userInitiated)
    private let ioQueue = DispatchQueue(label: "whisper-dictate.call-io", qos: .userInteractive)
    private let log: @Sendable (String) -> Void

    public init(log: @escaping @Sendable (String) -> Void = { _ in }) { self.log = log }

    private static func addr(_ s: AudioObjectPropertySelector) -> AudioObjectPropertyAddress { SystemAudioDevices.address(s) }

    private static func get<T>(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector, _ zero: T) -> T? {
        var a = addr(sel), v = zero, n = UInt32(MemoryLayout<T>.size)
        let st = withUnsafeMutableBytes(of: &v) { AudioObjectGetPropertyData(obj, &a, 0, nil, &n, $0.baseAddress!) }
        return st == noErr ? v : nil
    }

    /// Core Audio process objects: every process that has talked to audio, with its bundle id.
    private static func processes() -> [(object: AudioObjectID, bundleID: String)] {
        var a = addr(kAudioHardwarePropertyProcessObjectList), n: UInt32 = 0
        let sys = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(sys, &a, 0, nil, &n) == noErr else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(n) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(sys, &a, 0, nil, &n, &ids) == noErr else { return [] }
        return ids.compactMap { p in
            guard let b: Unmanaged<CFString> = get(p, kAudioProcessPropertyBundleID, nil as Unmanaged<CFString>?) ?? nil else { return nil }
            return (p, b.takeRetainedValue() as String)
        }
    }

    private static func ownProcessObject() -> AudioObjectID? {
        var a = addr(kAudioHardwarePropertyTranslatePIDToProcessObject), pid = getpid(), out = AudioObjectID(0)
        var n = UInt32(MemoryLayout<AudioObjectID>.size)
        let st = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &a, UInt32(MemoryLayout<pid_t>.size), &pid, &n, &out)
        return st == noErr && out != kAudioObjectUnknown ? out : nil
    }

    private static func description(_ tap: CallTap) throws(DictateError) -> CATapDescription {
        let d: CATapDescription
        switch tap {
        case let .app(prefixes):
            let objs = processes().filter { p in prefixes.contains { MeetingApps.hasPrefix(p.bundleID, $0) } }.map { NSNumber(value: $0.object) }
            guard !objs.isEmpty else { throw .recorderFailed(detail: "the call app is not using audio yet") }
            d = CATapDescription(__stereoMixdownOfProcesses: objs)
        case .all:
            d = CATapDescription(__stereoGlobalTapButExcludeProcesses: ownProcessObject().map { [NSNumber(value: $0)] } ?? [])
        }
        d.uuid = UUID()
        d.isPrivate = true
        d.muteBehavior = .unmuted
        return d
    }

    public func start(dir: String, micUID: String, tap: CallTap) throws(DictateError) {
        stop()
        var mic = micUID
        if mic.isEmpty { mic = SystemAudioDevices.string(SystemAudioDevices.defaultInputID(), kAudioDevicePropertyDeviceUID) }
        guard !mic.isEmpty else { throw .microphoneDenied }
        let desc = try Self.description(tap)
        var tapID = AudioObjectID(0)
        var st = AudioHardwareCreateProcessTap(desc, &tapID)
        guard st == noErr else { throw .recorderFailed(detail: "cannot tap the call audio (\(st))") }
        let dict: [String: Any] = [
            kAudioAggregateDeviceNameKey: "WhisperDictateCall",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: mic,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: mic]],
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: desc.uuid.uuidString, kAudioSubTapDriftCompensationKey: true]],
        ]
        var agg = AudioObjectID(0)
        st = AudioHardwareCreateAggregateDevice(dict as CFDictionary, &agg)
        guard st == noErr else {
            _ = AudioHardwareDestroyProcessTap(tapID)
            throw .recorderFailed(detail: "cannot open the microphone with the call audio (\(st))")
        }
        var io: AudioDeviceIOProcID? = nil
        func undo() {
            if let io { _ = AudioDeviceDestroyIOProcID(agg, io) }
            _ = AudioHardwareDestroyAggregateDevice(agg)
            _ = AudioHardwareDestroyProcessTap(tapID)
        }
        // shortcut: no device / sample-rate change listener, upgrade if Bluetooth headsets switch mid-call.
        // The aggregate's input is the mic's channels, then the tap's (stereo mixdown); its rate is the mic's.
        let tapChannels = max(1, Int(Self.get(tapID, kAudioTapPropertyFormat, AudioStreamBasicDescription())?.mChannelsPerFrame ?? 2))
        let micChannels = SystemAudioDevices.inputChannels(agg) - tapChannels
        let rate = Self.get(agg, kAudioDevicePropertyNominalSampleRate, Float64(0)) ?? 0
        guard micChannels > 0, rate > 0 else {
            undo(); throw .recorderFailed(detail: "the microphone has no input channels for the call")
        }
        let ring = CallRing(capacity: Int(rate) * 4)
        let sink: CallSink
        do {
            sink = try CallSink(writer: try CallPartsWriter(dir: dir, app: Self.appID(tap)), rate: rate, levels: onLevels, log: log,
                          onFailure: { [weak self] in Task { @MainActor in self?.onFailure?() } })
        } catch { undo(); throw error }
        st = AudioDeviceCreateIOProcIDWithBlock(&io, agg, ioQueue, Self.ioBlock(ring, micChannels: micChannels, tapChannels: tapChannels))
        guard st == noErr, io != nil else { undo(); throw .recorderFailed(detail: "cannot read the call audio (\(st))") }
        // This start is where macOS asks for System Audio Recording.
        st = AudioDeviceStart(agg, io)
        guard st == noErr else { undo(); throw .recorderFailed(detail: "cannot start the call capture (\(st)); is System Audio Recording allowed?") }
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + 0.1, repeating: 0.1)
        timer.setEventHandler(handler: Self.drainHandler(ring, sink))
        timer.resume()
        run = Run(tap: tapID, agg: agg, io: io, timer: timer, ring: ring, sink: sink, dir: dir, started: ProcessInfo.processInfo.systemUptime)
        log("call: capturing \(Int(rate)) Hz, mic \(micChannels) ch + tap \(tapChannels) ch")
    }

    // These run on the Core Audio IO thread and the writer queue. Built outside the @MainActor class context so
    // Swift does not mark them main-actor isolated: an isolated closure traps on its first call off the main thread.
    nonisolated private static func ioBlock(_ ring: CallRing, micChannels: Int, tapChannels: Int) -> AudioDeviceIOBlock {
        { _, inData, _, _, _ in
            ring.write(UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: inData)),
                       micChannels: micChannels, tapChannels: tapChannels)
        }
    }

    nonisolated private static func finishHandler(_ ring: CallRing, _ sink: CallSink, _ log: @escaping @Sendable (String) -> Void) -> @Sendable () -> Void {
        {
            sink.write(ring.drain())
            sink.finish()
            if ring.dropped > 0 { log("call: dropped \(ring.dropped) frames (the writer fell behind)") }
        }
    }

    nonisolated private static func drainHandler(_ ring: CallRing, _ sink: CallSink) -> @Sendable () -> Void {
        { sink.write(ring.drain()) }
    }

    private static func appID(_ tap: CallTap) -> String? {
        if case let .app(prefixes) = tap { return prefixes.lazy.compactMap { MeetingApps.match(bundleID: $0)?.id }.first }
        return nil
    }

    /// IOProc, aggregate device, tap, in that order; then the last frames are written and the part closed.
    public func stop() {
        guard let r = run else { return }
        run = nil
        if let io = r.io {
            _ = AudioDeviceStop(r.agg, io)
            _ = AudioDeviceDestroyIOProcID(r.agg, io)
        }
        _ = AudioHardwareDestroyAggregateDevice(r.agg)
        _ = AudioHardwareDestroyProcessTap(r.tap)
        r.timer?.cancel()
        let log = self.log, ring = r.ring, sink = r.sink
        queue.sync(execute: Self.finishHandler(ring, sink, log))
    }

    /// A mark at the call's elapsed time; written to `call.json` on the writer queue.
    public func addMark() {
        guard let r = run else { return }
        let t = ProcessInfo.processInfo.systemUptime - r.started, dir = r.dir, log = self.log
        queue.async {
            do throws(DictateError) { try CallStore.update(dir) { $0.marks.append(.init(t: t)) } } catch { log("call: \(error.message)") }
        }
    }
}
