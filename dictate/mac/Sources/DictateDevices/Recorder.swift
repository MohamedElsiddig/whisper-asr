// Whisper Dictate (macOS) — the microphone (TakeRecorder). AVAudioEngine input tap → AVAudioConverter to
// 16 kHz mono s16 → WAV in memory (ported from the owner-tested spike). Levels go to TakeCoordinator.level on
// the main actor (silence auto-stop + pill bars); a ~100 ms tick drives the MAX_SECONDS limit even when the
// device stops delivering. Microphone permission is checked first and never prompted from here: denied or not
// yet asked throws `.microphoneDenied` (S3's first-run sheet asks); any engine/device failure `.recorderFailed`.
import AVFoundation
import CoreAudio
import DictateCore
import Foundation

/// Delivers 16 kHz mono s16 chunks from one input device. The real one is `EngineCapture`; tests feed samples.
@MainActor public protocol AudioCapture: AnyObject {
    /// `deviceID` 0 = whatever the engine opens by default. `onSamples`/`onInterrupted` may run on any thread.
    func start(deviceID: AudioDeviceID, onSamples: @escaping @Sendable ([Int16]) -> Void,
               onInterrupted: @escaping @Sendable (String) -> Void) throws(DictateError)
    func stop()
}

/// Any input format → 16 kHz mono s16. One instance per take; used only on the audio thread after setup.
public final class Resampler: @unchecked Sendable {
    public let input: AVAudioFormat
    public let output: AVAudioFormat
    private let converter: AVAudioConverter

    public init(from input: AVAudioFormat) throws(DictateError) {
        guard input.sampleRate > 0, input.channelCount > 0 else {
            throw .recorderFailed(detail: "the microphone has no usable format (\(input))")
        }
        guard let out = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: Double(WAV.sampleRate),
                                      channels: 1, interleaved: true),
              let conv = AVAudioConverter(from: input, to: out) else {
            throw .recorderFailed(detail: "cannot convert \(Int(input.sampleRate)) Hz × \(input.channelCount) to 16 kHz mono")
        }
        // Mix every channel into the mono take (the default map keeps only channel 1: a multichannel interface
        // with the mic on input 2 would record silence).
        if input.channelCount > 1 { conv.downmix = true }
        self.input = input
        output = out
        converter = conv
    }

    /// Convert one tap buffer; nil on a converter error. Keeps the converter's state between calls (no clicks).
    public func convert(_ buffer: AVAudioPCMBuffer) -> [Int16]? {
        let cap = AVAudioFrameCount(Double(buffer.frameLength) * output.sampleRate / input.sampleRate) + 64
        guard let out = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: cap) else { return nil }
        let fed = Flag()
        var err: NSError?
        let status = converter.convert(to: out, error: &err) { _, st in
            if fed.value { st.pointee = .noDataNow; return nil }
            fed.value = true
            st.pointee = .haveData
            return buffer
        }
        guard status != .error, err == nil, let ch = out.int16ChannelData else { return nil }
        return Array(UnsafeBufferPointer(start: ch[0], count: Int(out.frameLength)))
    }

    private final class Flag: @unchecked Sendable { var value = false }
}

/// AVAudioEngine capture. A fresh engine per take, so a device picked for the last take or a hot-plug never
/// leaves a stale format behind.
@MainActor public final class EngineCapture: AudioCapture {
    private var engine: AVAudioEngine? = nil
    private var observer: (any NSObjectProtocol)? = nil
    private let log: @Sendable (String) -> Void

    public init(log: @escaping @Sendable (String) -> Void = { _ in }) { self.log = log }

