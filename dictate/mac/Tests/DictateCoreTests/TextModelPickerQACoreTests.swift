// #61a/#61c QA (independent verification): edge cases of the text model client the implementer's tests do not
// reach — null-safe parsing of odd answers, the refusal mapping for 403 / non-JSON / proxy pages, the PUT body for
// every source (never cloud, never provider_id) and size formatting at the boundaries. Fake transport only.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

@Suite("#61 QA: text model client edge cases")
struct TextModelPickerQACoreTests {
    func client(_ t: FakeTransport) -> AppClient {
        var c = DictateConfig()
        c.appURL = "http://127.0.0.1:9000"
        return AppClient(config: c, transport: t)
    }

    @Test func putBodiesNeverCarryCloudOrProviderId() throws {
        let picks: [TextModelChoice] = [.local(source: "lmstudio", model: "a"), .local(source: "ollama", model: "llama3.2:3b"),
                                        .builtin(key: "3.5-2b")]
        for c in picks {
            let o = try #require(try JSONSerialization.jsonObject(with: c.body) as? [String: String])
            #expect(o["provider_id"] == nil && o["source"] != "cloud" && o["cloud_allowed"] == nil, "\(c)")
            switch c {
            case let .local(s, m): #expect(o == ["source": s, "model": m])
            case let .builtin(k): #expect(o == ["source": "builtin", "builtin_model": k])
            }
        }
        // a model id with quotes / slashes / unicode is JSON-escaped, not spliced
        let odd = TextModelChoice.local(source: "lmstudio", model: #"mlx/"q"\é"#)
        let o = try #require(try JSONSerialization.jsonObject(with: odd.body) as? [String: String])
        #expect(o["model"] == #"mlx/"q"\é"#)
    }

    @Test func putRefusalsAreMappedForEveryStatus() {
        func a(_ s: Int, _ body: String) -> TextModelPutAnswer {
            AppClient.classifyTextModelPut(HTTPResponse(status: s, body: Data(body.utf8)))
        }
        #expect(a(403, #"{"detail": "cross-origin request refused"}"#) == .refused("cross-origin request refused"))
        #expect(a(403, "") == .refused("the app answered HTTP 403"))
        // review S1 (fix round): the busy sentence for a busy (or wordless) 409; any other 409 keeps the app's words
        #expect(a(409, #"{"detail": "anything"}"#) == .refused("anything"))
        #expect(a(409, #"{"detail": "The worker is busy with a job."}"#) == .busy)
        #expect(a(409, "") == .busy)
        #expect(a(502, "<html>Bad Gateway</html>") == .refused("the app answered HTTP 502"))
        #expect(a(200, "<html>not json</html>") == .noAnswer)
        #expect(a(200, #"{"source": 5}"#) == .noAnswer)
        #expect(a(401, #"{"detail": "password"}"#) == .wrongPassword)
    }

    @Test func getAndListWordOddAnswers() async {
        let t = FakeTransport(routes: ["/api/textmodel": HTTPResponse(status: 403, body: Data("{}".utf8)),
                                       "/api/textmodel/models": HTTPResponse(status: 200, body: Data(#"{"running": true}"#.utf8))])
        #expect(await client(t).textModelInfo() == .unknown("the app answered HTTP 403"))
        // a list without `source` is not a probe
        #expect(await client(t).textModelList(source: "lmstudio") == .failed("the app answered HTTP 200"))
        let html = FakeTransport(routes: ["/api/textmodel": HTTPResponse(status: 200, body: Data("<html/>".utf8))])
        #expect(await client(html).textModelInfo() == .unknown("the app answered HTTP 200"))
    }

    @Test func infoIsNullSafe() {
        let i = TextModelInfo.from(json: [
            "source": "builtin", "model": NSNull(), "ready": "yes",
            "builtin": ["available": true, "model": "k", "models": [
                ["key": "", "label": "empty key"], ["id": "only-id", "installed": true, "size_bytes": -3],
                ["key": "k", "label": "", "installed": true, "size_bytes": 1.5, "allowed": NSNull()], "garbage", 7]],
            "sources": [["id": "cloud"], "x"]])
        #expect(i.model == "" && !i.ready && !i.cloudAvailable)
        #expect(i.builtinModels.map(\.key) == ["only-id", "k"])
        #expect(i.builtinModels[0].sizeBytes == nil && i.builtinModels[1].sizeBytes == nil)
        #expect(i.builtinModels[1].label == "k" && i.builtinModels[1].allowed == nil && i.builtinModels[1].pickable)
        #expect(i.displayName == "k")
        // an empty object still parses (source defaults to LM Studio)
        let e = TextModelInfo.from(json: [:])
        #expect(e.source == "lmstudio" && e.model == "" && e.builtinModels.isEmpty)
    }

    @Test func probeIsNullSafeAndReadsTheTokenAnswer() throws {
        #expect(TextModelProbe.from(json: ["running": true]) == nil)
        let p = try #require(TextModelProbe.from(json: [
            "source": "lmstudio", "running": "yes", "detail": "", "models": [["id": ""], ["name": "x"], ["id": "m", "size_bytes": "9",
            "context_tokens": 1.5, "loaded": "no"]], "residency": ["auth": "required", "loaded": NSNull()]]))
        #expect(!p.running && p.detail == nil && p.models.map(\.id) == ["m"])
        #expect(p.models[0].sizeBytes == nil && p.models[0].contextTokens == nil && p.models[0].loaded == nil)
        #expect(p.auth == "required" && p.residencyLoaded == nil)
    }

    @Test func sizeBoundaries() {
        #expect(TextModelFormat.size(1) == "1 MB")
        #expect(TextModelFormat.size(499_999) == "1 MB")
        #expect(TextModelFormat.size(1_000_000_000) == "1.0 GB")
        #expect(TextModelFormat.size(-1) == nil)
        #expect(TextModelFormat.size(Int.max) != nil)
        #expect(TextModelFormat.context(1023) == "1023" && TextModelFormat.context(1024) == "1K")
        #expect(TextModelFormat.context(0) == nil)
        // QA-1 (fixed in the #61 fix round): just under 1 GB rounds up to `1.0 GB`, never `1000 MB`.
        #expect(TextModelFormat.size(999_600_000) == "1.0 GB")
        #expect(TextModelFormat.size(999_400_000) == "999 MB")
    }
}
