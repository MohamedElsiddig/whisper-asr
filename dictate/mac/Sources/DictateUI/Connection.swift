// Whisper Dictate (macOS) — is the server answering, and does it accept us? `GET /v1/dictate/state` (an older app:
// `GET /api/health`, see AppClient.health) when the app starts, every 30 s while it answers, every 10 s while it does
// not, on Try Again / Test, and after a take that could not reach it. Drives the ⊘ icon, the menu's status block and
// Settings' connection chip.
//
// P8.1 item 6: a 401 (`signInRefused`) STOPS the polling. Over the TLS proxy every device shares one lockout counter, so
// one Mac with a revoked key polling every 10 s would lock the owner's browser out within ~100 s. The monitor asks again
// only on Test (`check()`), a Settings change (`configChanged()`), a take's outcome (`observe`), or after
// `refusedRetryAfter` (5 minutes) — `tick()` is the poll's decision, with an injectable clock for the tests. A 429 (the
// lockout itself) is left alone the same way for max(Retry-After, 60 s) (review W4).
import DictateCore
import Foundation
import Observation

@MainActor @Observable public final class ConnectionMonitor {
    public private(set) var state: ConnectionState = .unknown
    public private(set) var checks = 0
    public private(set) var lastChecked: Double? = nil
    /// The last `/v1/dictate/state` that answered (nil = an older app, or never).
    public private(set) var server: ServerState? = nil
    /// Polls that did NOT send a request because the sign-in was refused less than `refusedRetryAfter` ago (tests).
    public private(set) var skippedWhileRefused = 0
    /// Polls that did NOT send a request because the app answered 429 (review W4, tests).
    public private(set) var skippedWhileRateLimited = 0
    /// The shortest back-off after a 429, whatever `Retry-After` says.
    public static let rateLimitFloor: Double = 60

    @ObservationIgnored public var config: @MainActor () -> DictateConfig
    @ObservationIgnored public var onChange: (@MainActor (ConnectionState) -> Void)? = nil
    /// Every answer of `/v1/dictate/state` (the app puts it into `DictateModel.serverState`).
    @ObservationIgnored public var onServerState: (@MainActor (ServerState?) -> Void)? = nil
    @ObservationIgnored private let transport: any HTTPTransport
    @ObservationIgnored private let clock: any TakeClock
    @ObservationIgnored private let sleep: @Sendable (Double) async -> Void
    @ObservationIgnored private let secrets: any SecretStore
    @ObservationIgnored public let onlineInterval: Double
    @ObservationIgnored public let offlineInterval: Double
    /// How long a refused sign-in is left alone by the poll.
    @ObservationIgnored public let refusedRetryAfter: Double
    @ObservationIgnored private var loop: Task<Void, Never>? = nil
    @ObservationIgnored private var inFlight = false
    @ObservationIgnored private var refusedAt: Double? = nil
    /// Review W4: after a 429 the poll sends nothing until then (the lockout is shared by every device on the proxy).
    @ObservationIgnored private var limitedUntil: Double? = nil

    public init(config: @escaping @MainActor () -> DictateConfig, transport: any HTTPTransport = URLSessionTransport.shared,
                clock: any TakeClock = SystemClock(), onlineInterval: Double = 30, offlineInterval: Double = 10,
                refusedRetryAfter: Double = 300, secrets: any SecretStore = KeychainStore.login,
                sleep: (@Sendable (Double) async -> Void)? = nil) {
        self.config = config
        self.transport = transport
        self.clock = clock
        self.onlineInterval = onlineInterval
        self.offlineInterval = offlineInterval
        self.refusedRetryAfter = refusedRetryAfter
        self.secrets = secrets
        self.sleep = sleep ?? { try? await Task.sleep(nanoseconds: UInt64($0 * 1_000_000_000)) }
    }

    /// Ask now. A check already in flight is not doubled — but when the address or password changed while it
    /// was out (`configChanged`), its answer is for the old settings: it is dropped and the check runs again with
    /// the current ones (review W3).
    public func check() async {
        guard !inFlight else { return }
        inFlight = true
        defer { inFlight = false }
        if state == .unknown { set(.checking) }
        while true {
            let gen = generation
            let report = await AppClient(config: config(), transport: transport, secrets: secrets).health(clock: clock)
            checks += 1
            guard gen == generation else { stale += 1; continue }
            lastChecked = clock.now()
            if report.ok { setServer(report.state) }
            noteRateLimit(report)
            let next = Self.state(report)
            if next == .signInRefused { refusedAt = clock.now() }          // a repeated 401 restarts the 5 minutes
            set(next)
            return
        }
    }

