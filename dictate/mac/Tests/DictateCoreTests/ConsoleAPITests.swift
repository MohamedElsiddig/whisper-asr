// P12 S4: the console API client against dictate/testdata/console/history.json and the in-process FakeApp.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

/// Poll until `cond` or ~5 s.
func waitFor(_ cond: @Sendable () -> Bool) async -> Bool {
    for _ in 0..<500 { if cond() { return true }; try? await Task.sleep(nanoseconds: 10_000_000) }
    return cond()
}

@Suite("console API client", .serialized)
struct ConsoleAPITests {
    static func vectors() throws -> [String: Any] { try TestData.json("console/history.json") }

    func api(_ url: String, password: String = "", transport: any HTTPTransport = URLSessionTransport()) -> ConsoleAPI {
        ConsoleAPI(appURL: url, password: password, clientID: "mac-test", transport: transport)
    }

    @Test func queryVectors() throws {
        for v in try Self.vectors()["queries"] as! [[String: Any]] {
            let f = v["filters"] as! [String: Any]
            var q = JobsQuery()
            q.q = f["q"] as? String ?? ""
            q.status = f["status"] as? String ?? ""
            q.language = f["language"] as? String ?? ""
            q.since = f["since"] as? String ?? ""
            q.limit = f["limit"] as? Int ?? 0
            q.cursor = f["cursor"] as? String ?? ""
            q.source = f["source"] as? String ?? ""
            q.excludeSource = f["exclude_source"] as? String ?? ""
            let url = try api("http://127.0.0.1:9000").url("/api/jobs", q.items)
            #expect((url.query ?? "") == (v["query"] as! String), Comment(rawValue: v["name"] as! String))
        }
    }

    @Test func rowVectors() throws {
        for v in try Self.vectors()["rows"] as! [[String: Any]] {
            let name = Comment(rawValue: v["name"] as! String)
            let data = try JSONSerialization.data(withJSONObject: v["job"]!)
            let job: ConsoleJob = try ConsoleAPI.decode(data)
            let want = v["want"] as! [String: Any]
            #expect(job.title == want["title"] as! String, name)
            #expect(job.subLine == want["subLine"] as? String, name)
            #expect(job.duration == want["duration"] as! String, name)
            #expect(job.dateLabel(in: TimeZone(identifier: "UTC")!) == want["date"] as! String, name)
            #expect(job.languageWord == want["language"] as! String, name)
            #expect(job.modelWord == want["model"] as! String, name)
            #expect(job.sourceWord == want["source"] as! String, name)
            #expect(job.speed == want["speed"] as! String, name)
            #expect(job.statusWord == want["status"] as! String, name)
        }
    }

