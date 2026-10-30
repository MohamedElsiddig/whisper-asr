// #61a: the Text model pop-up's client side — GET /api/textmodel (whole), GET /api/textmodel/models, PUT
// /api/textmodel — against a fake transport, plus the shared vectors (dictate/testdata/textmodel.json). No network.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

@Suite("#61a text model picker: client + shared vectors")
struct TextModelPickerCoreTests {
    let v: [String: Any]
    init() throws { v = try TestData.json("textmodel.json") }

    func client(_ t: FakeTransport, password: String = "") -> AppClient {
        var c = DictateConfig()
        c.appURL = "http://127.0.0.1:9000"
        c.password = password
        return AppClient(config: c, transport: t)
    }

    static func choice(_ d: [String: Any]) -> TextModelChoice {
        if let k = d["builtin_model"] as? String { return .builtin(key: k) }
        return .local(source: d["source"] as! String, model: d["model"] as! String)
    }

    @Test func putBodiesAreTheConsolesPayloads() {
        for row in v["put_bodies"] as! [[String: Any]] {
            let c = Self.choice(row["choice"] as! [String: Any])
            #expect(String(decoding: c.body, as: UTF8.self) == row["body"] as! String, "\(c)")
        }
    }

    @Test func sizesAndContextsAsPrinted() {
        for pair in v["sizes"] as! [[Any]] {
            #expect(TextModelFormat.size(pair[0] as? Int) == pair[1] as? String, "\(pair)")
        }
        for pair in v["contexts"] as! [[Any]] {
            #expect(TextModelFormat.context(pair[0] as? Int) == pair[1] as? String, "\(pair)")
        }
        #expect(TextModelFormat.hostPort("http://host.docker.internal:1234/v1", fallback: "x") == "localhost:1234")
        #expect(TextModelFormat.hostPort("http://192.168.1.50:11434/v1", fallback: "x") == "192.168.1.50:11434")
        #expect(TextModelFormat.hostPort(nil, fallback: "localhost:1234") == "localhost:1234")
    }

    @Test func putAnswersAreClassified() {
        for row in v["put_answers"] as! [[String: Any]] {
            guard let status = row["status"] as? Int else { continue }
            let body = try! JSONSerialization.data(withJSONObject: row["body"] as! [String: Any])
            let a = AppClient.classifyTextModelPut(HTTPResponse(status: status, body: body))
            switch status {
            case 401: #expect(a == .wrongPassword)
            case 409:   // S1: the busy sentence for the worker's busy refusal, the app's own words otherwise
                let d = (row["body"] as! [String: Any])["detail"] as! String
                #expect(a == (d.contains("busy") ? .busy : .refused(d)), "\(d)")
            case 422: #expect(a == .refused("model must be a string"))
            default: #expect(a == .refused("the app answered HTTP \(status)"))
            }
        }
        // 200 without a state is not a save
        #expect(AppClient.classifyTextModelPut(HTTPResponse(status: 200, body: Data("{}".utf8))) == .noAnswer)
    }

    @Test func infoParsesTheWholeState() throws {
        let state = (v["menu"] as! [String: Any])["state"] as! [String: Any]
        let i = TextModelInfo.from(json: state)
        #expect(i.source == "lmstudio" && i.model == "gemma-4-26b-a4b-qat" && i.ready)
        #expect(i.builtinModels.map(\.key) == ["3.5-2b", "3.8-4b"] && i.builtinModels[0].sizeBytes == 1_400_000_000)
        #expect(i.builtinModels[0].pickable && !i.builtinModels[1].pickable)
        #expect(i.builtinKey == "3.5-2b" && i.builtinAvailable && i.cloudAvailable)
        #expect(i.status == .ready(model: "gemma-4-26b-a4b-qat", source: "LM Studio"))
        #expect(i.displayName == "gemma-4-26b-a4b-qat")
        #expect(i.isCurrent(.local(source: "lmstudio", model: "gemma-4-26b-a4b-qat")))
        #expect(!i.isCurrent(.builtin(key: "3.5-2b")))
        var b = i
        b.source = "builtin"
        #expect(b.displayName == "Qwen3.5 2B" && b.isCurrent(.builtin(key: "3.5-2b")))
    }

