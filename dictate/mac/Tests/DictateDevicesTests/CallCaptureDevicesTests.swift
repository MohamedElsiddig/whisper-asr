// P5 S4: Apple Calendar mapping without EventKit objects (the real store and the real capture are never started here).
import DictateCore
@testable import DictateDevices
import EventKit
import Foundation
import Testing

@Suite("apple calendar mapping")
struct AppleCalendarMappingTests {
    let now = Date(timeIntervalSince1970: 1_800_000_000)
    func ev(_ id: String, _ start: Double, _ end: Double, allDay: Bool = false) -> CalendarCandidate {
        CalendarCandidate(id: id, title: id, start: now.addingTimeInterval(start), end: now.addingTimeInterval(end), allDay: allDay)
    }

    @Test func picksTheInProgressOrSoonEventNotAllDayNotOver() {
        let list = [ev("allday", -3600, 3600, allDay: true), ev("over", -7200, -60), ev("later", 3600, 7200), ev("soon", 240, 1800)]
        #expect(CalendarMapping.current(list, now: now, margin: 300)?.icalUid == "soon")
        #expect(CalendarMapping.current([ev("on", -600, 600), ev("soon", 240, 1800)], now: now, margin: 300)?.icalUid == "soon", "the start closest to now")
        #expect(CalendarMapping.current(list, now: now, margin: 0) == nil)
    }

    @Test func mapsAttendeesEmailResponseSelfAndOrganizer() {
        var c = ev("u1", -60, 3000)
        c.organizer = "Omar Example"
        c.attendees = [.init(name: "Alex Example", url: URL(string: "mailto:alex@example.com"), response: "accepted", isSelf: false),
                       .init(name: nil, url: URL(string: "MAILTO:sam@example.com"), response: "none", isSelf: true),
                       .init(name: "Room 4", url: URL(string: "https://example.com/x")), .init(name: nil)]
        let m = CalendarMapping.event(c)
        #expect(m.organizer == "Omar Example" && m.title == "u1" && m.icalUid == "u1")
        #expect(m.attendees == [.init(name: "Alex Example", email: "alex@example.com", response: "accepted", isSelf: false),
                                .init(name: "sam@example.com", email: "sam@example.com", response: "none", isSelf: true),
                                .init(name: "Room 4", email: nil, response: nil, isSelf: false)])
        #expect(m.startsAt?.range(of: #"T\d\d:\d\d:\d\d(Z|[+-]\d\d:\d\d)$"#, options: .regularExpression) != nil, "ISO 8601 with an offset")
    }

    @Test func participantStatuses() {
        #expect(CalendarMapping.response(.accepted) == "accepted" && CalendarMapping.response(.tentative) == "tentative"
                && CalendarMapping.response(.declined) == "declined" && CalendarMapping.response(.pending) == "none"
                && CalendarMapping.response(.unknown) == nil)
    }
}