    public func start(deviceID: AudioDeviceID, onSamples: @escaping @Sendable ([Int16]) -> Void,
                      onInterrupted: @escaping @Sendable (String) -> Void) throws(DictateError) {
        stop()
        let engine = AVAudioEngine()
        let input = engine.inputNode
        // The system default is what the engine opens anyway: select a device only when it is another one (the
        // owner-tested spike never touches CurrentDevice for the default).
        let systemDefault = SystemAudioDevices.defaultInputID()
        if deviceID != 0 && deviceID != systemDefault {
            // macOS 27: the unit is lent for the closure only (`audioUnit` is deprecated in favour of this).
            let st: OSStatus? = input.withAudioUnit { (unit: borrowing AudioUnit?) -> OSStatus? in
                guard let unit = copy unit else { return nil }
                var id = deviceID
                return AudioUnitSetProperty(unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0,
                                            &id, UInt32(MemoryLayout<AudioDeviceID>.size))
            }
            guard let st else { throw .recorderFailed(detail: "the input has no audio unit") }
            guard st == noErr else { throw .recorderFailed(detail: "cannot select the microphone (OSStatus \(st))") }
            log("recorder: selected device \(deviceID) (system default \(systemDefault))")
        }
        // The hardware side of the input node is the device's real format; the node's output side can be stale
        // right after a device switch, and tapping with a format that no longer matches fails with -10868
        // (kAudioUnitErr_FormatNotSupported, seen on the owner's Mac). So: check the hardware format, tap with
        // `format: nil` (the node's own current format), and build the converter from the first buffer.
        let hw = input.inputFormat(forBus: 0)
        let node = input.outputFormat(forBus: 0)
        log("recorder: hardware \(Int(hw.sampleRate)) Hz × \(hw.channelCount), node \(Int(node.sampleRate)) Hz × \(node.channelCount)")
        guard hw.sampleRate > 0, hw.channelCount > 0,
              let standard = AVAudioFormat(standardFormatWithSampleRate: hw.sampleRate, channels: hw.channelCount) else {
            throw .recorderFailed(detail: "the microphone has no usable format (\(Int(hw.sampleRate)) Hz × \(hw.channelCount))")
        }
        _ = try Resampler(from: standard)                // the conversion to 16 kHz mono is possible
        let frames = Self.tapFrames(hw.sampleRate)
        let block = Self.tap(LazyResampler(log: log), onSamples)
        do {
            // macOS 27 deprecates installTap(onBus:bufferSize:format:block:) for the variant with an NSError**
            // out-parameter. It is NS_REFINED_FOR_SWIFT with no Swift overlay in the 27.0 SDK, and because the error
            // is not the last parameter the importer exposes it as `__installTap(…, error: (), block:) throws`.
            // That is the only non-deprecated spelling today; switch to the overlay name once the SDK ships one.
            // Its buffer must be 100–400 ms (tapFrames).
            try input.__installTap(onBus: 0, bufferSize: frames, format: nil, error: (), block: block)
        } catch {
            // Fallback: the pre-27 call the spike runs on the owner's Mac (a deprecation warning beats a dead mic).
            log("recorder: the macOS 27 tap failed (\(error.localizedDescription)) — using the classic installTap")
            input.installTap(onBus: 0, bufferSize: frames, format: nil, block: block)
        }
        engine.prepare()
        // Watch for a configuration change BEFORE starting (review W1): a Bluetooth headset switching to its call
        // profile right as the engine starts must reach the recorder, which restarts the capture.
        let obs = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine,
                                                         queue: nil) { _ in onInterrupted("the input device changed or was unplugged") }
        do {
            try engine.start()
        } catch {
            NotificationCenter.default.removeObserver(obs)
            input.removeTap(onBus: 0)
            throw .recorderFailed(detail: error.localizedDescription)
        }
        observer = obs
        self.engine = engine
    }

    public func stop() {
        if let observer { NotificationCenter.default.removeObserver(observer) }
        observer = nil
        guard let engine else { return }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        self.engine = nil
    }

    /// The tap's buffer: its supported range is 100–400 ms, so at least ceil(100 ms) of frames, 4096 when that
    /// still fits (the pre-27 size), never more than floor(400 ms). A rate we cannot read keeps 4096.
    nonisolated static func tapFrames(_ sampleRate: Double) -> AVAudioFrameCount {
        guard sampleRate.isFinite, sampleRate > 0 else { return 4096 }
        let low = (sampleRate * 0.1).rounded(.up), high = (sampleRate * 0.4).rounded(.down)
        return AVAudioFrameCount(min(max(4096, low), high))
    }

    /// Built outside the main actor: the tap runs on the audio thread (a main-actor closure would trap there).
    nonisolated static func tap(_ r: LazyResampler, _ out: @escaping @Sendable ([Int16]) -> Void) -> AVAudioNodeTapBlock {
        { buffer, _ in
            if let s = r.convert(buffer), !s.isEmpty { out(s) }
        }
    }
}

