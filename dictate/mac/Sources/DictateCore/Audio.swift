// Whisper Dictate (macOS) — WAV writer, level meter and the RMS silence auto-stop
// (dictate_core.py `rms_from_samples`, `bar_height`, `heights_from_samples`, `SilenceTracker`).
import Foundation

public enum WAV {
    public static let sampleRate = 16_000
    /// Below this a take is "too short" (dictate_core.py MIN_WAV_BYTES, 0.1 s of 16 kHz s16 incl. header).
    public static let minBytes = 3200

    /// The 44-byte RIFF header of 16-bit PCM (`channels` 1 = mono, 2 = the call's L You / R Others).
    public static func header(dataBytes: UInt32, channels: Int = 1, sampleRate: Int = sampleRate) -> Data {
        var d = Data(capacity: 44)
        func u32(_ v: UInt32) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        func u16(_ v: UInt16) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        d.append(contentsOf: Array("RIFF".utf8)); u32(36 &+ dataBytes)
        d.append(contentsOf: Array("WAVE".utf8))
        d.append(contentsOf: Array("fmt ".utf8)); u32(16)
        u16(1)                              // PCM
        u16(UInt16(channels))
        u32(UInt32(sampleRate))
        u32(UInt32(sampleRate * 2 * channels))   // byte rate
        u16(UInt16(2 * channels))           // block align
        u16(16)                             // bits per sample
        d.append(contentsOf: Array("data".utf8)); u32(dataBytes)
        return d
    }

    /// 16-bit PCM mono WAV: 44-byte RIFF header + little-endian samples.
    public static func encode(samples: [Int16], sampleRate: Int = sampleRate) -> Data {
        var d = header(dataBytes: UInt32(samples.count * 2), sampleRate: sampleRate)
        d.reserveCapacity(44 + samples.count * 2)
        if Int16(1).littleEndian == 1 {
            samples.withUnsafeBufferPointer { d.append(UnsafeBufferPointer(start: $0.baseAddress, count: $0.count)) }
        } else {
            for s in samples { withUnsafeBytes(of: s.littleEndian) { d.append(contentsOf: $0) } }
        }
        return d
    }

    /// Seconds of audio in a WAV produced by `encode` (0 for anything shorter than the header).
    public static func duration(of wav: Data, sampleRate: Int = sampleRate) -> Double {
        wav.count <= 44 ? 0 : Double((wav.count - 44) / 2) / Double(sampleRate)
    }

    /// 0..1 RMS of 16-bit samples (0 when empty).
    public static func rms<C: Collection>(_ samples: C) -> Double where C.Element == Int16 {
        guard !samples.isEmpty else { return 0 }
        var sum = 0.0
        for s in samples { let f = Double(s); sum += f * f }
        return (sum / Double(samples.count)).squareRoot() / 32768.0
    }
}

/// The pill's five level bars (6…22 px), same gain and rounding as Linux.
public enum LevelMeter {
    public static let minBar = 6
    public static let maxBar = 22
    static let gain = 6.0

    public static func barHeight(_ rms: Double) -> Int {
        let v = min(1.0, max(0.0, rms) * gain)
        // Python's round() is round-half-to-even.
        return minBar + Int((Double(maxBar - minBar) * v).rounded(.toNearestOrEven))
    }

    public static func heights(_ samples: [Int16], bars: Int = 5) -> [Int] {
        guard !samples.isEmpty else { return Array(repeating: minBar, count: bars) }
        let chunk = max(1, samples.count / bars)
        return (0..<bars).map { i in
            let lo = min(i * chunk, samples.count), hi = min((i + 1) * chunk, samples.count)
            return barHeight(WAV.rms(samples[lo..<hi]))
        }
    }
}

/// Stops a take once speech has been heard and then `seconds` of levels below `threshold` follow.
/// Never fires before speech (a silent room or muted mic must not end a take). The caller owns the clock.
public struct SilenceTracker: Sendable, Equatable {
    public let threshold: Double
    public let seconds: Double
    public private(set) var speechStarted = false
    public private(set) var fired = false
    private var quietSince: Double? = nil

    public init(threshold: Double = 0.01, seconds: Double = 2.5) {
        self.threshold = threshold
        self.seconds = seconds
    }

    public mutating func reset() { speechStarted = false; fired = false; quietSince = nil }

    /// How long the take has been quiet (capped at `seconds`), or nil while not counting — the pill's `quiet 1.2 s`.
    public func quietElapsed(now: Double) -> Double? {
        guard let q = quietSince else { return nil }
        return max(0, min(now - q, seconds))
    }

    /// Feed one level; true the first time the take has been quiet long enough.
    public mutating func update(now: Double, rms: Double) -> Bool {
        if fired || seconds <= 0 { return false }
        if rms >= threshold { speechStarted = true; quietSince = nil; return false }
        if !speechStarted { return false }
        guard let q = quietSince else { quietSince = now; return false }
        if now - q < seconds { return false }
        fired = true
        return true
    }
}
