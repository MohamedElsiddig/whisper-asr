// #61a (approved 30 Oct): Settings → Clean up → Text model pop-up. The menu (variant A), the pop-up's face and the
// status line for every state of the spec, the shared menu vector, and the loader's ordering (a stale GET never
// overwrites a pick; only the latest pick's reply counts; a refusal re-reads) against the in-process fake app.
import DictateCore
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor enum TMData {
    static let vectors: [String: Any] = {
        let here = URL(fileURLWithPath: #filePath)     // …/dictate/mac/Tests/DictateUITests/TextModelPickerTests.swift
        let p = here.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("testdata/textmodel.json")
        return try! JSONSerialization.jsonObject(with: Data(contentsOf: p)) as! [String: Any]
    }()
    static var menu: [String: Any] { vectors["menu"] as! [String: Any] }
    static var info: TextModelInfo { TextModelInfo.from(json: menu["state"] as! [String: Any]) }
    static var lm: TextModelProbe { TextModelProbe.from(json: menu["lmstudio"] as! [String: Any])! }
    static var ollamaDown: TextModelProbe { TextModelProbe.from(json: menu["ollama"] as! [String: Any])! }
    static func body(_ o: Any) -> String { String(decoding: try! JSONSerialization.data(withJSONObject: o), as: UTF8.self) }
}

func flat(_ entries: [TextModelMenuEntry]) -> [[String]] {
    entries.map { e in
        switch e {
        case let .header(t, d, _): return ["header", t, d]
        case let .item(i): return ["item", i.title, i.fullMeta, i.checked ? "checked" : "", i.enabled ? "enabled" : "disabled"]
        case .separator: return ["separator"]
        case .refresh: return ["refresh"]
        case .moreOptions: return ["more"]
        }
    }
}

@MainActor @Suite("#61a text model pop-up: words and states")
struct TextModelPickerContentTests {
    let info = TMData.info
    var ready: [String: TextModelListState] { ["lmstudio": .ready(TMData.lm), "ollama": .ready(TMData.ollamaDown)] }

    @Test func sharedMenuVector() {
        let want = TMData.menu["expect"] as! [[String]]
        #expect(flat(TextModelPicker.menu(info: info, lists: ready)) == want)
        let line = TextModelPicker.line(status: info.status, info: info, lists: ready)
        #expect(line.plain == TMData.menu["status_line"] as! String && line.icon == .okDot)
    }

    @Test func pickingWritesTheConsolesChoice() {
        let items = TextModelPicker.menu(info: info, lists: ready).compactMap { e -> TextModelMenuItem? in
            if case let .item(i) = e { return i } else { return nil }
        }
        #expect(items.first { $0.title == "lfm3-1.7b" }?.choice == .local(source: "lmstudio", model: "lfm3-1.7b"))
        #expect(items.first { $0.title == "Qwen3.5 2B" }?.choice == .builtin(key: "3.5-2b"))
        #expect(items.first { $0.title == "Qwen3.8 4B" }?.choice == nil, "not downloaded: not pickable here")
        #expect(items.first { $0.id == "cloud" }?.choice == nil, "D3: never the cloud")
        #expect(items.first { $0.title == "gemma-4-26b-a4b-qat" }?.accessibilityHint == "loaded · 15.6 GB · 128K context")
    }

    @Test func ollamaAppearsOnlyWhenItAnswers() {
        let up = TextModelProbe(source: "ollama", running: true, models: [TextModelListed(id: "llama3.2:3b", contextTokens: 131072)],
                                baseURL: "http://host.docker.internal:11434/v1")
        let rows = flat(TextModelPicker.menu(info: info, lists: ["lmstudio": .ready(TMData.lm), "ollama": .ready(up)]))
        #expect(rows.contains(["header", "Ollama", "· localhost:11434"]))
        #expect(rows.contains(["item", "llama3.2:3b", "128K", "", "enabled"]))
        #expect(!flat(TextModelPicker.menu(info: info, lists: ready)).contains { $0.count > 1 && $0[1] == "Ollama" })
        #expect(!flat(TextModelPicker.menu(info: info, lists: ["ollama": .loading(previous: nil)])).contains { $0.count > 1 && $0[1] == "Ollama" })
    }

    @Test func loadingTheList() {
        let rows = TextModelPicker.menu(info: info, lists: ["lmstudio": .loading(previous: nil)])
        #expect(rows.first == .header(title: "LM Studio", detail: "· localhost:1234", spinner: true))
        #expect(flat(rows)[1] == ["item", "gemma-4-26b-a4b-qat", "", "checked", "enabled"], "the saved model stays checked")
        #expect(flat(rows)[2] == ["item", "Looking for models…", "", "", "disabled"])
        let line = TextModelPicker.line(status: info.status, info: info, lists: ["lmstudio": .loading(previous: nil)])
        #expect(line.plain == "Looking for models in LM Studio…" && line.icon == .spinner)
        // a refresh keeps the old list visible with a spinner
        let again = TextModelPicker.menu(info: info, lists: ["lmstudio": .loading(previous: TMData.lm)])
        #expect(again.first == .header(title: "LM Studio", detail: "· localhost:1234", spinner: true) && flat(again).count > 10)
    }

    @Test func lmStudioNotRunning() {
        let down = TextModelProbe(source: "lmstudio", running: false, baseURL: "http://host.docker.internal:1234/v1")
        let lists: [String: TextModelListState] = ["lmstudio": .ready(down)]
        let rows = flat(TextModelPicker.menu(info: info, lists: lists))
        #expect(rows[0] == ["header", "LM Studio", "· not running"])
        #expect(rows[1] == ["item", "No answer from localhost:1234", "", "", "disabled"])
        #expect(rows.contains(["item", "Qwen3.5 2B", "downloaded · 1.4 GB", "", "enabled"]), "Built-in still pickable")
        #expect(TextModelPicker.line(status: info.status, info: info, lists: lists).plain
                == "LM Studio isn't running — start it, or pick a Built-in model.")
        let p = TextModelPicker.popup(status: info.status, info: info, lists: lists)
        #expect(p.warn && p.title == "gemma-4-26b-a4b-qat" && p.enabled)
    }

    @Test func notLoadedAndBeingLoaded() {
        var p = TMData.lm
        p.residencyLoaded = false
        var i = info
        i.model = "lfm3-1.7b"
        p.residencyModel = "lfm3-1.7b"
        let lists: [String: TextModelListState] = ["lmstudio": .ready(p)]
        #expect(TextModelPicker.line(status: i.status, info: i, lists: lists).plain
                == "Not loaded · LM Studio loads it on the first clean-up (a few seconds)")
        let since = Date(timeIntervalSince1970: 100)
        let ld = TextModelPicker.line(status: i.status, info: i, lists: lists, cleaningUpSince: since)
        #expect(ld.icon == .spinner && ld.live && ld.loadingSince == since)
        #expect(ld.plain == "Loading into LM Studio… · the first clean-up waits for it")
    }

    @Test func savingSavedAndRefusals() {
        let saving = TextModelPhase.saving(.local(source: "lmstudio", model: "lfm3-1.7b"), name: "lfm3-1.7b")
        let p = TextModelPicker.popup(status: info.status, info: info, lists: ready, phase: saving)
        #expect(p.title == "lfm3-1.7b" && !p.enabled)
        #expect(TextModelPicker.line(status: info.status, info: info, lists: ready, phase: saving).plain == "Saving…")
        // the pending pick is the checked one in the menu
        let rows = flat(TextModelPicker.menu(info: info, lists: ready, phase: saving))
        #expect(rows.contains(["item", "lfm3-1.7b", "1.2 GB · 32K", "checked", "enabled"]))
        #expect(!rows.contains { $0.count > 3 && $0[1] == "gemma-4-26b-a4b-qat" && $0[3] == "checked" })
        let ok = TextModelPicker.line(status: info.status, info: info, lists: ready, phase: .saved(name: "lfm3-1.7b"))
        #expect(ok.plain == "Saved — dictation and Whisper ASR now use lfm3-1.7b." && ok.bold == "lfm3-1.7b" && ok.live)
        for row in TMData.vectors["put_answers"] as! [[String: Any]] {
            let r: TextModelRefusal
            switch row["status"] as? Int {
            case 401?: r = .wrongPassword
            case 409?:
                let d = (row["body"] as! [String: Any])["detail"] as! String
                r = d.contains("busy") ? .busy : .other(d)
            case 422?: r = .other("model must be a string")
            case 500?: r = .other("the app answered HTTP 500")
            default: r = .noAnswer(still: row["still"] as! String)
            }
            let l = TextModelPicker.line(status: info.status, info: info, lists: ready, phase: .refused(r))
            #expect(l.plain == row["line"] as! String && l.icon == .cross && l.tone == .error)
        }
        // after a refusal the pop-up shows the app's model again
        #expect(TextModelPicker.popup(status: info.status, info: info, lists: ready, phase: .refused(.busy)).title
                == "gemma-4-26b-a4b-qat")
    }

    @Test func cloudNoModelOfflineLongIdBuiltin() {
        var cloud = info
        cloud.source = "cloud"; cloud.model = "gpt-4o-mini"; cloud.status = .cloud
        let cp = TextModelPicker.popup(status: .cloud, info: cloud, lists: [:])
        #expect(cp.title == "gpt-4o-mini" && cp.tag == "Cloud" && cp.warn && cp.enabled)
        #expect(TextModelPicker.line(status: .cloud, info: cloud, lists: [:]).plain == "Cloud isn't used for dictation — pick a local model.")
        let rows = flat(TextModelPicker.menu(info: cloud, lists: ready))
        #expect(rows.contains(["item", "gpt-4o-mini", "not used for dictation", "checked", "disabled"]))
        #expect(!rows.contains { $0.count > 3 && $0[0] == "item" && $0[3] == "checked" && $0[1] != "gpt-4o-mini" })

        var none = info
        none.model = ""; none.ready = false; none.status = .noModel(reason: "")
        #expect(TextModelPicker.popup(status: none.status, info: none, lists: [:]).title == "Choose a model…")
        #expect(TextModelPicker.line(status: none.status, info: none, lists: [:]).plain
                == "No text model yet — takes are pasted as spoken.")

        let off = TextModelPicker.popup(status: .unknown("the app didn't answer"), info: nil, lists: [:])
        #expect(off.title == "—" && off.placeholder && !off.enabled)
        #expect(TextModelPicker.line(status: .unknown("the app didn't answer"), info: nil, lists: [:]).plain
                == "Can't reach Whisper ASR (the app didn't answer).")

        var long = info
        long.model = "mlx-community/Qwen3.5-14B-Instruct-4bit-DWQ"
        let lp = TextModelPicker.popup(status: long.status, info: long, lists: [:])
        #expect(lp.help == "mlx-community/Qwen3.5-14B-Instruct-4bit-DWQ" && lp.accessibilityLabel.hasSuffix("DWQ"))

        var bi = info
        bi.source = "builtin"
        let bp = TextModelPicker.popup(status: bi.status, info: bi, lists: [:])
        #expect(bp.title == "Qwen3.5 2B" && bp.tag == "Built-in")
        #expect(TextModelPicker.line(status: bi.status, info: bi, lists: [:]).plain == "On the worker · loads when a clean-up starts")
        bi.builtinLoaded = "3.5-2b"
        #expect(TextModelPicker.line(status: bi.status, info: bi, lists: [:]).plain == "Loaded on the worker")
    }

    @Test func cleaningUpSinceFollowsTheTake() {
        let m = sampleModel()
        let t0 = Date(timeIntervalSince1970: 50)
        m.noteTakePhase(.transcribing, now: t0)
        #expect(m.cleaningUpSince == nil)
        m.noteTakePhase(.cleaningUp, now: t0)
        m.noteTakePhase(.cleaningUp, now: t0.addingTimeInterval(3))
        #expect(m.cleaningUpSince == t0, "counted from the start")
        m.noteTakePhase(.pasted, now: t0)
        #expect(m.cleaningUpSince == nil)
    }
}

