// Whisper Dictate (macOS) — is the app answering? `GET /api/health` (AppClient.health) when the app starts, every
// 30 s while it answers, every 10 s while it does not, on Try Again / Test Connection, and after a take that could
// not reach it. Drives the ⊘ icon, the menu's `Can't reach the app` block and Settings' connection chip.
import DictateCore
import Foundation
import Observation

@MainActor @Observable public final class ConnectionMonitor {
    public private(set) var state: ConnectionState = .unknown
    public private(set) var checks = 0
    public private(set) var lastChecked: Double? = nil

    @ObservationIgnored public var config: @MainActor () -> DictateConfig
    @ObservationIgnored public var onChange: (@MainActor (ConnectionState) -> Void)? = nil
    @ObservationIgnored private let transport: any HTTPTransport
    @ObservationIgnored private let clock: any TakeClock
    @ObservationIgnored public let onlineInterval: Double
    @ObservationIgnored public let offlineInterval: Double
    @ObservationIgnored private var loop: Task<Void, Never>? = nil
    @ObservationIgnored private var inFlight = false

    public init(config: @escaping @MainActor () -> DictateConfig, transport: any HTTPTransport = URLSessionTransport.shared,
                clock: any TakeClock = SystemClock(), onlineInterval: Double = 30, offlineInterval: Double = 10) {
        self.config = config
        self.transport = transport
        self.clock = clock
        self.onlineInterval = onlineInterval
        self.offlineInterval = offlineInterval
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
            let report = await AppClient(config: config(), transport: transport).health(clock: clock)
            checks += 1
            guard gen == generation else { stale += 1; continue }
            lastChecked = clock.now()
            set(Self.state(report))
            return
        }
    }

    /// Answers dropped because the settings changed while they were out (tests).
    public private(set) var stale = 0
    @ObservationIgnored private var generation = 0

    public static func state(_ r: HealthReport) -> ConnectionState {
        switch r.reason {
        case .ok: return .connected(model: r.model ?? "", milliseconds: r.milliseconds)
        case .password: return .wrongPassword
        case .unreachable: return .unreachable
        case .http: return .http(r.message)
        }
    }

    /// A take's outcome is evidence too: it could not reach the app → ⊘ at once; it reached it → check again
    /// (the model and latency for the header) unless already connected.
    public func observe(_ phase: TakePhase) {
        switch phase {
        case .failed(.unreachable): set(.unreachable)
        case .failed(.wrongPassword): set(.wrongPassword)
        case .pasted, .copied, .pastedRaw, .copiedRaw, .cleanedCopied:
            if !state.isConnected { Task { await check() } }
        default: break
        }
    }

    public func start() {
        guard loop == nil else { return }
        loop = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await self.check()
                let wait = self.state.isConnected ? self.onlineInterval : self.offlineInterval
                try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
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
        set(.checking)
        Task { await check() }
    }

    private func set(_ s: ConnectionState) {
        guard s != state else { return }
        state = s
        onChange?(s)
    }
}
