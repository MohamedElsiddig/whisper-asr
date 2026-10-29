// Real-device fix (owner's Mac, -10868 kAudioUnitErr_FormatNotSupported at the tap): the tap is installed with
// `format: nil` and the converter is built from the format the buffers actually carry (LazyResampler). No
// engine, no microphone: buffers are made by hand.
import AVFoundation
@testable import DictateDevices
import Foundation
import Testing

@Suite("capture format")
struct CaptureFormatTests {
    final class Lines: @unchecked Sendable {
        private let lock = NSLock(); private var items: [String] = []
        func add(_ s: String) { lock.withLock { items.append(s) } }
        var all: [String] { lock.withLock { items } }
    }

    func tone(_ rate: Double, channels: AVAudioChannelCount, seconds: Double = 0.1) -> AVAudioPCMBuffer {
        let fmt = AVAudioFormat(standardFormatWithSampleRate: rate, channels: channels)!
        let n = AVAudioFrameCount(rate * seconds)
        let buf = AVAudioPCMBuffer(pcmFormat: fmt, frameCapacity: n)!
        buf.frameLength = n
        for c in 0..<Int(channels) {
            for i in 0..<Int(n) { buf.floatChannelData![c][i] = 0.5 * sinf(Float(i) * 2 * .pi * 440 / Float(rate)) }
        }
        return buf
    }

    @Test func builtFromTheFirstBufferAndReusedForTheSameFormat() throws {
        let lines = Lines()
        let r = LazyResampler(log: lines.add)
        #expect(r.format == nil)
        let first = try #require(r.convert(tone(48_000, channels: 1)))
        let second = try #require(r.convert(tone(48_000, channels: 1)))
        // 100 ms at 48 kHz → 1600 samples at 16 kHz; the converter keeps ~11 ms of latency, so count the pair.
        #expect(abs(first.count + second.count - 3200) <= 256, "got \(first.count) + \(second.count)")
        #expect(r.format?.sampleRate == 48_000)
        #expect(lines.all == ["recorder: input 48000 Hz × 1 → 16 kHz mono s16"], "built once: \(lines.all)")
    }

    @Test func aFormatChangeRebuildsTheConverter() throws {
        let lines = Lines()
        let r = LazyResampler(log: lines.add)
        _ = try #require(r.convert(tone(48_000, channels: 1)))
        let out = try #require(r.convert(tone(44_100, channels: 2)))
        #expect(!out.isEmpty && r.format?.sampleRate == 44_100 && r.format?.channelCount == 2)
        #expect(lines.all.last == "recorder: input 44100 Hz × 2 → 16 kHz mono s16")
    }

    @Test func theTapFramesForTheHardwareRateStayInRange() {
        for sr in [44_100.0, 48_000, 96_000] {
            let ms = Double(EngineCapture.tapFrames(sr)) / sr
            #expect(ms >= 0.1 && ms <= 0.4)
        }
    }
}
