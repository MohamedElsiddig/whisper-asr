// #61a QA (independent verification): TextModelSync's ordering rules as a unit, the Cloud → LM Studio / Ollama
// switch, a pick of the current model, the 4 s `Saved` timer when picks follow each other, Refresh List, the
// password / token / Ollama-down / Built-in-refused states, and what the pop-up shows after "no answer". Fakes only
// (in-process FakeApp on 127.0.0.1; no live app, no LM Studio, no model call).
import DictateCore
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite("#61 QA: TextModelSync ordering")
struct TextModelSyncQATests {
    static let a = TextModelInfo(source: "lmstudio", model: "a", ready: true)

    @Test func aReadStartedBeforeOrDuringAWriteIsDropped() {
        let s = TextModelSync()
        let before = s.beginRead()
        #expect(before == 0 && s.accept(read: before))
        let w = s.beginWrite()
        #expect(s.beginRead() == -1, "a read while a write is pending is never applied")
        #expect(!s.accept(read: before), "nor is one that started before the write")
        #expect(s.finishWrite(w, .saved(Self.a), still: "") == .show(Self.a))
        #expect(!s.accept(read: before), "still stale after the write settled")
        let after = s.beginRead()
        #expect(after == 1 && s.accept(read: after))
    }

    @Test func onlyTheLatestPickIsApplied() {
        let s = TextModelSync()
        let one = s.beginWrite(), two = s.beginWrite()
        #expect(s.finishWrite(one, .saved(Self.a), still: "") == .drop, "older reply while the newer is pending")
        #expect(s.finishWrite(two, .noAnswer, still: "gemma") == .failed(.noAnswer(still: "gemma")))
        #expect(s.accept(read: s.beginRead()))
    }

    @Test func anOlderReplyThatComesLastReReads() {
        let s = TextModelSync()
        let one = s.beginWrite(), two = s.beginWrite()
        #expect(s.finishWrite(two, .saved(Self.a), still: "") == .show(Self.a))
        #expect(s.finishWrite(one, .busy, still: "") == .reread, "never shows the older (or its refusal)")
    }

    @Test func everyRefusalMapsToItsSentence() {
        let s = TextModelSync()
        #expect(s.finishWrite(s.beginWrite(), .wrongPassword, still: "") == .failed(.wrongPassword))
        #expect(s.finishWrite(s.beginWrite(), .busy, still: "") == .failed(.busy))
        #expect(s.finishWrite(s.beginWrite(), .refused("x"), still: "") == .failed(.other("x")))
        #expect(TextModelRefusal.noAnswer(still: "").sentence == "Not saved — Whisper ASR didn't answer.")
    }
}

@MainActor @Suite(.serialized) struct TextModelLoaderQATests {
    @MainActor final class Timers {
        var pending: [(Double, @MainActor () -> Void)] = []
    }

