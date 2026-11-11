// Whisper Dictate (macOS) — where a REMOTE server's secret lives (P8.1 item 6, plan §2.1, owner answer 2): the login
// Keychain, as a generic password — service `local.whisper-asr.dictate.server`, account = the server's origin
// (`https://gpu-laptop.local:8443`), label `Whisper Dictate — gpu-laptop.local`, accessible after first unlock, the
// default access control (only this signed app reads it without a prompt). This Mac's own (loopback) server keeps
// PASSWORD in dictate.conf (0600). A second item per origin keeps the certificate pin, so switching the address
// back finds it. The store is injectable: tests use a throwaway keychain FILE (`TempKeychain`) or `MemorySecretStore`,
// never the login keychain.
import Foundation
import Security

/// A secret and what the app remembers about it (never secret itself).
public struct StoredSecret: Equatable, Sendable {
    public var value: String
    /// The device name this Mac paired as, "" for a key that was pasted or a password.
    public var device: String
    public var keyID: String

    public init(value: String, device: String = "", keyID: String = "") {
        self.value = value
        self.device = device
        self.keyID = keyID
    }

    /// `wak_k3x9…` — enough to recognise a key, never enough to use it.
    public var prefix: String { value.count > 8 ? String(value.prefix(8)) + "…" : String(value.prefix(8)) }
}

public struct SecretStoreError: Error, Equatable, Sendable, CustomStringConvertible {
    public let status: Int32
    public let description: String
    public init(status: Int32, description: String) {
        self.status = status
        self.description = description
    }
}

public protocol SecretStore: Sendable {
    /// nil = nothing stored for this origin.
    func secret(for origin: String) throws(SecretStoreError) -> StoredSecret?
    func setSecret(_ secret: StoredSecret, for origin: String) throws(SecretStoreError)
    func deleteSecret(for origin: String) throws(SecretStoreError)
    /// The certificate pin kept for an origin the app is not pointed at now.
    func pin(for origin: String) throws(SecretStoreError) -> TLSFingerprint?
    func setPin(_ pin: TLSFingerprint?, for origin: String) throws(SecretStoreError)
}

/// `Whisper Dictate — gpu-laptop.local`.
public func keychainLabel(origin: String) -> String { "Whisper Dictate — \(ServerURL.displayHost(of: origin))" }

/// In memory only (tests; the UI stage's tests).
public final class MemorySecretStore: SecretStore, @unchecked Sendable {
    private let lock = NSLock()
    private var secrets: [String: StoredSecret] = [:]
    private var pins: [String: TLSFingerprint] = [:]
    public private(set) var reads = 0
    public var failWith: SecretStoreError? = nil

    public init(secrets: [String: StoredSecret] = [:]) { self.secrets = secrets }

    public func secret(for origin: String) throws(SecretStoreError) -> StoredSecret? {
        let (s, fail): (StoredSecret?, SecretStoreError?) = lock.withLock { reads += 1; return (secrets[origin], failWith) }
        if let fail { throw fail }
        return s
    }
    public func setSecret(_ secret: StoredSecret, for origin: String) throws(SecretStoreError) {
        if let f = lock.withLock({ failWith }) { throw f }
        lock.withLock { secrets[origin] = secret }
    }
    public func deleteSecret(for origin: String) throws(SecretStoreError) {
        if let f = lock.withLock({ failWith }) { throw f }
        lock.withLock { secrets[origin] = nil }
    }
    public func pin(for origin: String) throws(SecretStoreError) -> TLSFingerprint? { lock.withLock { pins[origin] } }
    public func setPin(_ pin: TLSFingerprint?, for origin: String) throws(SecretStoreError) {
        lock.withLock { pins[origin] = pin }
    }
    public var origins: [String] { lock.withLock { Array(secrets.keys).sorted() } }
}

/// The legacy (file-based) keychain through the Security framework: the data-protection keychain needs a provisioning
/// profile, which a self-signed identity does not have. `keychain` nil = the user's default (login) keychain.
public final class KeychainStore: SecretStore, @unchecked Sendable {
    public static let service = "local.whisper-asr.dictate.server"
    public static let pinService = "local.whisper-asr.dictate.server.pin"

    private let keychain: SecKeychain?
    private let lock = NSLock()
    /// Origins read once this run: a poll never asks the Keychain again (an ad-hoc build prompts at every read).
    private var cache: [String: StoredSecret?] = [:]

    /// Pass a keychain to work in it instead of the login keychain (tests do).
    public init(keychain: SecKeychain? = nil) { self.keychain = keychain }

    /// The user's login keychain: ONE store (one cache) for the whole run, so a pairing or an Unpair made through
    /// Settings is what the monitor, Test and every take read next (review C2). Only the app uses it; tests never do
    /// (the test runners set `noLoginKeychainEnv`, and then it reads and writes nothing).
    public static let login = KeychainStore()

