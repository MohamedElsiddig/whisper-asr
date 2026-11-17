// Whisper Dictate (macOS) — P5 S4: Apple Calendar (EventKit). It never prompts except from `request`, which only the
// owner's "Allow calendars" button calls. The EventKit objects are turned into plain `CalendarCandidate`s first, so the
// mapping and the "which event is on now" rule are testable without EventKit.
import DictateCore
import EventKit
import Foundation

public struct CalendarChoice: Equatable, Sendable, Identifiable {
    public var id: String
    public var title: String
    public init(id: String, title: String) { self.id = id; self.title = title }
}

public enum CalendarAccess: Equatable, Sendable { case granted, denied, notDetermined }

@MainActor public protocol CalendarSource: AnyObject {
    /// The current authorization; never prompts.
    func access() -> CalendarAccess
    /// Asks macOS (the one place that may show the Calendars prompt).
    func request(done: @escaping @MainActor (CalendarAccess) -> Void)
    func calendars() -> [CalendarChoice]
    /// The event in calendar `id` that is on now (± `margin` seconds around its start/end), if any.
    func current(id: String, now: Date, margin: TimeInterval) -> MeetingEvent?
}

/// One event, as plain values.
public struct CalendarCandidate: Equatable, Sendable {
    public struct Person: Equatable, Sendable {
        public var name: String?
        public var url: URL?                      // `mailto:` for an invitee
        public var response: String?              // accepted | tentative | declined | none | nil
        public var isSelf: Bool
        public init(name: String?, url: URL? = nil, response: String? = nil, isSelf: Bool = false) {
            self.name = name; self.url = url; self.response = response; self.isSelf = isSelf
        }
    }
    public var id: String?
    public var title: String?
    public var start: Date
    public var end: Date
    public var allDay: Bool
    public var organizer: String?
    public var attendees: [Person]
    public init(id: String?, title: String?, start: Date, end: Date, allDay: Bool = false, organizer: String? = nil,
                attendees: [Person] = []) {
        self.id = id; self.title = title; self.start = start; self.end = end; self.allDay = allDay
        self.organizer = organizer; self.attendees = attendees
    }
}

public enum CalendarMapping {
    /// In progress at `now` or starting within `margin`; never an all-day event; the one starting closest to `now`.
    public static func current(_ events: [CalendarCandidate], now: Date, margin: TimeInterval) -> MeetingEvent? {
        let on = events.filter { !$0.allDay && $0.start <= now.addingTimeInterval(margin) && $0.end > now }
        return on.min { abs($0.start.timeIntervalSince(now)) < abs($1.start.timeIntervalSince(now)) }.map(event)
    }

    public static func event(_ c: CalendarCandidate) -> MeetingEvent {
        MeetingEvent(icalUid: c.id, startsAt: CallStore.iso(c.start), endsAt: CallStore.iso(c.end), title: c.title,
                     organizer: c.organizer,
                     attendees: c.attendees.compactMap { p in
                         let email = p.url.flatMap { $0.scheme?.lowercased() == "mailto" ? String($0.absoluteString.dropFirst(7)) : nil }
                         guard let name = p.name ?? email, !name.isEmpty else { return nil }
                         return .init(name: name, email: email, response: p.response, isSelf: p.isSelf)
                     })
    }

    public static func response(_ s: EKParticipantStatus) -> String? {
        switch s {
        case .accepted: return "accepted"
        case .tentative: return "tentative"
        case .declined: return "declined"
        case .pending: return "none"
        default: return nil
        }
    }
}

/// The real calendar: EKEventStore, full access to events (read only).
@MainActor public final class AppleCalendar: CalendarSource {
    private var store = EKEventStore()           // creating a store never prompts

    public init() {}

    public func access() -> CalendarAccess {
        switch EKEventStore.authorizationStatus(for: .event) {
        case .fullAccess: return .granted
        case .notDetermined: return .notDetermined
        default: return .denied                  // denied, restricted, write-only (cannot read events)
        }
    }

    public func request(done: @escaping @MainActor (CalendarAccess) -> Void) {
        store.requestFullAccessToEvents { [weak self] _, _ in
            Task { @MainActor in
                self?.store = EKEventStore()      // a fresh store sees the new grant
                done(self?.access() ?? .denied)
            }
        }
    }

    public func calendars() -> [CalendarChoice] {
        guard access() == .granted else { return [] }
        return store.calendars(for: .event).map { CalendarChoice(id: $0.calendarIdentifier, title: $0.title) }
    }

    public func current(id: String, now: Date, margin: TimeInterval) -> MeetingEvent? {
        guard access() == .granted, let cal = store.calendar(withIdentifier: id) else { return nil }
        let events = store.events(matching: store.predicateForEvents(withStart: now, end: now.addingTimeInterval(margin), calendars: [cal]))
        return CalendarMapping.current(events.map { e in
            CalendarCandidate(id: e.calendarItemExternalIdentifier, title: e.title, start: e.startDate, end: e.endDate, allDay: e.isAllDay,
                              organizer: e.organizer?.name,
                              attendees: (e.attendees ?? []).map {
                                  .init(name: $0.name, url: $0.url, response: CalendarMapping.response($0.participantStatus), isSelf: $0.isCurrentUser)
                              })
        }, now: now, margin: margin)
    }
}
