// `--render-p61 <dir>`: #61a (built) — Settings → Clean up with the Text model pop-up in every state of the spec, as
// an 840 × 620 (default) and 840 × 480 (minimum) window scrolled to the end like the approved captures
// (review-out/p61-textmodel-picker/61a-*), light + dark, 2×; plus the menu (a facsimile laid out from
// TextModelPicker.menu, since an NSMenu cannot be drawn offscreen). Offscreen windows only: no status item, no hot
// key, no TCC prompt, no request (all data is [sample]).
import AppKit
import DictateCore
import DictateUI
import SwiftUI

extension RenderUI {
    @MainActor static func runP61(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let tmp = NSTemporaryDirectory() + "whisper-dictate-render61-\(getpid())"
        try FileManager.default.createDirectory(atPath: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        var on = DictateConfig()
        on.password = "sample-password"
        on.cleanup = .on
        try on.save(path: tmp + "/dictate.conf")

        func sample(_ f: (DictateModel) -> Void = { _ in }) -> DictateModel {
            let m = model(tmp: tmp, path: tmp + "/dictate.conf")
            m.page = .cleanup
            m.gpuPolicy = .smart
            m.textModelInfo = P61Sample.info
            m.textModel = P61Sample.info.status
            m.textModelLists = ["lmstudio": .ready(P61Sample.lm)]
            f(m)
            return m
        }
        let scenes: [(String, () -> DictateModel)] = P61Sample.scenes.map { s in (s.key, { sample(s.setup) }) }
        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            func out(_ base: String) -> String { "\(dir)/\(base)-\(name).png" }
            for (scene, make) in scenes {
                for (suffix, height) in [("620", Theme.settingsSize.height), ("480", CGFloat(480))] {
                    let m = make()
                    let view = SettingsRoot(app: m, s: m.settings, editor: ShortcutEditor())
                        .frame(width: Theme.settingsSize.width, height: height)
                    let base = "61a-built-\(suffix)-\(scene)"
                    try writeScrolledToEnd(view, appearance, out(base)); written.append(out(base))
                }
            }
            try write(TextModelMenuSheet(), appearance, out("61a-built-menus")); written.append(out("61a-built-menus"))
        }
        return written
    }

    /// `write`, with every scroll view scrolled to its end first (the approved captures show the window that way).
    @MainActor static func writeScrolledToEnd<V: View>(_ view: V, _ appearance: NSAppearance.Name, _ path: String) throws {
        let host = NSHostingView(rootView: view)
        let size = host.fittingSize
        let w = P61RenderWindow(contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless], backing: .buffered, defer: false)
        w.appearance = NSAppearance(named: appearance)
        w.colorSpace = .sRGB
        w.contentView = host
        host.frame = NSRect(origin: .zero, size: size)
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.15))
        host.layoutSubtreeIfNeeded()
        func scroll(_ v: NSView) {
            if let s = v as? NSScrollView, let doc = s.documentView {
                let clip = s.contentView.bounds.height
                let y = doc.isFlipped ? max(0, doc.bounds.height - clip) : 0
                s.contentView.scroll(to: NSPoint(x: 0, y: y))
                s.reflectScrolledClipView(s.contentView)
            }
            v.subviews.forEach(scroll)
        }
        scroll(host)
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
        host.layoutSubtreeIfNeeded()
        guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { throw AppIconError(description: "no bitmap for \(path)") }
        host.cacheDisplay(in: host.bounds, to: rep)
        guard let png = rep.representation(using: .png, properties: [:]) else { throw AppIconError(description: "no png for \(path)") }
        try png.write(to: URL(fileURLWithPath: path))
    }
}

private final class P61RenderWindow: NSWindow {
    override var isKeyWindow: Bool { true }
    override var isMainWindow: Bool { true }
    override var canBecomeKey: Bool { true }
}

