// Whisper Dictate (macOS) — what a standalone install (no repo, no console helper) needs from the app itself
// (P8.1 item 6, plan §2.6 / §4): Launch at login through Login Items (`SMAppService.mainApp`) when the helper's
// LaunchAgent is absent, and "Move to Applications" when the app was opened from Downloads, a disk image or a
// translocated (quarantined) copy. The decisions are DictateUI's (LoginItemPlan, MoveToApplications, unit-tested);
// this file only talks to the system, and only from the running .app (never from tests, --self-test or a render).
import AppKit
import DictateUI
import Foundation
import ServiceManagement

/// `SMAppService.mainApp` behind DictateUI's `LoginItemService`.
@MainActor final class SystemLoginItem: LoginItemService {
    var status: LoginItemPlan.Status {
        switch SMAppService.mainApp.status {
        case .enabled: return .enabled
        case .requiresApproval: return .requiresApproval
        case .notFound: return .notFound
        default: return .notRegistered
        }
    }

    func register() throws { try SMAppService.mainApp.register() }
    func unregister() throws { try SMAppService.mainApp.unregister() }
}

/// "Move to Applications": a standard alert; Move copies the bundle, moves the old copy to the Trash, opens the new copy
/// (which waits for this one to quit, like Restart) and quits. Any failure says what to do by hand and keeps running.
@MainActor enum MoveToApplicationsOffer {
    /// The original path of a translocated bundle (Security's SecTranslocate, looked up at run time; nil when absent).
    static func translocation(_ url: URL) -> (translocated: Bool, original: URL?) {
        typealias IsFn = @convention(c) (CFURL, UnsafeMutablePointer<DarwinBoolean>, UnsafeMutablePointer<Unmanaged<CFError>?>?) -> DarwinBoolean
        typealias OrigFn = @convention(c) (CFURL, UnsafeMutablePointer<Unmanaged<CFError>?>?) -> Unmanaged<CFURL>?
        guard let h = dlopen("/System/Library/Frameworks/Security.framework/Security", RTLD_LAZY) else {
            return (url.path.contains("/AppTranslocation/"), nil)
        }
        defer { dlclose(h) }
        guard let isSym = dlsym(h, "SecTranslocateIsTranslocatedURL"),
              let origSym = dlsym(h, "SecTranslocateCreateOriginalPathForURL") else {
            return (url.path.contains("/AppTranslocation/"), nil)
        }
        let isFn = unsafeBitCast(isSym, to: IsFn.self)
        var flag = DarwinBoolean(false)
        guard isFn(url as CFURL, &flag, nil).boolValue, flag.boolValue else { return (false, nil) }
        let origFn = unsafeBitCast(origSym, to: OrigFn.self)
        return (true, origFn(url as CFURL, nil)?.takeRetainedValue() as URL?)
    }

    /// Ask once at launch when it applies. `relaunch` opens the moved copy (it waits for this pid) and quits.
    /// True = moved (the caller starts nothing).
    @discardableResult
    static func offerIfNeeded(log: @escaping (String) -> Void, relaunch: @escaping (URL) -> Void) -> Bool {
        let bundle = Bundle.main.bundleURL
        let home = NSHomeDirectory()
        let t = translocation(bundle)
        let source = t.original ?? bundle
        let defaults = UserDefaults.standard
        guard MoveToApplications.shouldOffer(bundlePath: source.path, home: home,
                                             isAppBundle: bundle.pathExtension == "app" && Bundle.main.bundleIdentifier != nil,
                                             isTranslocated: t.translocated,
                                             suppressed: defaults.bool(forKey: MoveToApplications.suppressKey)) else { return false }
        let alert = NSAlert()
        alert.messageText = MoveToApplications.title
        alert.informativeText = MoveToApplications.message
        alert.addButton(withTitle: MoveToApplications.move)
        alert.addButton(withTitle: MoveToApplications.notNow)
        alert.showsSuppressionButton = true
        NSApp.activate()
        let answer = alert.runModal()
        if alert.suppressionButton?.state == .on { defaults.set(true, forKey: MoveToApplications.suppressKey) }
        guard answer == .alertFirstButtonReturn else {
            log("launch: Move to Applications declined")
            return false
        }
        let fm = FileManager.default
        let dest = URL(fileURLWithPath: MoveToApplications.destination(home: home,
                                                                       systemWritable: fm.isWritableFile(atPath: "/Applications")))
        do {
            try fm.createDirectory(at: dest.deletingLastPathComponent(), withIntermediateDirectories: true)
            if fm.fileExists(atPath: dest.path) {
                // Only an older Whisper Dictate is replaced (to the Trash, never deleted outright).
                guard Bundle(url: dest)?.bundleIdentifier == Bundle.main.bundleIdentifier else {
                    throw CocoaError(.fileWriteFileExists)
                }
                try fm.trashItem(at: dest, resultingItemURL: nil)
            }
            try fm.copyItem(at: source, to: dest)
            // The copy in Downloads goes to the Trash (a translocated copy is read-only: its original is moved).
            try? fm.trashItem(at: source, resultingItemURL: nil)
            log("launch: moved to \(dest.path) — relaunching from there")
            relaunch(dest)
            return true
        } catch {
            log("launch: Move to Applications failed: \(error.localizedDescription)")
            let fail = NSAlert()
            fail.messageText = "Couldn't move Whisper Dictate"
            fail.informativeText = MoveToApplications.manual
            fail.runModal()
            return false
        }
    }
}