    @Test func healthAndSettingsAreRead() async throws {
        let app = FakeApp()
        app.update {
            $0.healthBody = #"""
            {"status": "healthy", "error": null, "app": {"version": "0.1.0", "api": 1, "uptime_sec": 5},
             "features": {"builtin_text_model": true, "text_model_source": "builtin"},
             "worker": {"online": true, "device": "mlx", "model": "large-v3-turbo", "loaded_model": null, "dtype": "f16"},
             "queue": {"waiting": 2, "running": 1}, "limits": {"max_upload_mb": 500}}
            """#
        }
        let url = try await app.start()
        defer { app.stop() }
        let h = try await api(url).health()
        #expect(h.status == "healthy" && h.app?.api == 1 && h.app?.version == "0.1.0")
        #expect(h.worker?.online == true && h.worker?.device == "mlx" && h.worker?.model == "large-v3-turbo")
        #expect(h.queue?.waiting == 2 && h.limits?.maxUploadMb == 500)
        #expect(h.features == ["builtin_text_model": true], "string-valued flags are left out")
        let s = try await api(url).settings()
        #expect(s.accessPasswordSet == true && s.defaultLanguage == "en")
    }

    @Test func basicAuthNoOriginClientIdOnWritesOnly() async throws {
        let app = FakeApp()
        app.update { $0.consolePassword = "s3cret" }
        let url = try await app.start()
        defer { app.stop() }
        let c = api(url, password: "s3cret")
        _ = try await c.jobs()
        try await c.delete("job-1")
        _ = try await c.retry("job-1")
        let reqs = app.requests
        #expect(reqs.count == 3)
        for r in reqs {
            #expect(r.header("origin") == nil, "native requests send no Origin")
            let basic = Data(base64Encoded: String((r.header("authorization") ?? "").dropFirst(6))).map { String(decoding: $0, as: UTF8.self) }
            #expect(basic?.hasSuffix(":s3cret") == true)
        }
        #expect(reqs[0].header("x-client-id") == nil)
        #expect(reqs[1].header("x-client-id") == "mac-test" && reqs[2].header("x-client-id") == "mac-test")
        #expect(reqs[1].method == "DELETE" && reqs[1].path == "/api/jobs/job-1" && reqs[2].path == "/api/jobs/job-1/retry")
        #expect(String(decoding: try await c.export("job-1", "txt").data, as: UTF8.self) == "hello transcript\n")
        #expect(app.requests.last?.path == "/api/jobs/job-1/export.txt")
    }

    @Test func statusIsATypedValue() async throws {
        let app = FakeApp()
        app.update { $0.consolePassword = "s3cret" }
        let url = try await app.start()
        defer { app.stop() }
        do { _ = try await api(url, password: "wrong").jobs(); Issue.record("expected 401") } catch { #expect(error == .http(status: 401, retryAfter: nil)) }
        app.update { $0.jobsStatus = 404; $0.consolePassword = "" }
        do { _ = try await api(url).jobs(); Issue.record("expected 404") } catch { #expect(error.status == 404) }
        app.update { $0.extraHeaders = ["Retry-After": "30"]; $0.jobsStatus = 429 }
        do { _ = try await api(url).jobs(); Issue.record("expected 429") } catch { #expect(error == .http(status: 429, retryAfter: 30)) }
        app.update { $0.jobsStatus = 200; $0.jobsBody = "not json" }
        do { _ = try await api(url).jobs(); Issue.record("expected badReply") } catch { #expect(error == .badReply("JobPage")) }
    }

    @Test func aPinMismatchStopsBeforeAnyByteIsSent() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let store = TrustStore()
        let origin = "https://gpu-laptop.local:8443"
        store.load(pin: TLSVectors.fp(TLSVectors.a), for: origin)
        let tls = TLSGateTransport(inner: HostMapTransport(map: [origin: url]), trust: store, presented: TLSVectors.b)
        do { _ = try await api(origin, password: "pw", transport: tls).health(); Issue.record("expected a stop") } catch {
            #expect(error == .certificate(.changed(CertificateChange(origin: origin, pinned: TLSVectors.fp(TLSVectors.a), now: TLSVectors.fp(TLSVectors.b)))))
        }
        #expect(tls.requestsSent == 0 && app.requests.isEmpty)
    }

    @Test func thePasswordNeverGoesOverPlainHttpToAnotherMachine() async throws {
        let c = ConsoleAPI(appURL: "http://192.168.1.50:9000", password: "pw", clientID: "mac-test")
        do { _ = try await c.health(); Issue.record("expected blocked") } catch { #expect(error == .blocked(origin: "http://192.168.1.50:9000")) }
    }

    // MARK: change feed

    @Test func parserHandlesNamesCommentsMultilineDataAndCRLF() {
        var p = SSEParser()
        var out: [SSEEvent] = []
        for b in Array(": keepalive\n\nevent: job\r\ndata: {\"a\":\ndata: 1}\r\n\r\ndata: bare\n\nevent: x\n\n".utf8) { if let e = p.feed(b) { out.append(e) } }
        #expect(out == [SSEEvent(name: "job", data: "{\"a\":\n1}"), SSEEvent(name: "message", data: "bare")], "an event with no data is not delivered")
    }

    @Test func eventsDecode() {
        func e(_ n: String, _ d: String) -> ConsoleEvent { ConsoleEvent(SSEEvent(name: n, data: d)) }
        #expect(e("hello", #"{"boot": "b", "versions": {}}"#) == .hello)
        #expect(e("change", #"{"topic": "meetings", "v": 3, "boot": "b", "origin": "mac-1"}"#) == .change(topic: "meetings", origin: "mac-1"))
        #expect(e("change", #"{"topic": "auth", "v": 3, "origin": null}"#) == .change(topic: "auth", origin: nil))
        #expect(e("job_deleted", #"{"id": "j9"}"#) == .jobDeleted(id: "j9"))
        #expect(e("health", "{}") == .health)
        #expect(e("job", #"{"id": "j1", "filename": "a.wav", "source": "upload", "status": "running", "created_at": "2026-11-09T14:05:00Z"}"#).isJob("j1"))
        #expect(e("job", "garbage") == .other && e("nope", "{}") == .other)
    }

    @Test func feedIsHttpsOrThisMacOnly() {
        #expect(SSEClient.allowed(URL(string: "https://gpu-laptop.local:8443/api/events")!))
        #expect(SSEClient.allowed(URL(string: "http://127.0.0.1:9000/api/events")!))
        #expect(!SSEClient.allowed(URL(string: "http://192.168.1.50:9000/api/events")!))
        #expect(!SSEClient.allowed(URL(string: "http://gpu-laptop.local:9000/api/events")!))
    }

    @Test func feedRefusedOverPlainRemoteHttp() async {
        let err = await SSEClient(trust: TrustStore()).run(URL(string: "http://192.168.1.50:9000/api/events")!, authorization: "Basic eA==",
                                                           onConnect: {}, onDrop: {}, onEvent: { _ in })
        #expect(err == .blocked(origin: "http://192.168.1.50:9000"))
    }

    @Test func feedDeliversEventsAndReconnectsWhenTheStreamEnds() async throws {
        let app = FakeApp()
        app.update { $0.consolePassword = "pw" }
        let url = try await app.start()
        defer { app.stop() }
        let got = LockedBox<[SSEEvent]>([])
        let connects = LockedBox(0)
        let c = SSEClient(trust: TrustStore())
        let auth = api(url, password: "pw").authorization
        let run = Task { await c.run(URL(string: url + "/api/events")!, authorization: auth, retry: 0.05, onConnect: { connects.mutate { $0 += 1 } },
                                     onDrop: {}, onEvent: { e in got.mutate { $0.append(e) } }) }
        let reconnected = await waitFor { app.requests(path: "/api/events").count >= 3 && got.value.count >= 3 }
        run.cancel()
        #expect(reconnected)
        #expect(got.value.first == SSEEvent(name: "hello", data: #"{"boot": "b1", "versions": {}}"#))
        #expect(connects.value >= 3)
        #expect(app.requests(path: "/api/events").allSatisfy { $0.header("origin") == nil && $0.header("authorization")?.hasPrefix("Basic ") == true })
        #expect(await run.value == nil, "cancelled, not an error")
    }

    @Test func feedStopsOnA401() async throws {
        let app = FakeApp()
        app.update { $0.consolePassword = "pw" }
        let url = try await app.start()
        defer { app.stop() }
        let err = await SSEClient(trust: TrustStore()).run(URL(string: url + "/api/events")!, authorization: "Basic eDp3cm9uZw==", retry: 0.05,
                                                           onConnect: {}, onDrop: {}, onEvent: { _ in })
        #expect(err == .http(status: 401, retryAfter: nil))
        #expect(app.requests(path: "/api/events").count == 1, "no retry loop on a refused password")
    }
}

extension ConsoleEvent {
    func isJob(_ id: String) -> Bool { if case let .job(j) = self { return j.id == id }; return false }
}
