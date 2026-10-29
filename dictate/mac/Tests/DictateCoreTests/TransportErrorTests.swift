// G1-S4 review S4: URLSession errors in plain words; App Transport Security's refusal of plain http to a dotted
// host name names the host and the fix (the error is built directly: no ATS in a test binary).
@testable import DictateCore
import Foundation
import Testing

@Suite("transport errors")
struct TransportErrorTests {
    @Test func atsRefusalNamesTheHostAndTheFix() {
        let e = TransportError.from(URLError(.appTransportSecurityRequiresSecureConnection),
                                    url: URL(string: "http://gpu-laptop.lan:8010/v1/audio/transcriptions"))
        #expect(e.description.contains("plain http to gpu-laptop.lan"))
        #expect(e.description.contains("IP address") && e.description.contains(".local") && e.description.contains("https"))
        let wrapped = DictateError.unreachable(appURL: "http://gpu-laptop.lan:8010", detail: e.description)
        #expect(wrapped.outcome == "app-unreachable" && wrapped.message.contains("plain http to gpu-laptop.lan"))
    }

    @Test func timeoutsAndOtherErrors() {
        #expect(TransportError.from(URLError(.timedOut), url: nil).description == "timed out")
        #expect(TransportError.from(URLError(.appTransportSecurityRequiresSecureConnection), url: nil).description
                .contains("plain http to this address"))
        #expect(!TransportError.from(URLError(.cannotConnectToHost), url: nil).description.isEmpty)
    }
}
