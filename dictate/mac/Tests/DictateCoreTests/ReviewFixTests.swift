// Code-review round on G1-S1 (W2, S2, S5, S7, S9 and the chord pairs vector).
@testable import DictateCore
import Foundation
import Testing

@Suite("review fixes")
struct ReviewFixTests {
    func prompt(_ s: String) -> String {
        AppClient.vocabularyPrompt(from: try! JSONSerialization.jsonObject(with: Data(s.utf8)) as! [String: Any])
    }

    /// W2: Linux `str(term.get("term") or "")` and `term.get("enabled", True)` truthiness.
    @Test func vocabularyTermTypes() {
        #expect(prompt(#"{"terms": [{"term": null}, {"term": false}, {"term": true}, {"term": 0}, {"term": []}, {"term": {}}]}"#) == "")
        #expect(prompt(#"{"terms": [{"term": 42}, {"term": 1.5}, {"term": 2.0}, {"term": "SABIC"}]}"#) == "Names and terms: 42, 1.5, 2.0, SABIC")
        #expect(prompt(#"{"terms": [{"term": "A", "enabled": null}, {"term": "B", "enabled": 0}, {"term": "C", "enabled": ""}, {"term": "D", "enabled": 1}, {"term": "E", "enabled": "yes"}, {"term": "F"}]}"#)
                == "Names and terms: D, E, F")
        #expect(prompt(#"{"on": null, "terms": [{"term": "A"}]}"#) == "", "on: null is falsy like Linux")
        #expect(prompt(#"{"on": 0, "terms": [{"term": "A"}]}"#) == "")
        #expect(prompt(#"{"on": 1, "terms": [{"term": "A"}]}"#) == "Names and terms: A")
    }

    /// S5: keyed by APP_URL + password; a fetch for another app never fills this one.
    @Test func vocabularyCacheIsKeyedByAppAndPassword() async {
        let clock = FakeClock()
        let t = FakeTransport { req throws(TransportError) in
            let name = req.url.port == 9000 ? "Nine" : "Eight"
            let who = req.headers["Authorization"] == nil ? "" : "Auth"
            return json(200, #"{"terms": [{"term": ""# + name + who + #""}]}"#)
        }
        func client(_ url: String, _ pw: String = "") -> AppClient {
            var c = DictateConfig(); c.appURL = url; c.password = pw
            return AppClient(config: c, transport: t)
        }
        let cache = VocabularyCache(maxAge: 30, clock: clock)
        #expect(await cache.current(client("http://127.0.0.1:9000")) == "Names and terms: Nine")
        #expect(await cache.current(client("http://127.0.0.1:8010")) == "Names and terms: Eight", "new app: refetched")
        #expect(await cache.current(client("http://127.0.0.1:8010", "pw")) == "Names and terms: EightAuth", "new password: refetched")
        #expect(await cache.current(client("http://127.0.0.1:8010", "pw")) == "Names and terms: EightAuth")
        #expect(t.requests.count == 3)
        await cache.invalidate()
        _ = await cache.current(client("http://127.0.0.1:8010", "pw"))
        #expect(t.requests.count == 4, "invalidate forces the next fetch")
    }

    /// S2: one line per event, the password scrubbed first.
    @Test func logLinesAreSingleLine() {
        let line = DictateLog.line("a\nb\r\nc pw", secret: "pw")
        #expect(line.hasSuffix(" a b  c ***\n") && line.filter { $0 == "\n" }.count == 1)
        #expect(DictateLog.singleLine("x\ry\nz") == "x y z")
    }

    /// S7: the bulk path writes exactly the per-sample little-endian bytes.
    @Test func bulkWAVMatchesPerSample() {
        let samples: [Int16] = (0..<10_000).map { Int16(truncatingIfNeeded: $0 &* 7919) }
        let d = WAV.encode(samples: samples)
        var expected = Data()
        for s in samples { withUnsafeBytes(of: s.littleEndian) { expected.append(contentsOf: $0) } }
        #expect(d.count == 44 + 20_000 && d[44...] == expected[...])
    }

    /// S9 + the shared `pairs` vector: one Carbon hot key for both shortcuts is refused.
    @Test func chordPairs() throws {
        let chords = try TestData.json("chords.json")
        for p in chords["pairs"] as! [[String: Any]] {
            let d = p["dictate"] as! String, t = p["translate"] as! String
            let ok = (try? Chord.parsePair(dictate: d, translate: t)) != nil
            #expect(ok == p["mac_ok"] as! Bool, "\(d) / \(t)")
        }
        do { _ = try Chord.parsePair(dictate: "F13", translate: "Print"); Issue.record("F13/Print must clash") } catch {
            #expect(error.description.contains("same key on a Mac"))
        }
        #expect(try Chord.parse("F13").sameHotKey(as: Chord.parse("Print")))
    }

    @Test func shortcutsStateNeverRegistersOneKeyTwice() {
        func state(_ json: String) -> ShortcutsState { ShortcutsState.parse(Data(json.utf8)) }
        let clash = state(#"{"chords": {"dictate": "F13", "translate": "Print"}}"#).resolved()
        #expect(clash.dictate.display == "F13" && clash.translate?.display == "⌃⌥T", "translate falls back to its default")
        let both = state(#"{"chords": {"dictate": "Ctrl+Alt+T", "translate": "alt+ctrl+t"}}"#).resolved()
        #expect(both.dictate.display == "⌃⌥T" && both.translate == nil, "even the default clashes: no translate key")
        let fine = state("{}").resolved()
        #expect(fine.dictate.display == "⌃⌥D" && fine.translate?.display == "⌃⌥T")
    }

    @Test func workerOfflineWordingIsLinuxs() {
        #expect(DictateError.workerOffline(detail: "").message
                == "the app has no transcription worker online — is the GPU worker up? (make status)")
    }
}
