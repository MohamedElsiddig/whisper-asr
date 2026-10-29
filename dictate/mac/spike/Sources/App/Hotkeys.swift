// Carbon global hotkeys: RegisterEventHotKey with kEventHotKeyPressed AND kEventHotKeyReleased.
// Needs neither Accessibility nor Input Monitoring. Needs a running NSApplication event loop.
import Carbon.HIToolbox
import Foundation

final class HotkeyManager {
    struct Registration { let name: String; let chord: Chord; let status: OSStatus; let ref: EventHotKeyRef? }

    private(set) var registrations: [UInt32: Registration] = [:]
    private var handler: EventHandlerRef?
    var onEvent: (_ name: String, _ pressed: Bool) -> Void = { _, _ in }

    private static let signature: OSType = 0x5744_6963   // 'WDic'

    func installHandler() -> OSStatus {
        var specs = [EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
                     EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased))]
        let me = Unmanaged.passUnretained(self).toOpaque()
        return InstallEventHandler(GetApplicationEventTarget(), { _, event, user in
            guard let event, let user else { return OSStatus(eventNotHandledErr) }
            var id = EventHotKeyID()
            let err = GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                                        nil, MemoryLayout<EventHotKeyID>.size, nil, &id)
            guard err == noErr else { return err }
            let mgr = Unmanaged<HotkeyManager>.fromOpaque(user).takeUnretainedValue()
            mgr.dispatch(id: id.id, pressed: GetEventKind(event) == UInt32(kEventHotKeyPressed))
            return noErr
        }, specs.count, &specs, me, &handler)
    }

    /// Register; the OSStatus is kept per chord so status/shortcuts.json never claims a dead key works.
    @discardableResult
    func register(name: String, chord: Chord) -> OSStatus {
        let id = UInt32(registrations.count + 1)
        var ref: EventHotKeyRef?
        let status = RegisterEventHotKey(chord.keyCode, chord.carbonModifiers,
                                         EventHotKeyID(signature: Self.signature, id: id),
                                         GetApplicationEventTarget(), 0, &ref)
        registrations[id] = Registration(name: name, chord: chord, status: status, ref: ref)
        return status
    }

    func unregisterAll() {
        for r in registrations.values { if let ref = r.ref { UnregisterEventHotKey(ref) } }
        registrations.removeAll()
    }

    private func dispatch(id: UInt32, pressed: Bool) {
        guard let r = registrations[id] else { return }
        onEvent(r.name, pressed)
    }
}