/// A Resampler built from the format the tap actually delivers (first buffer; rebuilt if it ever changes).
public final class LazyResampler: @unchecked Sendable {
    private let lock = NSLock()
    private var current: Resampler? = nil
    private var failed: AVAudioFormat? = nil
    private let log: @Sendable (String) -> Void

    public init(log: @escaping @Sendable (String) -> Void = { _ in }) { self.log = log }

    /// The format the converter was built for (nil before the first buffer).
    public var format: AVAudioFormat? { lock.withLock { current?.input } }

    public func convert(_ buffer: AVAudioPCMBuffer) -> [Int16]? {
        let fmt = buffer.format
        let r = lock.withLock { () -> Resampler? in
            if let c = current, c.input == fmt { return c }
            if failed == fmt { return nil }
            do {
                let made = try Resampler(from: fmt)
                current = made
                log("recorder: input \(Int(fmt.sampleRate)) Hz × \(fmt.channelCount) → 16 kHz mono s16")
                return made
            } catch {
                failed = fmt
                log("recorder: cannot convert the tap's \(Int(fmt.sampleRate)) Hz × \(fmt.channelCount): \((error as? DictateError)?.message ?? "\(error)")")
                return nil
            }
        }
        return r?.convert(buffer)
    }
}

/// The samples of the current take, appended from the audio thread. Chunks of an older take are dropped.
final class SampleBuffer: @unchecked Sendable {
    private let lock = NSLock()
    private var samples: [Int16] = []
    private var generation = 0

    func reset(_ gen: Int) { lock.withLock { generation = gen; samples.removeAll(keepingCapacity: true) } }

    func append(_ chunk: [Int16], gen: Int) -> Bool {
        lock.withLock {
            guard gen == generation else { return false }
            samples.append(contentsOf: chunk)
            return true
        }
    }

    func drain() -> [Int16] { lock.withLock { defer { samples = []; generation = -1 }; return samples } }

    /// P8.1 item 5: a COPY of the samples from `since` on (the buffer is untouched); nil once take `gen` ended.
    func copy(since: Int, gen: Int) -> (offset: Int, samples: [Int16])? {
        lock.withLock {
            guard gen == generation else { return nil }
            let from = min(max(0, since), samples.count)
            return (from, Array(samples[from...]))
        }
    }

    var generationNow: Int { lock.withLock { generation } }
}

/// The running take's samples for the streaming preview (any thread; a copy; nil after the take's stop or cancel).
struct TakeSampleReader: PreviewSampleSource {
    let buffer: SampleBuffer
    let gen: Int
    func samples(since offset: Int) -> (offset: Int, samples: [Int16])? { buffer.copy(since: offset, gen: gen) }
}

@MainActor public final class AudioRecorder: TakeRecorder {
    /// Receives levels and ticks (set after the coordinator is built).
    public weak var take: TakeCoordinator? = nil
    /// Every level (RMS 0…1), for the pill's bars.
    public var onLevel: (@MainActor (Double) -> Void)? = nil
    /// Microphone not asked yet: S3 shows the first-run sheet / asks (the recorder never prompts).
    public var onMicrophoneUndetermined: (@MainActor () -> Void)? = nil
    /// The input changed mid-take and the capture could NOT be restarted (no input left, or it kept failing): the
    /// session ends the take with what it has. A change the recorder recovers from is `onRestarted` instead.
    public var onInterrupted: (@MainActor (String) -> Void)? = nil
    /// The input changed mid-take (a headset switching profile, a device unplugged) and the capture was restarted
    /// on the same device or the system default; the samples recorded so far are kept.
    public var onRestarted: (@MainActor (String) -> Void)? = nil
    /// Restarts allowed per take before a change ends it (a device that keeps flapping).
    public static let maxRestarts = 3
    public private(set) var restarts = 0
    /// How the last take chose its device (S3: "<MIC_DEVICE> is unplugged — using the system default").
    public private(set) var lastChoice: DeviceChoice? = nil
    /// Why the last take fell back, when it did (S3 words the pill from it).
    public private(set) var lastFallback: FallbackReason? = nil

