// Entry point for the swiftc-built runner (SwiftPM would generate this): hand over to Swift Testing.
import Foundation
import Testing

@main struct DictateDevicesTestRunner {
    static func main() async {
        // Review C2: the shared login-keychain store reads and writes nothing in a test process.
        setenv("DICTATE_NO_LOGIN_KEYCHAIN", "1", 1)
        await Testing.__swiftPMEntryPoint() as Never
    }
}
