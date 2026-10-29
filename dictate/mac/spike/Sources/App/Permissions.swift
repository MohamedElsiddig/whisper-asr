// TCC reporting. The *status* calls never prompt; only the explicit request* functions do (menu items only).
import AVFoundation
import ApplicationServices
import AppKit

enum Permissions {
    static func accessibilityTrusted() -> Bool { AXIsProcessTrusted() }

    static func microphone() -> String {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return "granted"
        case .denied, .restricted: return "denied"
        case .notDetermined: return "not_determined"
        @unknown default: return "unknown"
        }
    }

    static func report() -> [String: Any] {
        ["microphone": microphone(),
         "accessibility": accessibilityTrusted() ? "granted" : "denied",
         "post_event": CGPreflightPostEventAccess() ? "granted" : "denied",
         "at": ISO8601DateFormatter().string(from: Date()),
         "pid": Int(ProcessInfo.processInfo.processIdentifier),
         "bundle": Bundle.main.bundleIdentifier ?? "(none — not launched from the .app)"]
    }

    static func reportJSON() -> String {
        let d = (try? JSONSerialization.data(withJSONObject: report(), options: [.sortedKeys, .prettyPrinted])) ?? Data()
        return String(decoding: d, as: UTF8.self)
    }

    // Prompting calls — reachable only from the menu of the running .app.
    static func requestMicrophone(_ done: @escaping (Bool) -> Void) {
        AVCaptureDevice.requestAccess(for: .audio) { ok in DispatchQueue.main.async { done(ok) } }
    }

    static func promptAccessibility() {
        let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        _ = AXIsProcessTrustedWithOptions([key: true] as CFDictionary)
        _ = CGRequestPostEventAccess()
    }

    static func openPrivacyPane(_ anchor: String) {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(anchor)") {
            NSWorkspace.shared.open(url)
        }
    }

    /// The two values paste depends on, read separately (logged on every paste decision).
    static func pasteAccess() -> (ax: Bool, postEvent: Bool) { (AXIsProcessTrusted(), CGPreflightPostEventAccess()) }
}

/// Accessibility watcher. Owner test 29 Oct: with the switch turned on while the app ran, paste kept failing until
/// a relaunch — macOS hands post-event access to a process only at launch. So: poll AX trust every 1 s while it is
/// false; when it flips to true in this process but post-event access is still false, offer "Restart to finish".
/// Pure state machine (self-tested); the timer and the alert live in AppDelegate.
struct AccessWatch {
    static let restartTitle = "Restart Whisper Dictate to finish"
    static let restartBody = "macOS applies the Accessibility permission after a restart."

    struct Step: Equatable { var poll: Bool; var offerRestart: Bool }

    /// AX trust was seen false in this process (so a later true is a grant made while running).
    private(set) var sawUntrusted = false
    /// AX trusted but post-event still denied after an in-process grant: only a relaunch fixes it.
    private(set) var needsRestart = false
    private(set) var restartOffered = false

    /// Feed one reading. `poll`: keep the 1 s timer running. `offerRestart`: show the alert (once per process).
    mutating func observe(ax: Bool, postEvent: Bool) -> Step {
        guard ax else {
            sawUntrusted = true
            needsRestart = false
            return Step(poll: true, offerRestart: false)
        }
        needsRestart = !postEvent && sawUntrusted
        // Trusted at launch but no post-event access: a relaunch would not change anything, so don't offer one.
        guard needsRestart else { return Step(poll: false, offerRestart: false) }
        let offer = !restartOffered
        restartOffered = true
        return Step(poll: true, offerRestart: offer)        // keep polling: hide the item if access arrives live
    }
}

/// Log to stderr and ~/.local/state/whisper-asr/dictate.log (GUI only). Never the password or transcript text.
enum DictateLog {
    static var toFile = false
    private static let queue = DispatchQueue(label: "dictate.log")
    static var path: String { NSHomeDirectory() + "/.local/state/whisper-asr/dictate.log" }

    static func write(_ message: String) {
        let line = "\(ISO8601DateFormatter().string(from: Date())) [mac-spike] \(message)\n"
        FileHandle.standardError.write(Data(line.utf8))
        guard toFile else { return }
        queue.async {
            let dir = (path as NSString).deletingLastPathComponent
            try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true,
                                                     attributes: [.posixPermissions: 0o700])
            if !FileManager.default.fileExists(atPath: path) {
                FileManager.default.createFile(atPath: path, contents: nil, attributes: [.posixPermissions: 0o600])
            }
            if let h = FileHandle(forWritingAtPath: path) { h.seekToEndOfFile(); h.write(Data(line.utf8)); h.closeFile() }
        }
    }
}
