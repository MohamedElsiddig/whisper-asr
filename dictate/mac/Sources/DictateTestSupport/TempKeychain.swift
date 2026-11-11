// Whisper Dictate (macOS) — a throwaway keychain FILE for the Keychain tests (and the QA stage): created in a temp
// directory and deleted with `delete()`, never added to the search list, so the login keychain is never touched.
import DictateCore
import Foundation
import Security

/// A keychain FILE in a temp directory, deleted with `delete()`: what the Keychain tests (and QA) use so the login
/// keychain is never touched. The file is created locked-free with a throwaway password and is not added to the
/// user's search list.
public final class TempKeychain: @unchecked Sendable {
    public let path: String
    public let keychain: SecKeychain
    private let dir: String

    public init() throws(SecretStoreError) {
        dir = NSTemporaryDirectory() + "dictate-keychain-\(UUID().uuidString)"
        do { try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true) } catch {
            throw SecretStoreError(status: -1, description: error.localizedDescription)
        }
        path = dir + "/test.keychain"
        let pw = UUID().uuidString
        var kc: SecKeychain?
        let status = SecKeychainCreate(path, UInt32(pw.utf8.count), pw, false, nil, &kc)
        guard status == errSecSuccess, let kc else {
            try? FileManager.default.removeItem(atPath: dir)
            throw SecretStoreError(status: status, description: SecCopyErrorMessageString(status, nil) as String? ?? "\(status)")
        }
        keychain = kc
    }

    public var store: KeychainStore { KeychainStore(keychain: keychain) }

    public func delete() {
        SecKeychainDelete(keychain)
        try? FileManager.default.removeItem(atPath: dir)
    }
}