    public enum FallbackReason: Equatable, Sendable {
        /// MIC_DEVICE is not in the device list.
        case notConnected
        /// MIC_DEVICE is connected but did not start (detail = the engine's error).
        case failedToStart(device: String, detail: String)
    }
    public private(set) var isRunning = false
    public let tickInterval: Double

    private let capture: any AudioCapture
    private let devices: any AudioDeviceSource
    private let permissions: any PermissionProbe
    private let log: @Sendable (String) -> Void
    private let buffer = SampleBuffer()
    private var timer: (any DispatchSourceTimer)? = nil
    private var generation = 0
    /// MIC_DEVICE of the running take (a restart picks the same device again, or the default).
    private var currentUID = ""

    public init(capture: (any AudioCapture)? = nil, devices: any AudioDeviceSource = SystemAudioDevices(),
                permissions: any PermissionProbe = SystemPermissionProbe(), tickInterval: Double = 0.1,
                log: @escaping @Sendable (String) -> Void = { _ in }) {
        self.capture = capture ?? EngineCapture(log: log)
        self.devices = devices
        self.permissions = permissions
        self.tickInterval = tickInterval
        self.log = log
    }

    public func start(deviceUID: String) throws(DictateError) {
        switch permissions.microphone() {
        case .granted: break
        case .denied:
            log("recorder: microphone permission is off")
            throw .microphoneDenied
        case .notDetermined:
            log("recorder: microphone permission not asked yet — not recording")
            onMicrophoneUndetermined?()
            throw .microphoneDenied
        }
        if isRunning { halt() }
        generation += 1
        let gen = generation
        buffer.reset(gen)
        let all = devices.inputs()
        var choice = AudioDevices.select(uid: deviceUID, in: all)
        lastChoice = nil
        lastFallback = nil
        restarts = 0
        currentUID = deviceUID
        if case .fallback = choice { lastFallback = .notConnected }
        guard let device = choice.device else {
            log("recorder: no input device (\(all.count) listed)")
            throw .recorderFailed(detail: "no microphone found")
        }
        do {
            try begin(device, gen)
        } catch {
            guard case .picked = choice, let def = all.first(where: \.isDefault), def.id != device.id else { throw error }
            log("recorder: \(device.name) failed to start (\(error.message)) — trying the system default")
            choice = .fallback(missingUID: deviceUID, to: def)
            lastFallback = .failedToStart(device: device.name, detail: error.message)
            try begin(def, gen)
        }
        lastChoice = choice
        if case let .failedToStart(name, _)? = lastFallback {
            log("recorder: recording from the system default (\(choice.device?.name ?? "none")) — \(name) failed to start")
        } else {
            log("recorder: recording from \(choice.logDescription)")
        }
        isRunning = true
        startTimer()
    }

    public func stop() -> RecordedAudio {
        halt()
        let samples = buffer.drain()
        return RecordedAudio(wav: WAV.encode(samples: samples), seconds: Double(samples.count) / Double(WAV.sampleRate))
    }

    public func cancel() {
        halt()
        _ = buffer.drain()
    }

    /// P8.1 item 5 (contract "Mac task" 1): the samples recorded since `offset`, as a copy — the take's buffer, its
    /// WAV and the upload are untouched. Empty once the take ended. Safe from any thread through `previewSource()`.
    public func samples(since offset: Int) -> (offset: Int, samples: [Int16]) {
        buffer.copy(since: offset, gen: buffer.generationNow) ?? (offset, [])
    }

    public func previewSource() -> (any PreviewSampleSource)? {
        guard isRunning else { return nil }
        return TakeSampleReader(buffer: buffer, gen: buffer.generationNow)
    }

    // MARK: internals

    /// Every capture start gets a new epoch (review round 2): one device change can post several configuration
    /// notifications (a Bluetooth profile switch does), and the ones still queued from the capture that was just
    /// replaced must not restart the fresh one — they would also use up the restart budget.
    private var captureEpoch = 0