    func rig(clientPassword: String? = nil, _ change: (inout FakeApp.Script) -> Void = { _ in })
        async throws -> (FakeApp, DictateModel, CleanupInfoLoader, Timers) {
        let app = FakeApp()
        app.update {
            $0.textModelBody = TMData.body(TMData.menu["state"]!)
            $0.textModelLists = ["lmstudio": TMData.body(TMData.menu["lmstudio"]!),
                                 "ollama": #"{"source": "ollama", "running": true, "base_url": "http://host.docker.internal:11434/v1", "models": [{"id": "llama3.2:3b", "context_tokens": 131072, "size_bytes": 2000000000}]}"#]
            change(&$0)
        }
        let url = try await app.start()
        var cfg = DictateConfig()
        cfg.appURL = url
        cfg.password = clientPassword ?? app.script.password
        let m = sampleModel()
        let timers = Timers()
        let l = CleanupInfoLoader(model: m, client: { AppClient(config: cfg) }, after: { s, f in timers.pending.append((s, f)) })
        return (app, m, l, timers)
    }

    func puts(_ app: FakeApp) -> [[String: Any]] {
        app.requests(path: "/api/textmodel").filter { $0.method == "PUT" }.compactMap(\.json)
    }

    @Test(arguments: ["lmstudio", "ollama"]) func cloudToALocalModelWritesOnlySourceAndModel(_ source: String) async throws {
        let (app, m, l, _) = try await rig {
            $0.textModelBody = #"{"source": "cloud", "model": "gpt-4o-mini", "provider_id": "openai", "ready": true, "reason": null, "sources": [{"id": "cloud", "available": true}]}"#
        }
        defer { app.stop() }
        l.page(visible: true)
        await l.refresh()?.value
        #expect(m.textModel == .cloud && m.textModelLine.plain == "Cloud isn't used for dictation — pick a local model.")
        #expect(app.requests(path: "/api/textmodel/models").isEmpty, "a cloud choice asks no local list on page load")
        let model = source == "ollama" ? "llama3.2:3b" : "lfm3-1.7b"
        await l.setTextModel(.local(source: source, model: model))?.value
        let body = try #require(puts(app).first)
        #expect(body.count == 2 && body["source"] as? String == source && body["model"] as? String == model)
        #expect(m.textModelInfo?.source == source && m.textModel != .cloud, "the app is off Cloud")
        #expect(m.textModelPopup.tag == (source == "ollama" ? "Ollama" : nil) && !m.textModelPopup.warn)
        #expect(app.requests(path: "/api/textmodel/models").last?.query == "source=\(source)", "the new source's list")
    }

    @Test func pickingTheCurrentModelWritesNothing() async throws {
        let (app, m, l, _) = try await rig()
        defer { app.stop() }
        await l.refresh()?.value
        #expect(l.setTextModel(.local(source: "lmstudio", model: "gemma-4-26b-a4b-qat")) == nil)
        #expect(puts(app).isEmpty && m.textModelPhase == .idle)
    }

    @Test func aSecondSaveKeepsItsOwnFourSeconds() async throws {
        let (app, m, l, timers) = try await rig()
        defer { app.stop() }
        await l.refresh()?.value
        await l.setTextModel(.local(source: "lmstudio", model: "lfm3-1.7b"))?.value
        await l.setTextModel(.local(source: "lmstudio", model: "qwen3.5-4b-instruct"))?.value
        #expect(timers.pending.count == 2 && timers.pending.allSatisfy { $0.0 == TextModelPicker.savedSeconds })
        timers.pending[0].1()                  // the first pick's 4 s end while the second's still run
        #expect(m.textModelPhase == .saved(name: "qwen3.5-4b-instruct"))
        timers.pending[1].1()
        #expect(m.textModelPhase == .idle)
        #expect(puts(app).count == 2)
    }

    @Test func refreshListSkipsTheCacheForBothSourcesAndReReadsTheChoice() async throws {
        let (app, m, l, _) = try await rig()
        defer { app.stop() }
        l.page(visible: true)
        await l.refresh()?.value
        let gets = app.requests(path: "/api/textmodel").filter { $0.method == "GET" }.count
        let lists = app.requests(path: "/api/textmodel/models").count
        await l.refreshList()?.value
        let new = app.requests(path: "/api/textmodel/models").dropFirst(lists).map(\.query).sorted()
        #expect(new == ["source=lmstudio&refresh=1", "source=ollama&refresh=1"], "no extra cached list read")
        #expect(app.requests(path: "/api/textmodel").filter { $0.method == "GET" }.count == gets + 1)
        let rows = flat(m.textModelMenu)
        #expect(rows.contains(["header", "Ollama", "· localhost:11434"]))
        #expect(rows.contains(["item", "llama3.2:3b", "2.0 GB · 128K", "", "enabled"]))
    }

    @Test func aSavedBuiltinAsksNoLocalList() async throws {
        let (app, m, l, _) = try await rig {
            $0.textModelBody = #"{"source": "builtin", "model": "", "ready": true, "reason": null, "builtin": {"available": true, "model": "3.5-2b", "models": [{"key": "3.5-2b", "label": "Qwen3.5 2B", "installed": true}]}}"#
        }
        defer { app.stop() }
        l.page(visible: true)
        for _ in 0..<3 { await l.refresh()?.value }            // poll ticks
        #expect(app.requests(path: "/api/textmodel/models").isEmpty)
        #expect(m.textModelLine.plain == "On the worker · loads when a clean-up starts")
    }

    @Test func pollsWhileThePageIsHiddenAskNoList() async throws {
        let (app, _, l, _) = try await rig()
        defer { app.stop() }
        l.page(visible: true); l.page(visible: false)
        for _ in 0..<3 { await l.refresh()?.value }
        #expect(app.requests(path: "/api/textmodel/models").isEmpty)
    }

    @Test func aWrongPasswordIsWordedOnTheLineAndInTheMenu() async throws {
        let (app, m, l, _) = try await rig(clientPassword: "wrong") { $0.password = "right" }
        defer { app.stop() }
        l.page(visible: true)
        await l.refresh()?.value
        #expect(m.textModelLine.plain == "Can't read it — Whisper ASR refused the password. Check it in General.")
        #expect(m.textModelPopup.title == "—" && !m.textModelPopup.enabled)
        // the list answer for a wrong password (shown if the choice is known but the list is refused)
        var info = TMData.info
        info.status = .ready(model: info.model, source: "LM Studio")
        let lists: [String: TextModelListState] = ["lmstudio": .failed("wrong password")]
        #expect(TextModelPicker.line(status: info.status, info: info, lists: lists).plain
                == "Can't check LM Studio right now (wrong password).")
        #expect(flat(TextModelPicker.menu(info: info, lists: lists)).prefix(2) ==
                [["header", "LM Studio", "· can't check"], ["item", "Couldn't ask Whisper ASR (wrong password)", "", "", "disabled"]])
    }

    @Test func lmStudioWantsItsToken() {
        let info = TMData.info
        for auth in ["required", "refused"] {
            let p = TextModelProbe(source: "lmstudio", running: true, baseURL: "http://host.docker.internal:1234/v1", auth: auth)
            let lists: [String: TextModelListState] = ["lmstudio": .ready(p)]
            #expect(TextModelPicker.line(status: info.status, info: info, lists: lists).plain
                    == "LM Studio wants its token — set it in System → Text model.")
            #expect(TextModelPicker.popup(status: info.status, info: info, lists: lists).warn)
            let rows = flat(TextModelPicker.menu(info: info, lists: lists))
            #expect(rows[0] == ["header", "LM Studio", "· needs its token"])
            #expect(rows.contains(["item", "Qwen3.5 2B", "downloaded · 1.4 GB", "", "enabled"]), "Built-in still pickable")
        }
    }

    @Test func aSavedOllamaThatIsDownStaysVisibleAndWarns() {
        var info = TMData.info
        info.source = "ollama"; info.model = "llama3.2:3b"
        info.status = .ready(model: "llama3.2:3b", source: "Ollama")
        let lists: [String: TextModelListState] = ["lmstudio": .ready(TMData.lm), "ollama": .ready(TMData.ollamaDown)]
        let rows = flat(TextModelPicker.menu(info: info, lists: lists))
        #expect(rows.contains(["header", "Ollama", "· not running"]))
        #expect(TextModelPicker.line(status: info.status, info: info, lists: lists).plain
                == "Ollama isn't running — start it, or pick a Built-in model.")
        let p = TextModelPicker.popup(status: info.status, info: info, lists: lists)
        #expect(p.tag == "Ollama" && p.warn)
        #expect(!rows.contains { $0.count > 3 && $0[3] == "checked" && $0[1] == "gemma-4-26b-a4b-qat" }, "LM Studio model not checked")
    }

    @Test func builtinRowsTheWorkerRefusesAreNotPickable() throws {
        var info = TMData.info
        info.builtinModels[0].allowed = false
        var rows = TextModelPicker.menu(info: info, lists: [:]).compactMap { e -> TextModelMenuItem? in
            if case let .item(i) = e { return i } else { return nil }
        }
        let refused = try #require(rows.first { $0.title == "Qwen3.5 2B" })
        #expect(!refused.enabled && refused.choice == nil && refused.meta == "doesn't fit this Mac")
        info.builtinModels[0].allowed = true
        info.builtinAvailable = false
        rows = TextModelPicker.menu(info: info, lists: [:]).compactMap { e -> TextModelMenuItem? in
            if case let .item(i) = e { return i } else { return nil }
        }
        #expect(rows.first { $0.title == "Qwen3.5 2B" }?.choice == nil, "no Built-in worker: nothing to pick")
    }

    @Test func noAnswerOnAPickWhileTheAppIsGone() async throws {
        let (app, m, l, _) = try await rig()
        await l.refresh()?.value
        app.stop()
        await l.setTextModel(.local(source: "lmstudio", model: "lfm3-1.7b"))?.value
        #expect(m.textModelLine.plain == "Not saved — Whisper ASR didn't answer. Still using gemma-4-26b-a4b-qat.")
        // Spec ER: "back to the saved model" — also when the re-read after the refusal fails (QA-2, fixed).
        #expect(m.textModelPopup.title == "gemma-4-26b-a4b-qat")
    }

    @Test func aRefusalReReadsTheAppAndShowsItsValue() async throws {
        let (app, m, l, _) = try await rig { $0.textModelPutStatus = 409 }
        defer { app.stop() }
        await l.refresh()?.value
        // someone else changed the model meanwhile (console): the re-read after the refusal shows THAT, not a stale before
        app.update { $0.textModelBody = #"{"source": "lmstudio", "model": "qwen3.5-4b-instruct", "ready": true, "reason": null}"# }
        await l.setTextModel(.local(source: "lmstudio", model: "lfm3-1.7b"))?.value
        #expect(m.textModelPhase == .refused(.busy))
        #expect(m.textModelPopup.title == "qwen3.5-4b-instruct")
    }
}

@MainActor @Suite("#61 QA: status line right after a pick")
struct TextModelAfterPickQATests {
    @Test func theLineAfterPickingAnotherLMStudioModelInsideTheCacheWindow() {
        // QA-3 (fixed): the probe now carries every row's own `loaded` (from the one /api/v1 read) and a new saved
        // choice drops the app's 60 s cache, so the line after a pick is right at once.
        var info = TMData.info
        info.model = "lfm3-1.7b"
        info.status = .ready(model: "lfm3-1.7b", source: "LM Studio")
        let lists: [String: TextModelListState] = ["lmstudio": .ready(TMData.lm)]
        let line = TextModelPicker.line(status: info.status, info: info, lists: lists)
        #expect(line.plain == "Not loaded · LM Studio loads it on the first clean-up (a few seconds)")
    }
}
