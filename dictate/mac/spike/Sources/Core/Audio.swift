// Whisper Dictate (macOS spike) — WAV writer and the RMS silence auto-stop (Linux SilenceTracker port).
import Foundation

enum WAV {
    static let sampleRate = 16_000

    /// 16-bit PCM mono WAV: 44-byte RIFF header + little-endian samples.
    static func encode(samples: [Int16], sampleRate: Int = sampleRate) -> Data {
        var d = Data(capacity: 44 + samples.count * 2)
        func u32(_ v: UInt32) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        func u16(_ v: UInt16) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        let dataBytes = UInt32(samples.count * 2)
        d.append(contentsOf: Array("RIFF".utf8)); u32(36 + dataBytes)
        d.append(contentsOf: Array("WAVE".utf8))
        d.append(contentsOf: Array("fmt ".utf8)); u32(16)
        u16(1)                              // PCM
        u16(1)                              // mono
        u32(UInt32(sampleRate))
        u32(UInt32(sampleRate * 2))         // byte rate
        u16(2)                              // block align
        u16(16)                             // bits per sample
        d.append(contentsOf: Array("data".utf8)); u32(dataBytes)
        samples.withUnsafeBufferPointer { buf in
            for s in buf { withUnsafeBytes(of: s.littleEndian) { d.append(contentsOf: $0) } }
        }
        return d
    }

    /// 0..1 RMS of 16-bit samples (0 when empty) — same formula as rms_from_samples.
    static func rms<C: Collection>(_ samples: C) -> Double where C.Element == Int16 {
        guard !samples.isEmpty else { return 0 }
        var sum = 0.0
        for s in samples { let f = Double(s); sum += f * f }
        return (sum / Double(samples.count)).squareRoot() / 32768.0
    }
}

/// Stops a take once speech has been heard and then `seconds` of levels below `threshold` follow.
/// Never fires before speech (a silent room or muted mic must not end a take). Caller owns the clock.
struct SilenceTracker {
    let threshold: Double
    let seconds: Double
    private(set) var speechStarted = false
    private(set) var fired = false
    private var quietSince: Double? = nil

    init(threshold: Double = 0.01, seconds: Double = 2.5) {
        self.threshold = threshold
        self.seconds = seconds
    }

    mutating func reset() { speechStarted = false; fired = false; quietSince = nil }

    func quietElapsed(now: Double) -> Double? {
        guard let q = quietSince else { return nil }
        return max(0, min(now - q, seconds))
    }

    /// Feed one level; true the first time the take has been quiet long enough.
    mutating func update(now: Double, rms: Double) -> Bool {
        if fired || seconds <= 0 { return false }
        if rms >= threshold { speechStarted = true; quietSince = nil; return false }
        if !speechStarted { return false }
        guard let q = quietSince else { quietSince = now; return false }
        if now - q < seconds { return false }
        fired = true
        return true
    }
}