    @Test func probeParsesSizesAndResidency() throws {
        let raw = (v["menu"] as! [String: Any])["lmstudio"] as! [String: Any]
        let p = try #require(TextModelProbe.from(json: raw))
        #expect(p.running && p.models.count == 3 && p.models[0].sizeBytes == 15_600_000_000)
        #expect(p.isLoaded("gemma-4-26b-a4b-qat") == true, "from the residency answer")
        #expect(p.isLoaded("lfm3-1.7b") == false, "#61c W3: every row's own state")
        #expect(p.models[1].contextIsMax && !p.models[0].contextIsMax)
        // a bool is never a size
        let odd = TextModelProbe.from(json: ["source": "lmstudio", "running": true,
                                             "models": [["id": "x", "size_bytes": true, "context_tokens": -1]]])
        #expect(odd?.models.first?.sizeBytes == nil && odd?.models.first?.contextTokens == nil)
    }

    @Test func requestsCarryThePasswordAndTheQuery() async throws {
        let state = (v["menu"] as! [String: Any])["state"] as! [String: Any]
        let list = (v["menu"] as! [String: Any])["lmstudio"] as! [String: Any]
        let stateBody = try JSONSerialization.data(withJSONObject: state)
        let listBody = try JSONSerialization.data(withJSONObject: list)
        let t = FakeTransport { req throws(TransportError) in
            switch (req.method, req.url.path) {
            case ("GET", "/api/textmodel"), ("PUT", "/api/textmodel"): return HTTPResponse(status: 200, body: stateBody)
            case ("GET", "/api/textmodel/models"): return HTTPResponse(status: 200, body: listBody)
            default: return HTTPResponse(status: 404, body: Data())
            }
        }
        let c = client(t, password: "s3cret")
        guard case let .info(i) = await c.textModelInfo() else { Issue.record("no info"); return }
        #expect(i.model == "gemma-4-26b-a4b-qat")
        #expect(await c.textModelStatus() == .ready(model: "gemma-4-26b-a4b-qat", source: "LM Studio"))
        guard case let .probe(p) = await c.textModelList(source: "lmstudio", refresh: true) else { Issue.record("no list"); return }
        #expect(p.models.count == 3)
        #expect(await c.setTextModel(.local(source: "lmstudio", model: "lfm3-1.7b")) == .saved(i))
        let reqs = t.requests
        #expect(reqs.allSatisfy { $0.headers["Authorization"] == "Bearer s3cret" })
        let l = try #require(reqs.first { $0.url.path == "/api/textmodel/models" })
        #expect(l.url.query == "source=lmstudio&refresh=1" && l.timeout == AppClient.textModelListTimeout)
        let put = try #require(reqs.first { $0.method == "PUT" })
        #expect(String(decoding: put.body, as: UTF8.self) == #"{"model":"lfm3-1.7b","source":"lmstudio"}"#)
        #expect(put.headers["Content-Type"] == "application/json")
    }

    @Test func failuresAreWordedNotThrown() async {
        let down = FakeTransport { _ throws(TransportError) in throw TransportError("timed out") }
        #expect(await client(down).textModelInfo() == .unknown("the app didn't answer"))
        #expect(await client(down).textModelList(source: "lmstudio") == .failed("the app didn't answer"))
        #expect(await client(down).setTextModel(.builtin(key: "3.5-2b")) == .noAnswer)
        let locked = FakeTransport(routes: ["/api/textmodel": HTTPResponse(status: 401, body: Data()),
                                            "/api/textmodel/models": HTTPResponse(status: 401, body: Data())])
        #expect(await client(locked).textModelInfo() == .unknown("wrong password"))
        #expect(await client(locked).textModelList(source: "ollama") == .failed("wrong password"))
        #expect(await client(locked).setTextModel(.builtin(key: "3.5-2b")) == .wrongPassword)
        let old = FakeTransport(routes: [:])
        #expect(await client(old).textModelList(source: "lmstudio") == .failed("the app answered HTTP 404"))
    }
}
