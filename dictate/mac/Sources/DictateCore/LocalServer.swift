// P12 S8 — start this Mac's own app container when it is down (docs/plans/P12-DESKTOP-PLAN.md §3.3). Only `docker start <container>`:
// no compose, no build, no `.env`, so it can never bypass `make redeploy-app`'s config. The process runner is injectable.
import Foundation

public struct ProcessResult: Equatable, Sendable {
    /// nil = the program could not be run (or timed out and was killed).
    public var status: Int32?
    public var output: String
    public init(status: Int32?, output: String = "") { self.status = status; self.output = output }
}

public protocol ProcessRunner: Sendable {
    func run(_ executable: String, _ arguments: [String]) async -> ProcessResult
}

/// Runs a real program, killing it after `timeout` (a Kiri socket that never answers must not hang the window).
public struct SystemProcessRunner: ProcessRunner {
    public var timeout: TimeInterval = 30
    public init() {}

    public func run(_ executable: String, _ arguments: [String]) async -> ProcessResult {
        await withCheckedContinuation { (k: CheckedContinuation<ProcessResult, Never>) in
            let p = Process()
            p.executableURL = URL(fileURLWithPath: executable)
            p.arguments = arguments
            let pipe = Pipe()
            p.standardOutput = pipe
            p.standardError = pipe
            p.terminationHandler = { done in
                let out = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                k.resume(returning: ProcessResult(status: done.terminationReason == .exit ? done.terminationStatus : nil, output: out))
            }
            do { try p.run() } catch { k.resume(returning: ProcessResult(status: nil, output: "\(error)")); return }
            DispatchQueue.global().asyncAfter(deadline: .now() + timeout) { if p.isRunning { p.terminate() } }
        }
    }
}

public struct LocalServer: Sendable {
    public enum Start: Equatable, Sendable {
        case started
        /// No such container: `make up` was never run here (ending 1).
        case notSetUp
        /// docker missing, Kiri not running, or no answer from it (ending 2).
        case kiriNotRunning
        /// The container exists but docker could not start it (port in use, daemon error): docker's own words, one line.
        case failed(String)
    }

    /// The compose `container_name`; `APP_CONTAINER` overrides it the way scripts/redeploy-app.sh does.
    public static let defaultContainer = "whisper-asr-app-1"

    public let docker: String?
    public let container: String
    public let runner: any ProcessRunner

    public init(docker: String?, container: String, runner: any ProcessRunner) {
        self.docker = docker
        self.container = container
        self.runner = runner
    }

    /// nil unless `appURL` is this Mac's own server (a remote or unparsable address is never started from here).
    public static func forThisMac(appURL: String, environment: [String: String] = ProcessInfo.processInfo.environment,
                                  home: String = NSHomeDirectory(), runner: any ProcessRunner = SystemProcessRunner(),
                                  fileExists: (String) -> Bool = { FileManager.default.isExecutableFile(atPath: $0) }) -> LocalServer? {
        guard ServerURL.parse(appURL) != nil, !ServerURL.isRemote(appURL) else { return nil }
        let docker = ["\(home)/.kiri/bin/docker", "/opt/homebrew/bin/docker", "/usr/local/bin/docker"].first(where: fileExists)
        let name = environment["APP_CONTAINER"].flatMap { $0.isEmpty ? nil : $0 } ?? defaultContainer
        return LocalServer(docker: docker, container: name, runner: runner)
    }

    /// A health check that failed to connect (not 401, a pin stop, or another HTTP answer).
    public static func isDown(_ e: ConsoleError) -> Bool { if case .unreachable = e { return true }; return false }

    /// What docker says when its daemon (Kiri's VM) is not there.
    static let daemonDown = ["cannot connect to the docker daemon", "is the docker daemon running", "error during connect",
                             "connection refused", "no such file or directory"]

    public func start() async -> Start {
        guard let docker else { return .kiriNotRunning }
        let r = await runner.run(docker, ["start", "--", container])
        if r.status == 0 { return .started }
        let out = r.output.lowercased()
        if r.status == nil || Self.daemonDown.contains(where: out.contains) { return .kiriNotRunning }
        if out.contains("no such container") { return .notSetUp }
        return .failed(String(DictateLog.singleLine(r.output).prefix(200)))
    }
}