/// The [sample] data of the approved mockup (`p61-textmodel-picker.html`): the saved model is gemma-4-26b-a4b-qat in
/// LM Studio, as in the CURRENT built render.
@MainActor enum P61Sample {
    static let lmURL = "http://host.docker.internal:1234/v1"
    static let info = TextModelInfo(
        source: "lmstudio", model: "gemma-4-26b-a4b-qat", ready: true, baseURL: lmURL, builtinAvailable: true,
        builtinModels: [BuiltinTextModel(key: "3.5-2b", label: "Qwen3.5 2B", installed: true, sizeBytes: 1_400_000_000),
                        BuiltinTextModel(key: "3.8-4b", label: "Qwen3.8 4B", installed: false, sizeBytes: 2_600_000_000)],
        builtinKey: "3.5-2b", cloudAvailable: true)
    static let lm = TextModelProbe(source: "lmstudio", running: true, models: [
        TextModelListed(id: "gemma-4-26b-a4b-qat", contextTokens: 131_072, sizeBytes: 15_600_000_000),
        TextModelListed(id: "lfm3-1.7b", contextTokens: 32_768, sizeBytes: 1_200_000_000),
        TextModelListed(id: "qwen3.5-4b-instruct", contextTokens: 32_768, sizeBytes: 2_700_000_000),
    ], baseURL: lmURL, residencyLoaded: true, residencyModel: "gemma-4-26b-a4b-qat")
    static let ollama = TextModelProbe(source: "ollama", running: true, models: [
        TextModelListed(id: "llama3.2:3b", contextTokens: 131_072, sizeBytes: 2_000_000_000)],
        baseURL: "http://host.docker.internal:11434/v1")
    static let down = TextModelProbe(source: "lmstudio", running: false, baseURL: lmURL)

    static func picked(_ id: String, loaded: Bool?) -> (DictateModel) -> Void {
        { m in
            m.textModelInfo?.model = id
            m.textModel = .ready(model: id, source: "LM Studio")
            var p = lm
            p.residencyModel = id
            p.residencyLoaded = loaded
            m.textModelLists["lmstudio"] = .ready(p)
        }
    }

    /// The spec's states (keys as in the mockup).
    static let scenes: [(key: String, setup: (DictateModel) -> Void)] = [
        ("R", { _ in }),
        ("NL", picked("lfm3-1.7b", loaded: false)),
        ("LD", { m in picked("lfm3-1.7b", loaded: false)(m); m.cleaningUpSince = Date().addingTimeInterval(-4) }),
        ("ML", { m in m.textModelLists["lmstudio"] = .loading(previous: nil) }),
        ("NR", { m in m.textModelLists["lmstudio"] = .ready(down) }),
        ("SV", { m in m.textModelPhase = .saving(.local(source: "lmstudio", model: "lfm3-1.7b"), name: "lfm3-1.7b") }),
        ("OK", { m in picked("lfm3-1.7b", loaded: true)(m); m.textModelPhase = .saved(name: "lfm3-1.7b") }),
        ("PW", { m in m.textModelPhase = .refused(.wrongPassword) }),
        ("ER", { m in m.textModelPhase = .refused(.noAnswer(still: "gemma-4-26b-a4b-qat")) }),
        ("BZ", { m in m.textModelPhase = .refused(.busy) }),
        ("CL", { m in
            m.textModelInfo?.source = "cloud"; m.textModelInfo?.model = "gpt-4o-mini"; m.textModel = .cloud
            m.textModelInfo?.status = .cloud
        }),
        ("NM", { m in
            m.textModelInfo?.model = ""; m.textModelInfo?.ready = false
            m.textModel = .noModel(reason: ""); m.textModelInfo?.status = .noModel(reason: "")
        }),
        ("OF", { m in m.textModelInfo = nil; m.textModel = .unknown("the app didn't answer"); m.gpuPolicy = nil }),
        ("LONG", { m in
            let id = "mlx-community/Qwen3.5-14B-Instruct-4bit-DWQ"
            m.textModelInfo?.model = id
            m.textModel = .ready(model: id, source: "LM Studio")
            var p = lm
            p.models.append(TextModelListed(id: id, contextTokens: 32_768, sizeBytes: 8_300_000_000))
            p.residencyModel = id
            p.residencyLoaded = true
            m.textModelLists["lmstudio"] = .ready(p)
        }),
        ("BIS", { m in
            m.textModelInfo?.source = "builtin"
            m.textModel = .ready(model: "3.5-2b", source: "Built-in")
            m.textModelLists = [:]
        }),
    ]
}

