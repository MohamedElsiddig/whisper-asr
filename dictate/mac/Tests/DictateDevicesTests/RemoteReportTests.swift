// P8.1 item 6, stage S5b: permissions.json carries `remote: {reachable, auth}` while APP_URL is another machine (the
// helper publishes it as dictate.json's `remote` for the console's Dictation card, 77-3), and the log scrubs the
// Keychain secret in use as well as the conf's PASSWORD. Fakes only: no TCC prompt, no Keychain.
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@MainActor @Suite("permissions.json: remote + log redaction")
struct RemoteReportTests {
    func read(_ path: String) throws -> [String: Any] {
        try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path))) as! [String: Any]
    }

    @Test func theFileGainsRemoteOnlyWhenThereIsOne() {
        let s = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true)
        let plain = String(decoding: PermissionsFile.encode(s, restartNeeded: false, pid: 1, at: 0), as: UTF8.self)
        #expect(!plain.contains("remote"), "this Mac's own server: the file is exactly as before")
        let text = String(decoding: PermissionsFile.encode(s, restartNeeded: false, pid: 1, at: 0,
                                                           remote: RemoteReport(reachable: true, auth: "key")), as: UTF8.self)
        #expect(text.contains(#""remote":{"auth":"key","reachable":true}"#))
        let unknown = String(decoding: PermissionsFile.encode(s, restartNeeded: false, pid: 1, at: 0,
                                                              remote: RemoteReport(reachable: nil, auth: nil)), as: UTF8.self)
        #expect(unknown.contains(#""remote":{"auth":null,"reachable":null}"#))
    }

    @Test func aRemoteChangeRewritesTheFileAndKeepsTheRest() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/permissions.json"
        let mon = PermissionMonitor(probe: FakeProbe(), path: path, interval: 60)
        mon.start()
        defer { mon.stop() }
        let before = mon.writes
        #expect(try read(path)["remote"] == nil)
        mon.remote = RemoteReport(reachable: false, auth: "key")
        #expect(mon.writes == before + 1)
        let j = try read(path)
        #expect((j["remote"] as? [String: Any])?["reachable"] as? Bool == false && (j["remote"] as? [String: Any])?["auth"] as? String == "key")
        #expect(Set(j.keys).isSuperset(of: ["accessibility", "microphone", "pid", "restart_needed"]))
        mon.remote = RemoteReport(reachable: false, auth: "key")
        #expect(mon.writes == before + 1, "the same report is not written again")
        mon.remote = nil
        #expect(try read(path)["remote"] == nil && mon.writes == before + 2, "back to this Mac's own server: the key goes")
    }

    @Test func theLogScrubsTheKeychainSecretAndThePassword() {
        let box = Lines()
        let log = DeviceLogger(path: nil, sink: { box.add($0) })
        log.secret = "conf-pw"
        log.keychainSecret = "wak_k3x9secretsecret"
        log("sent wak_k3x9secretsecret and conf-pw")
        log.keychainSecret = ""
        log("wak_k3x9secretsecret again")
        // A secret that contains the other is scrubbed whole, never half.
        log.secret = "wak_k3x9"
        log.keychainSecret = "wak_k3x9secretsecret"
        log("key wak_k3x9secretsecret")
        #expect(box.items == ["sent *** and ***", "wak_k3x9secretsecret again", "key ***"])
    }
}