/// The loader against the in-process fake app (real AppClient, 127.0.0.1 only).
@MainActor @Suite(.serialized) struct TextModelLoaderTests {
    @MainActor final class Timers {
        var pending: [(Double, @MainActor () -> Void)] = []
        func fireAll() { let p = pending; pending = []; for (_, f) in p { f() } }
    }

    func rig(_ change: (inout FakeApp.Script) -> Void = { _ in }) async throws -> (FakeApp, DictateModel, CleanupInfoLoader, Timers) {
        let app = FakeApp()
        app.update {
            $0.textModelBody = TMData.body(TMData.menu["state"]!)
            $0.textModelLists = ["lmstudio": TMData.body(TMData.menu["lmstudio"]!), "ollama": TMData.body(TMData.menu["ollama"]!)]
            change(&$0)
        }
        let url = try await app.start()
        var cfg = DictateConfig()
        cfg.appURL = url
        cfg.password = app.script.password.isEmpty ? "" : "wrong"
        let m = sampleModel()
        let timers = Timers()
        let l = CleanupInfoLoader(model: m, client: { AppClient(config: cfg) }, after: { s, f in timers.pending.append((s, f)) })
        return (app, m, l, timers)
    }

    @Test func pageOpenReadsTheChoiceAndTheSavedSourcesListOnly() async throws {
        let (app, m, l, _) = try await rig()
        defer { app.stop() }
        await l.refresh()?.value
        #expect(m.textModelInfo?.model == "gemma-4-26b-a4b-qat" && m.textModelLists.isEmpty, "page hidden: no list")
        l.page(visible: true)
        await l.refresh()?.value
        let lists = app.requests(path: "/api/textmodel/models")
        #expect(lists.map(\.query) == ["source=lmstudio"], "only the saved source, from the app's cache")
        #expect(m.textModelLine.plain == "Loaded in LM Studio · 128K context")
        await l.menuOpened()?.value
        #expect(Set(app.requests(path: "/api/textmodel/models").suffix(2).map(\.query)) == ["source=lmstudio", "source=ollama"])
        await l.refreshList()?.value
        #expect(app.requests(path: "/api/textmodel/models").suffix(2).allSatisfy { $0.query.hasSuffix("&refresh=1") })
        #expect(app.requests(path: "/v1/text/cleanup").isEmpty, "no model is ever called")
    }