    private func begin(_ device: InputDevice, _ gen: Int) throws(DictateError) {
        captureEpoch += 1
        try capture.start(deviceID: device.id, onSamples: Self.sampleSink(buffer, gen, self),
                          onInterrupted: Self.interruptSink(gen, captureEpoch, self))
    }

    private func halt() {
        timer?.cancel()
        timer = nil
        if isRunning { capture.stop() }
        isRunning = false
        generation += 1                   // late chunks and levels of this take are dropped
    }

    private func startTimer() {
        let t = DispatchSource.makeTimerSource(queue: .main)
        t.schedule(deadline: .now() + tickInterval, repeating: tickInterval)
        t.setEventHandler { [weak self] in MainActor.assumeIsolated { self?.take?.tick() } }
        t.resume()
        timer = t
    }

    fileprivate func level(_ rms: Double, gen: Int) {
        guard gen == generation, isRunning else { return }
        onLevel?(rms)
        take?.level(rms)
    }

    fileprivate func interrupted(_ why: String, gen: Int, epoch: Int) {
        guard gen == generation, isRunning else { return }
        guard epoch == captureEpoch else {
            log("recorder: \(why) — from the capture already replaced; ignored")
            return
        }
        if restart(why, gen) { return }
        log("recorder: \(why) — no input to go on with; the take keeps what was recorded")
        onInterrupted?(why)
    }

    /// Review W1: a configuration change stops the engine; start a fresh capture on MIC_DEVICE (or the system
    /// default when it is gone) into the same buffer, so the take goes on. False = nothing could be restarted.
    private func restart(_ why: String, _ gen: Int) -> Bool {
        guard restarts < Self.maxRestarts else {
            log("recorder: \(why) — \(restarts) restarts already this take, ending it")
            capture.stop()
            return false
        }
        restarts += 1
        capture.stop()
        let all = devices.inputs()
        let choice = AudioDevices.select(uid: currentUID, in: all)
        var candidates: [InputDevice] = []
        if let d = choice.device { candidates.append(d) }
        let def = all.first(where: \.isDefault)
        if let def, !candidates.contains(where: { $0.id == def.id }) { candidates.append(def) }
        var failed: (name: String, detail: String)? = nil
        for device in candidates {
            do {
                try begin(device, gen)
                // The pill words the notice from these (QA bug 1): name the device actually recording now.
                if device.id == choice.device?.id {
                    lastChoice = choice
                    // Back on the saved mic (replugged, or it starts this time): no fallback any more (round 3).
                    if case .fallback = choice { lastFallback = .notConnected } else { lastFallback = nil }
                } else {
                    // MIC_DEVICE is listed but did not start: the default took over.
                    lastChoice = .fallback(missingUID: currentUID, to: device)
                    if let failed { lastFallback = .failedToStart(device: failed.name, detail: failed.detail) }
                    else { lastFallback = .notConnected }
                }
                log("recorder: \(why) — restarted on \(device.name), keeping what was recorded")
                onRestarted?(why)
                return true
            } catch {
                log("recorder: restart on \(device.name) failed (\(error.message))")
                if failed == nil { failed = (device.name, error.message) }
            }
        }
        return false
    }

    /// Built outside the main actor (runs on the audio thread): store, then hop to main with the level.
    nonisolated static func sampleSink(_ buffer: SampleBuffer, _ gen: Int, _ owner: AudioRecorder) -> @Sendable ([Int16]) -> Void {
        { [weak owner] chunk in
            guard buffer.append(chunk, gen: gen) else { return }
            let rms = WAV.rms(chunk)
            DispatchQueue.main.async { MainActor.assumeIsolated { owner?.level(rms, gen: gen) } }
        }
    }

    nonisolated static func interruptSink(_ gen: Int, _ epoch: Int, _ owner: AudioRecorder) -> @Sendable (String) -> Void {
        { [weak owner] why in
            DispatchQueue.main.async { MainActor.assumeIsolated { owner?.interrupted(why, gen: gen, epoch: epoch) } }
        }
    }
}