    /// Set by the test runners and the self-test: the login keychain is never read or written in this process.
    public static let noLoginKeychainEnv = "DICTATE_NO_LOGIN_KEYCHAIN"

    private var loginBlocked: Bool {
        keychain == nil && getenv(Self.noLoginKeychainEnv) != nil
    }
    private static let blocked = SecretStoreError(status: -25291, description: "the login keychain is off in tests")

    // MARK: secrets

    public func secret(for origin: String) throws(SecretStoreError) -> StoredSecret? {
        if let hit = lock.withLock({ cache[origin] }) { return hit }
        let item = try read(service: Self.service, account: origin)
        let stored = item.map { Self.decode(data: $0.data, comment: $0.comment) }
        lock.withLock { cache[origin] = .some(stored) }
        return stored
    }

    public func setSecret(_ secret: StoredSecret, for origin: String) throws(SecretStoreError) {
        let comment = Self.encode(comment: secret)
        try write(service: Self.service, account: origin, data: Data(secret.value.utf8), label: keychainLabel(origin: origin),
                  comment: comment)
        lock.withLock { cache[origin] = .some(secret) }
    }

    public func deleteSecret(for origin: String) throws(SecretStoreError) {
        try remove(service: Self.service, account: origin)
        lock.withLock { cache[origin] = .some(nil) }
    }

    // MARK: pins (copies, not secret)

    public func pin(for origin: String) throws(SecretStoreError) -> TLSFingerprint? {
        guard let item = try read(service: Self.pinService, account: origin) else { return nil }
        return TLSFingerprint(pin: String(decoding: item.data, as: UTF8.self))
    }

    public func setPin(_ pin: TLSFingerprint?, for origin: String) throws(SecretStoreError) {
        guard let pin else { return try remove(service: Self.pinService, account: origin) }
        try write(service: Self.pinService, account: origin, data: Data(pin.pin.utf8),
                  label: "Whisper Dictate — certificate of \(ServerURL.displayHost(of: origin))", comment: nil)
    }

    // MARK: the comment carries what the app remembers about a secret (JSON, no secret in it)

    static func encode(comment s: StoredSecret) -> String? {
        guard !s.device.isEmpty || !s.keyID.isEmpty else { return nil }
        let d = try? JSONSerialization.data(withJSONObject: ["device": s.device, "key_id": s.keyID], options: [.sortedKeys])
        return d.map { String(decoding: $0, as: UTF8.self) }
    }

    static func decode(data: Data, comment: String?) -> StoredSecret {
        let o = comment.flatMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: String] }
        return StoredSecret(value: String(decoding: data, as: UTF8.self), device: o?["device"] ?? "", keyID: o?["key_id"] ?? "")
    }

    // MARK: Security.framework

    private func base(_ service: String, _ account: String) -> [String: Any] {
        var q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account]
        if let keychain { q[kSecMatchSearchList as String] = [keychain] }
        return q
    }

    private static func fail(_ status: OSStatus) -> SecretStoreError {
        let text = SecCopyErrorMessageString(status, nil) as String? ?? "Keychain error \(status)"
        return SecretStoreError(status: status, description: text)
    }

    private func read(service: String, account: String) throws(SecretStoreError) -> (data: Data, comment: String?)? {
        if loginBlocked { throw Self.blocked }
        var q = base(service, account)
        q[kSecReturnData as String] = true
        q[kSecReturnAttributes as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        let status = SecItemCopyMatching(q as CFDictionary, &out)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let dict = out as? [String: Any], let data = dict[kSecValueData as String] as? Data else {
            throw Self.fail(status == errSecSuccess ? errSecDecode : status)
        }
        return (data, dict[kSecAttrComment as String] as? String)
    }

    private func write(service: String, account: String, data: Data, label: String, comment: String?) throws(SecretStoreError) {
        if loginBlocked { throw Self.blocked }
        var change: [String: Any] = [kSecValueData as String: data, kSecAttrLabel as String: label]
        change[kSecAttrComment as String] = comment ?? ""
        let updated = SecItemUpdate(base(service, account) as CFDictionary, change as CFDictionary)
        if updated == errSecSuccess { return }
        guard updated == errSecItemNotFound else { throw Self.fail(updated) }
        var add = base(service, account)
        add.removeValue(forKey: kSecMatchSearchList as String)
        for (k, v) in change { add[k] = v }
        if let keychain { add[kSecUseKeychain as String] = keychain }
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        var status = SecItemAdd(add as CFDictionary, nil)
        if status != errSecSuccess && status != errSecDuplicateItem {
            // The legacy keychain may refuse the accessibility attribute (it belongs to the data-protection keychain).
            add.removeValue(forKey: kSecAttrAccessible as String)
            status = SecItemAdd(add as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw Self.fail(status) }
    }

    private func remove(service: String, account: String) throws(SecretStoreError) {
        if loginBlocked { throw Self.blocked }
        let status = SecItemDelete(base(service, account) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw Self.fail(status) }
    }
}
