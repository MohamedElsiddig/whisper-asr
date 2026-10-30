// permissions.json carries `input_monitoring` (granted | denied | not_determined | unknown) for the console's
// Dictation card, from a non-prompting check, next to `restart_needed`. Fakes only: no TCC prompt.
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import IOKit.hid
import Testing

@MainActor @Suite("permissions.json: input_monitoring")
struct PermissionsInputMonitoringTests {
    func read(_ path: String) throws -> [String: Any] {
        try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path))) as! [String: Any]
    }

    @Test(arguments: [ListenAccess.granted, .denied, .notDetermined, .unknown])
    func everyAnswerIsWritten(_ a: ListenAccess) throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/permissions.json"
        let probe = FakeProbe(inputMonitoring: a == .granted, listen: a)
        let mon = PermissionMonitor(probe: probe, path: path, interval: 60)
        mon.start()
        defer { mon.stop() }
        let j = try read(path)
        #expect(j["input_monitoring"] as? String == a.rawValue)
        #expect(j["restart_needed"] as? Bool == false, "restart_needed is kept")
    }

    @Test func aChangeRewritesTheFileAndKeepsRestartNeeded() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/permissions.json"
        let probe = FakeProbe(inputMonitoring: false, listen: .notDetermined)
        let mon = PermissionMonitor(probe: probe, path: path, interval: 60)
        mon.start()
        defer { mon.stop() }
        #expect(try read(path)["input_monitoring"] as? String == "not_determined")
        probe.set(inputMonitoring: true)
        probe.set(listen: .granted)
        mon.refresh()
        let j = try read(path)
        #expect(j["input_monitoring"] as? String == "granted")
        #expect(Set(j.keys).isSuperset(of: ["restart_needed", "accessibility", "microphone", "post_event"]))
    }

    @Test func theYesNoProbeAndTheIOHIDCheckAreMappedWithoutAPrompt() {
        // a probe that only answers yes/no: "unknown" when no (it can't tell denied from not asked)
        #expect(PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true, inputMonitoring: false)
            .inputMonitoringAccess == .unknown)
        #expect(PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true).inputMonitoringAccess == .granted)
        // IOHIDCheckAccess (a check, never IOHIDRequestAccess) when the preflight says no
        #expect(SystemPermissionProbe.listenAccess(kIOHIDAccessTypeDenied) == .denied)
        #expect(SystemPermissionProbe.listenAccess(kIOHIDAccessTypeUnknown) == .notDetermined)
        #expect(SystemPermissionProbe.listenAccess(kIOHIDAccessTypeGranted) == .unknown)
        #expect(PermissionsFile.payload(PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true,
                                                           inputMonitoringAccess: .denied),
                                        restartNeeded: true, pid: 1, at: 0)["input_monitoring"] as? String == "denied")
    }
}