    @Test func aPickSavesAtOnceThenSavedForFourSeconds() async throws {
        let (app, m, l, timers) = try await rig()
        defer { app.stop() }
        await l.refresh()?.value
        let t = l.setTextModel(.local(source: "lmstudio", model: "lfm3-1.7b"))
        #expect(m.textModelPhase == .saving(.local(source: "lmstudio", model: "lfm3-1.7b"), name: "lfm3-1.7b"))
        #expect(m.textModelLine.plain == "Saving…" && !m.textModelPopup.enabled)
        await t?.value
        let put = try #require(app.requests(path: "/api/textmodel").first { $0.method == "PUT" })
        #expect(put.json?["source"] as? String == "lmstudio" && put.json?["model"] as? String == "lfm3-1.7b" && put.json?.count == 2)
        #expect(m.textModel == .ready(model: "lfm3-1.7b", source: "LM Studio"), "the header chip follows the PUT answer")
        #expect(m.textModelLine.plain == "Saved — dictation and Whisper ASR now use lfm3-1.7b.")
        #expect(timers.pending.first?.0 == 4)
        timers.fireAll()
        #expect(m.textModelPhase == .idle)
    }

    /// S5: a local pick while Wording is on Cloud switches the whole app off Cloud at once (owner, Q2) — Built-in
    /// and LM Studio alike; never a provider id.
    @Test(arguments: ["builtin", "lmstudio"]) func pickingALocalModelWhileOnCloudSwitchesTheAppOffCloud(_ to: String) async throws {
        let (app, m, l, _) = try await rig {
            $0.textModelBody = #"{"source": "cloud", "model": "gpt-4o-mini", "ready": true, "reason": null}"#
        }
        defer { app.stop() }
        await l.refresh()?.value
        #expect(m.textModel == .cloud)
        let choice: TextModelChoice = to == "builtin" ? .builtin(key: "3.5-2b") : .local(source: "lmstudio", model: "lfm3-1.7b")
        await l.setTextModel(choice)?.value
        let put = try #require(app.requests(path: "/api/textmodel").first { $0.method == "PUT" })
        #expect(put.json?["source"] as? String == to && put.json?["provider_id"] == nil)
        if to == "builtin" {
            #expect(put.json?["builtin_model"] as? String == "3.5-2b" && m.textModelInfo?.source == "builtin")
        } else {
            #expect(put.json?["model"] as? String == "lfm3-1.7b" && m.textModel == .ready(model: "lfm3-1.7b", source: "LM Studio"))
        }
        #expect(m.textModelPhase == .saved(name: to == "builtin" ? "3.5-2b" : "lfm3-1.7b"), "no builtin block in this body: the key")
    }