    /// The poll's decision: while the sign-in is refused nothing is sent until `refusedRetryAfter` has passed.
    /// Returns whether a request was made.
    @discardableResult
    public func tick() async -> Bool {
        if let until = limitedUntil, clock.now() < until {
            skippedWhileRateLimited += 1
            return false
        }
        if state == .signInRefused, let at = refusedAt, clock.now() - at < refusedRetryAfter {
            skippedWhileRefused += 1
            return false
        }
        await check()
        return true
    }

    /// A 429 starts the back-off of max(Retry-After, 60 s); any other answer ends it.
    private func noteRateLimit(_ r: HealthReport) {
        limitedUntil = r.rateLimited ? clock.now() + max(Double(r.retryAfter ?? 0), Self.rateLimitFloor) : nil
    }

    /// Answers dropped because the settings changed while they were out (tests).
    public private(set) var stale = 0
    @ObservationIgnored private var generation = 0

    public static func state(_ r: HealthReport) -> ConnectionState {
        switch r.reason {
        case .ok: return .connected(model: r.model ?? "", milliseconds: r.milliseconds)
        case .password: return .signInRefused
        case .unreachable: return .unreachable
        case .http: return .http(r.message)
        case .blocked: return .passwordBlocked
        case .certificate:
            switch r.certificate {
            case let .changed(c)?: return .certificateChanged(c)
            case let .untrusted(a)?: return .approveCertificate(a)
            case nil: return .unreachable
            }
        }
    }

    /// A take's outcome is evidence too: it could not reach the app → ⊘ at once; it reached it → check again
    /// (the model and latency for the header) unless already connected.
    public func observe(_ phase: TakePhase) {
        switch phase {
        case .failed(.unreachable): set(.unreachable)
        case .failed(.wrongPassword):
            refusedAt = clock.now()
            set(.signInRefused)
        case let .failed(.certificateChanged(origin, pinned, now)):
            set(.certificateChanged(CertificateChange(origin: origin, pinned: pinned, now: now)))
        case let .failed(.untrustedCertificate(origin, spki, subject, notAfter)):
            set(.approveCertificate(CertificateApproval(origin: origin, fingerprint: spki, subject: subject, notAfter: notAfter)))
        case .failed(.plainPasswordBlocked): set(.passwordBlocked)
        case let .failed(.rateLimited(after)):
            limitedUntil = clock.now() + max(Double(after ?? 0), Self.rateLimitFloor)
        case .pasted, .copied, .pastedRaw, .copiedRaw, .cleanedCopied:
            if !state.isConnected { Task { await check() } }
        default: break
        }
    }

    /// Take the result of a Test run as the current state (no second request): `ServerTestRunner.onReport`.
    public func adopt(_ report: HealthReport) {
        lastChecked = clock.now()
        if report.ok { setServer(report.state) }
        noteRateLimit(report)
        let next = Self.state(report)
        if next == .signInRefused { refusedAt = clock.now() }
        set(next)
    }

    /// Test (or anything else that saw the server refuse the sign-in) tells the monitor: stop polling.
    public func noteSignInRefused() {
        refusedAt = clock.now()
        set(.signInRefused)
    }

    public func start() {
        guard loop == nil else { return }
        loop = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await self.tick()
                let wait = self.state.isConnected ? self.onlineInterval : self.offlineInterval
                await self.sleep(wait)
            }
        }
    }

    public func stop() {
        loop?.cancel()
        loop = nil
    }

    /// Settings changed the address or the password: ask again now.
    public func configChanged() {
        generation += 1
        refusedAt = nil
        set(.checking)
        Task { await check() }
    }

    private func setServer(_ s: ServerState?) {
        guard s != server else { return }
        server = s
        onServerState?(s)
    }

    private func set(_ s: ConnectionState) {
        guard s != state else { return }
        state = s
        if s != .signInRefused { refusedAt = nil }
        onChange?(s)
    }
}
