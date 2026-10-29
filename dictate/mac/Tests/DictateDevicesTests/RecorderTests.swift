// AudioRecorder with a fake capture: permission gate, device choice, generations, interruptions.
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@Suite("recorder (fake capture)", .serialized)
@MainActor
struct RecorderTests {
    func make(_ probe: FakeProbe = FakeProbe()) -> (AudioRecorder, FakeCapture) {
        let c = FakeCapture()
        return (AudioRecorder(capture: c, devices: FakeDevices.standard, permissions: probe, tickInterval: 0.01), c)
    }

    @Test func cancelDiscardsAndStopsTheCapture() async throws {
        let (r, c) = make()
        try r.start(deviceUID: "")
        await c.feed(speech(4000))
        r.cancel()
        #expect(!r.isRunning && c.stops == 1 && !c.running)
        try r.start(deviceUID: "")
        #expect(r.stop().wav.count == 44, "the cancelled samples are gone")
    }

    @Test func startWhileRunningRestartsCleanly() async throws {
        let (r, c) = make()
        try r.start(deviceUID: "")
        await c.feed(speech(4000))
        try r.start(deviceUID: "AppleUSBAudioEngine:Yeti:1")
        await c.feed(speech(1600))
        #expect(c.stops == 1 && c.startedWith == [10, 11])
        #expect(r.stop().wav.count == 44 + 3200)
    }

    @Test func interruptionIsReportedOnlyForTheRunningTake() async throws {
        let (r, c) = make()
        var why: [String] = []
        // G1-S3 review W1: a change the recorder can recover from restarts the capture (onRestarted); only one it
        // cannot is reported as onInterrupted (the session then ends the take).
        r.onRestarted = { why.append($0) }
        try r.start(deviceUID: "")
        c.interrupted("the input device changed or was unplugged")
        for _ in 0..<50 where why.isEmpty { try? await Task.sleep(nanoseconds: 2_000_000) }
        #expect(why == ["the input device changed or was unplugged"] && r.isRunning, "the take keeps going")
        _ = r.stop()
        c.interrupted("late")
        try? await Task.sleep(nanoseconds: 20_000_000)
        #expect(why.count == 1)
    }

    @Test func levelsAfterStopAreDropped() async throws {
        let (r, c) = make()
        var levels = 0
        r.onLevel = { _ in levels += 1 }
        try r.start(deviceUID: "")
        _ = r.stop()
        c.feedLate(speech(1600))
        try? await Task.sleep(nanoseconds: 20_000_000)
        #expect(levels == 0)
    }

    @Test func noDefaultAndUnknownMicIsAFailureNotACrash() {
        let devices = FakeDevices([InputDevice(id: 5, uid: "usb", name: "USB", isDefault: false, transport: 0)])
        let r = AudioRecorder(capture: FakeCapture(), devices: devices, permissions: FakeProbe())
        #expect(throws: DictateError.recorderFailed(detail: "no microphone found")) { try r.start(deviceUID: "gone") }
        #expect(throws: Never.self) { try r.start(deviceUID: "usb") }
        r.cancel()
    }
}