    /// Review W2: while the menu is open a poll never re-asks a list (the open NSMenu is not rebuilt under the
    /// pointer); a plain re-ask keeps the list on screen (no loading flash).
    @Test func anOpenMenuIsNotRebuiltByPolls() async throws {
        let (app, m, l, _) = try await rig()
        defer { app.stop() }
        l.page(visible: true)
        await l.refresh()?.value
        await l.menuOpened()?.value
        let asked = app.requests(path: "/api/textmodel/models").count
        let menu = m.textModelMenu
        await l.refresh()?.value                          // a 10 s poll tick
        #expect(app.requests(path: "/api/textmodel/models").count == asked, "no list read while the menu is open")
        #expect(m.textModelMenu == menu)
        l.menuClosed()
        let t = l.list("lmstudio")                        // a plain re-ask: the shown list stays, no spinner
        #expect(m.textModelLists["lmstudio"]?.isLoading == false)
        await t?.value
        await l.refresh()?.value
        #expect(app.requests(path: "/api/textmodel/models").count == asked + 2, "polls resume once it closed")
    }

    @Test(arguments: [401, 409, 500, 0]) func aRefusalGoesBackToTheAppsModel(_ status: Int) async throws {
        let (app, m, l, _) = try await rig { if status != 0 { $0.textModelPutStatus = status } }
        defer { app.stop() }
        await l.refresh()?.value
        if status == 0 { app.stop() }          // no answer at all
        await l.setTextModel(.local(source: "lmstudio", model: "lfm3-1.7b"))?.value
        let want: TextModelRefusal = switch status {
        case 401: .wrongPassword
        case 409: .busy
        case 500: .other("refused by the fake")
        default: .noAnswer(still: "gemma-4-26b-a4b-qat")
        }
        #expect(m.textModelPhase == .refused(want), "\(status)")
        if status != 0 {
            #expect(m.textModelPopup.title == "gemma-4-26b-a4b-qat" && m.textModelPopup.enabled)
            #expect(app.requests(path: "/api/textmodel").filter { $0.method == "GET" }.count == 2, "re-read after the refusal")
        }
        l.page(visible: true)
        #expect(m.textModelPhase == .idle, "not news on the next visit")
    }

