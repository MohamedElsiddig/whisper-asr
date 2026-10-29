// Entry point for the swiftc-built runner (SwiftPM would generate this): hand over to Swift Testing.
import Testing

@main struct DictateCoreTestRunner {
    static func main() async {
        await Testing.__swiftPMEntryPoint() as Never
    }
}