/// The menus of the spec (M, ML, NRM, OL, CLM, SV), laid out from `TextModelPicker.menu` — the same entries the
/// NSPopUpButton is built from (title, right-aligned meta, ● loaded, ✓, enabled, headers, separators).
private struct TextModelMenuSheet: View {
    var body: some View {
        let i = P61Sample.info
        var cloud = i
        cloud.source = "cloud"; cloud.model = "gpt-4o-mini"
        return VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 3) {
                Text("61a · the Text model menu — BUILT (facsimile from TextModelPicker.menu)").font(.system(size: 15, weight: .semibold))
                Text("NSMenu can't be drawn offscreen; these are the rows, ✓, enabled states and right-aligned sizes the NSPopUpButton is built from. [sample] data.")
                    .font(.system(size: 11)).foregroundStyle(.secondary)
            }
            HStack(alignment: .top, spacing: 18) {
                box("M · grouped by source (A)", TextModelPicker.menu(info: i, lists: ["lmstudio": .ready(P61Sample.lm)]))
                box("ML · looking for models", TextModelPicker.menu(info: i, lists: ["lmstudio": .loading(previous: nil)]))
                box("NRM · LM Studio not running", TextModelPicker.menu(info: i, lists: ["lmstudio": .ready(P61Sample.down)]))
            }
            HStack(alignment: .top, spacing: 18) {
                box("OL · Ollama answered too", TextModelPicker.menu(info: i, lists: ["lmstudio": .ready(P61Sample.lm),
                                                                                      "ollama": .ready(P61Sample.ollama)]))
                box("CLM · Wording on Cloud", TextModelPicker.menu(info: cloud, lists: ["lmstudio": .ready(P61Sample.lm)]))
            }
        }
        .padding(24)
        .frame(width: 1320, alignment: .leading)
        .background(Color(nsColor: Theme.windowBackground))
    }

    func box(_ title: String, _ entries: [TextModelMenuEntry]) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.secondary)
            P61MenuFacsimile(entries: entries)
        }
    }
}

private struct P61MenuFacsimile: View {
    var entries: [TextModelMenuEntry]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(entries.enumerated()), id: \.offset) { _, e in row(e) }
        }
        .padding(.vertical, 5)
        .frame(width: 392)
        .background(RoundedRectangle(cornerRadius: 9).fill(Color(nsColor: .windowBackgroundColor)))
        .overlay(RoundedRectangle(cornerRadius: 9).strokeBorder(Color(nsColor: Theme.cardBorder)))
        .shadow(color: .black.opacity(0.18), radius: 10, y: 4)
    }

    @ViewBuilder func row(_ e: TextModelMenuEntry) -> some View {
        switch e {
        case let .header(t, d, spin):
            HStack(spacing: 4) {
                Text(t).font(.system(size: 11, weight: .semibold))
                Text(d).font(.system(size: 11))
                if spin { ProgressView().controlSize(.mini).scaleEffect(0.7) }
            }
            .foregroundStyle(.secondary).frame(height: 20).padding(.horizontal, 10)
        case let .item(m):
            HStack(spacing: 6) {
                Text(m.checked ? "✓" : "").font(.system(size: 12)).frame(width: 12)
                Text(m.title).font(m.mono ? .system(size: 13, design: .monospaced) : .system(size: 13))
                    .lineLimit(1).truncationMode(.middle)
                    .foregroundStyle(m.enabled ? Color.primary : Color(nsColor: .disabledControlTextColor))
                Spacer(minLength: 8)
                if m.loaded {
                    Text("● loaded").font(.system(size: 11)).foregroundStyle(Color(nsColor: Theme.ok))
                    if !m.meta.isEmpty { Text("·").font(.system(size: 11)).foregroundStyle(.secondary) }
                }
                Text(m.meta).font(.system(size: 11)).foregroundStyle(.secondary)
            }
            .frame(height: 22).padding(.horizontal, 10)
        case .separator:
            Rectangle().fill(Color(nsColor: Theme.separator)).frame(height: 1).padding(.vertical, 5).padding(.horizontal, 10)
        case .refresh:
            Text("Refresh List").font(.system(size: 13)).frame(height: 22).padding(.leading, 28)
        case .moreOptions:
            Text("More Options in Text model…").font(.system(size: 13)).frame(height: 22).padding(.leading, 28)
        }
    }
}