    @Test func aStaleReadNeverOverwritesAPick() async throws {
        let (app, m, l, _) = try await rig { $0.textModelPutDelay = 0.3 }
        defer { app.stop() }
        await l.refresh()?.value
        let write = l.setTextModel(.local(source: "lmstudio", model: "lfm3-1.7b"))
        let read = l.refresh()                 // a poll tick while the PUT is pending (answers the old model first)
        await read?.value
        #expect(m.textModelPhase == .saving(.local(source: "lmstudio", model: "lfm3-1.7b"), name: "lfm3-1.7b"))
        #expect(m.textModelPopup.title == "lfm3-1.7b", "the older GET did not flip it back")
        await write?.value
        #expect(m.textModelInfo?.model == "lfm3-1.7b")
    }

    @Test func onlyTheLatestPicksReplyCounts() async throws {
        let (app, m, l, _) = try await rig { $0.textModelPutDelay = 0.2 }
        defer { app.stop() }
        await l.refresh()?.value
        let a = l.setTextModel(.local(source: "lmstudio", model: "lfm3-1.7b"))
        let b = l.setTextModel(.local(source: "lmstudio", model: "qwen3.5-4b-instruct"))
        await a?.value
        await b?.value
        // Whichever order the app applied them in, the pop-up ends on the app's own value (an older reply that
        // came last triggers a re-read instead of being shown), and never on a refusal.
        let appModel = (try? JSONSerialization.jsonObject(with: Data(app.script.textModelBody.utf8)) as? [String: Any])?["model"] as? String
        #expect(m.textModelInfo?.model == appModel, "\(String(describing: m.textModelInfo?.model)) vs \(String(describing: appModel))")
        if case .refused = m.textModelPhase { Issue.record("not a refusal") }
    }

    /// Delta W-c: a failed list stays failed on plain polls (no "Looking for models…" flash every 10 s); only the
    /// menu opening or Refresh List shows loading; a poll never starts a second read while one is running.
    @Test func aFailedListStaysFailedOnPollsAndPollsNeverOverlap() async throws {
        let (app, m, l, _) = try await rig { $0.textModelLists = [:] }     // the list route answers 404
        defer { app.stop() }
        await l.list("lmstudio")?.value
        #expect(m.textModelLists["lmstudio"] == .failed("the app answered HTTP 404"))
        let poll = l.list("lmstudio")
        #expect(m.textModelLists["lmstudio"] == .failed("the app answered HTTP 404"), "a poll keeps the failed line")
        #expect(l.list("lmstudio") == nil, "a second poll while the first is still running is not started")
        await poll?.value
        #expect(app.requests(path: "/api/textmodel/models").count == 2)
        let open = l.menuOpened()
        #expect(m.textModelLists["lmstudio"]?.isLoading == true, "the menu opening shows loading")
        await open?.value
        let refresh = l.list("lmstudio", refresh: true)
        #expect(m.textModelLists["lmstudio"]?.isLoading == true, "Refresh List shows loading")
        await refresh?.value
        #expect(m.textModelLists["lmstudio"] == .failed("the app answered HTTP 404"))
    }

    @Test func aSlowListAnswerForAnOlderAskIsDropped() async throws {
        let (app, m, l, _) = try await rig { $0.textModelListDelay = 0.2 }
        defer { app.stop() }
        await l.refresh()?.value
        let first = l.list("lmstudio")
        app.update { $0.textModelListDelay = 0; $0.textModelLists["lmstudio"] = #"{"source": "lmstudio", "running": false, "models": []}"# }
        let second = l.list("lmstudio", refresh: true)
        await second?.value
        await first?.value
        #expect(m.textModelLists["lmstudio"]?.probe?.running == false, "the newer answer stays")
    }
}
