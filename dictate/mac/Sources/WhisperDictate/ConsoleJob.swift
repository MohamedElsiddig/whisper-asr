// Whisper Dictate (macOS) — P12 N2: the transcript page (G2a, approved p12d-04), pushed over History in the native console.
// Header card (title + the web meta line), the job tabs (Transcript native; the others ↗ to the web console, p12d-01's
// placeholder), Timestamps / Full text, 78-1 C bubbles, and the player pinned to the bottom (AVPlayer on the temp file
// ConsoleModel downloads — P12-G2 (a) —, marks on the scrubber, speed). Copy ▾ / Download ▾ / ⋯ live in the window
// toolbar (ConsoleDetail). The words are DictateConsole's (ConsoleTranscript.swift).
import AppKit
import AVFoundation
import DictateConsole
import DictateCore
import SwiftUI

/// The job page's AVPlayer, following `ConsoleModel.audio` (ConsoleDetail calls `load` on every change).
@MainActor @Observable final class JobPlayer {
    var time: Double = 0
    /// The scrubber's position while dragging; the seek happens once, on release.
    var dragging: Double?
    private(set) var duration: Double = 0
    private(set) var playing = false
    var rate: Float = 1 { didSet { if playing { player?.rate = rate } } }
    @ObservationIgnored private var player: AVPlayer?
    @ObservationIgnored private var observer: Any?
    @ObservationIgnored private var loaded = ConsoleModel.AudioState.none

    func load(_ audio: ConsoleModel.AudioState) {
        guard audio != loaded else { return }
        loaded = audio
        if let observer { player?.removeTimeObserver(observer) }
        player?.pause()
        (player, observer, time, duration, playing) = (nil, nil, 0, 0, false)
        guard case let .ready(url) = audio else { return }
        let p = AVPlayer(url: url)
        observer = p.addPeriodicTimeObserver(forInterval: CMTime(value: 1, timescale: 4), queue: .main) { [weak self] t in
            MainActor.assumeIsolated { self?.tick(t) }
        }
        player = p
    }

    private func tick(_ t: CMTime) {
        guard let p = player else { return }
        time = t.seconds.isFinite ? t.seconds : 0
        if let d = p.currentItem?.duration.seconds, d.isFinite { duration = d }
        playing = p.timeControlStatus != .paused
    }

    func toggle() {
        guard let p = player else { return }
        if playing { p.pause(); playing = false; return }
        if duration > 0, time >= duration - 0.1 { seek(0) }
        p.playImmediately(atRate: rate)
        playing = true
    }

    func seek(_ t: Double, play: Bool = false) {
        guard let p = player else { return }
        time = max(0, duration > 0 ? min(t, duration) : t)
        p.seek(to: CMTime(seconds: time, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
        if play, !playing { toggle() }
    }
}

/// Leave the job page: forget the job and delete its temp audio (the player follows `model.audio` to none).
@MainActor func leaveJob(_ model: ConsoleModel, _ ui: ConsoleViewState) {
    ui.opening = nil
    model.closeJob()
}

struct JobPage: View {
    @Bindable var model: ConsoleModel
    @Bindable var ui: ConsoleViewState
    var actions: ConsoleActions

    static let rates: [Float] = [0.75, 1, 1.25, 1.5, 2]
    /// The other tabs (web JOB_TABS), not native yet: they open the web console.
    static let webTabs = [("speakers", "Speakers"), ("notes", "Your notes"), ("summary", "AI Summary"), ("compare", "Compare models"),
                          ("cleanup", "Clean up")]

    var body: some View {
        if let d = model.openJob {
            VStack(spacing: 0) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        header(d.job)
                        tabsRow(d).padding(.top, 14).padding(.bottom, 12)
                        if let tab = (Self.webTabs + [("actions", "Action items")]).first(where: { $0.0 == ui.jobTab }) {
                            WebFallback(symbol: "arrow.up.right.square", tile: Theme.consoleTile(.history), title: "\(tab.1) opens in the web console",
                                        text: "This tab isn't in the app yet. Same server, same recording.") { openWeb(d.job, tab: tab.0) }
                                .padding(.top, 40)
                        } else if d.segments.isEmpty {
                            noLines(d.job)
                        } else if ui.fullText {
                            Text(Transcript.text(d.segments))
                                .font(.system(size: 13)).lineSpacing(3).textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(16)
                                .background(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).fill(Theme.card.color))
                                .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).strokeBorder(Theme.cardBorder.color, lineWidth: 1))
                        } else {
                            lines(d)
                        }
                    }
                    .padding(.horizontal, 20)
                    .padding(.vertical, 16)
                }
                player(d)
            }
        } else if model.notSavedID != nil {
            // p12w-3: a saved-copies job that was never opened online.
            VStack(spacing: 12) {
                Image(systemName: "doc.text").font(.system(size: 34)).foregroundStyle(.secondary).accessibilityHidden(true)
                Text("Not saved").font(.system(size: 17, weight: .bold)).accessibilityAddTraits(.isHeader)
                Text("Not saved on this Mac — open it once while online.").font(.system(size: 13)).foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            ProgressView().controlSize(.small).frame(maxWidth: .infinity, maxHeight: .infinity).accessibilityLabel("Opening the recording")
        }
    }

    func openWeb(_ j: ConsoleJob, tab: String? = nil) {
        let route = ConsoleSection.jobRoute(j.id) + (tab.map { "?tab=\($0)" } ?? "")
        if let u = ConsoleSection.webURL(appURL: model.appURL, route: route) { actions.open(u) }
    }

    // MARK: header

    func header(_ j: ConsoleJob) -> some View {
        let symbol = ["upload": "arrow.up.doc", "meeting": "video", "record": "mic", "link": "link", "dictation": "character.cursor.ibeam"][j.source] ?? "doc"
        let ink: Color = switch j.status {
        case "done": Theme.ok.color
        case "failed": Theme.error.color
        case "running", "fetching": Theme.link.color
        default: Theme.warn.color
        }
        return HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol).font(.system(size: 13)).foregroundStyle(.secondary)
                .frame(width: 28, height: 28)
                .background(RoundedRectangle(cornerRadius: 7, style: .continuous).fill(Theme.chip.color))
                .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous).strokeBorder(Theme.chipBorder.color, lineWidth: 1))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(j.title).font(.system(size: 17, weight: .semibold)).lineLimit(2).help(j.filename).accessibilityAddTraits(.isHeader)
                Text("\(Text(j.statusLead).foregroundStyle(ink)) · \(j.metaParts.joined(separator: " · "))")
                    .font(.system(size: 12)).foregroundStyle(.secondary).textSelection(.enabled)
                if j.status == "failed", let e = j.error { Text(e).font(.system(size: 12)).foregroundStyle(Theme.error.color) }
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 14)
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).fill(Theme.card.color))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).strokeBorder(Theme.cardBorder.color, lineWidth: 1))
    }

    // MARK: tabs + view

    func tabs(_ d: JobDetail) -> [(value: String, title: String)] {
        let speakers = Set(d.segments.compactMap(\.speakerKey).filter { $0 != "you" }).count
        let actions = d.job.meeting.map { m in [(value: "actions", title: "Action items" + ((m.openActionItems ?? 0) > 0 ? " \(m.openActionItems!)" : "") + " ↗")] } ?? []
        return [(value: "transcript", title: "Transcript")] + actions
            + Self.webTabs.map { (value: $0.0, title: $0.1 + ($0.0 == "speakers" && speakers > 0 ? " \(speakers)" : "") + " ↗") }
    }

    func tabsRow(_ d: JobDetail) -> some View {
        // saved copies: the ↗ tabs open the web console, so they are off
        let picker = SegmentedChoice(label: "Tab", options: tabs(d), selection: ui.jobTab,
                                     unavailable: model.savedMode ? Set(tabs(d).map(\.value)).subtracting(["transcript"]) : [],
                                     unavailableHelp: "Not available offline") { ui.jobTab = $0 }
        let view = HStack(spacing: 8) {
            Text("View").font(.system(size: 12)).foregroundStyle(.secondary).accessibilityHidden(true)
            SegmentedChoice(label: "View", options: [(value: false, title: "Timestamps"), (value: true, title: "Full text")], selection: ui.fullText) {
                ui.fullText = $0
            }
        }
        .opacity(ui.jobTab == "transcript" ? 1 : 0)
        return ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) { picker; Spacer(minLength: 8); view }
            VStack(alignment: .leading, spacing: 8) { picker; view }
        }
    }

    // MARK: lines (78-1 C bubbles)

    func lines(_ d: JobDetail) -> some View {
        let colours = Transcript.colours(d.segments)
        let ready = if case .ready = model.audio { true } else { false }
        let now = ready ? Transcript.playing(d.segments, at: ui.player.time) : nil
        return LazyVStack(alignment: .leading, spacing: 8) {
            ForEach(Array(d.segments.enumerated()), id: \.element.idx) { i, s in
                line(s, ink: colours[s.speakerKey ?? s.who].map { Theme.speakerInks[$0].color }, playing: i == now, canSeek: ready)
            }
        }
        .frame(maxWidth: 1100, alignment: .leading)
    }

    /// The timestamp chip: a button while the audio plays, plain text otherwise (a disabled button dims below contrast).
    @ViewBuilder func chip(_ s: ConsoleSegment, canSeek: Bool) -> some View {
        let label = Text(Transcript.chip(s.start)).font(.system(size: 12, design: .monospaced)).foregroundStyle(.secondary)
            .padding(.horizontal, 7).frame(height: 22)
            .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(Theme.chip.color))
            .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(Theme.chipBorder.color, lineWidth: 1))
        if canSeek { Button { ui.player.seek(s.start, play: true) } label: { label }.buttonStyle(.plain) } else { label }
    }

    func line(_ s: ConsoleSegment, ink: Color?, playing: Bool, canSeek: Bool) -> some View {
        let chip = chip(s, canSeek: canSeek)
        let bubble = VStack(alignment: .leading, spacing: 1) {
            if let ink, !s.isYou { Text(s.who).font(.system(size: 11.5, weight: .semibold)).foregroundStyle(ink) }
            Text(s.text.trimmingCharacters(in: .whitespacesAndNewlines)).font(.system(size: 13)).textSelection(.enabled)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 7)
        .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(s.isYou ? Theme.youBubble.color : Theme.card.color))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
            .strokeBorder(playing ? Theme.selection.color : s.isYou ? Color.clear : Theme.cardBorder.color, lineWidth: playing ? 2 : 1))
        .frame(maxWidth: 760, alignment: s.isYou ? .trailing : .leading)        // the mockup's 78 % of the lines column
        return HStack(alignment: .top, spacing: 10) {
            if s.isYou { Spacer(minLength: 0); bubble; chip } else { chip; bubble; Spacer(minLength: 0) }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(s.who.isEmpty ? "" : s.who + ", ")\(Transcript.chip(s.start)): \(s.text)")
        .accessibilityAddTraits(playing ? .isSelected : [])
        .accessibilityAction(named: "Play from here") { if canSeek { ui.player.seek(s.start, play: true) } }
    }

    @ViewBuilder func noLines(_ j: ConsoleJob) -> some View {
        let words = switch j.status {
        case "done": "No speech in this recording."
        case "failed": "It failed before any lines were written."
        case "cancelled": "It was cancelled before any lines were written."
        default: "The lines appear here as it is transcribed."
        }
        Text(words).font(.system(size: 13)).foregroundStyle(.secondary).frame(maxWidth: .infinity).padding(32)
    }

    // MARK: player

    @ViewBuilder func player(_ d: JobDetail) -> some View {
        let p = ui.player
        let length = p.duration > 0 ? p.duration : d.job.audioSec ?? 0
        Group {
            switch model.audio {
            case .none:
                if model.savedMode { Label("Audio isn't saved offline", systemImage: "speaker.slash").foregroundStyle(.secondary) }
            case .loading:
                HStack(spacing: 10) { ProgressView().controlSize(.small); Text("Loading the audio…").foregroundStyle(.secondary) }
            case .deleted:
                Label("Audio deleted · the transcript is kept", systemImage: "doc.text").foregroundStyle(.secondary)
            case .failed:
                HStack(spacing: 10) {
                    Image(systemName: "exclamationmark.triangle").foregroundStyle(Theme.warn.color).accessibilityHidden(true)
                    Text("The audio didn't load.").foregroundStyle(.secondary)
                    Button("Try Again") { Task { await model.retryAudio() } }
                }
            case .ready:
                HStack(spacing: 14) {
                    Button(action: p.toggle) {
                        Image(systemName: p.playing ? "pause.fill" : "play.fill").font(.system(size: 13)).foregroundStyle(.white)
                            .frame(width: 32, height: 32).background(Circle().fill(Theme.selection.color))
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(p.playing ? "Pause" : "Play")
                    Text("\(Transcript.chip(p.dragging ?? p.time)) / \(Transcript.chip(length))").font(.system(size: 12, design: .monospaced)).accessibilityHidden(true)
                    Scrubber(time: p.dragging ?? p.time, length: length, marks: d.marks, dragging: Bindable(p).dragging) { p.seek($0) }
                    Menu {
                        Picker("Speed", selection: Bindable(p).rate) {
                            ForEach(Self.rates, id: \.self) { Text(String(format: "%g×", $0)).tag($0) }
                        }
                        .pickerStyle(.inline)
                        .labelsHidden()
                    } label: { Text(String(format: "%g×", p.rate)) }
                    .fixedSize()
                    .accessibilityLabel("Playback speed")
                }
            }
        }
        .font(.system(size: 13))
        .padding(.horizontal, 20)
        .frame(maxWidth: .infinity, minHeight: model.audio == .none && !model.savedMode ? 0 : 56, alignment: .leading)
        .background(Theme.windowBackground.color)
        .overlay(alignment: .top) { if model.audio != .none || model.savedMode { Divider() } }
    }
}

/// The player's track: played part, owner marks (amber ticks, their note on hover), click or drag to seek; VoiceOver
/// adjusts by 5 s and lists the marks as actions.
struct Scrubber: View {
    var time: Double
    var length: Double
    var marks: [ConsoleMark]
    /// Shown while dragging; the seek happens once, on release.
    @Binding var dragging: Double?
    var seek: (Double) -> Void

    func x(_ t: Double, _ w: CGFloat) -> CGFloat { length > 0 ? w * CGFloat(min(max(t / length, 0), 1)) : 0 }

    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(Theme.segmentTrack.color).frame(height: 5)
                Capsule().fill(Theme.selection.color).frame(width: x(time, g.size.width), height: 5)
                ForEach(Array(marks.enumerated()), id: \.offset) { _, m in
                    Rectangle().fill(Theme.warn.color).frame(width: 2, height: 13).offset(x: x(m.t, g.size.width) - 1).help(m.note)
                }
            }
            .frame(maxHeight: .infinity)
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 0)
                .onChanged { v in if g.size.width > 0 { dragging = length * Double(min(max(v.location.x / g.size.width, 0), 1)) } }
                .onEnded { _ in if let t = dragging { seek(t) }; dragging = nil })
        }
        .frame(height: 20)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Position")
        .accessibilityValue("\(Transcript.chip(time)) of \(Transcript.chip(length))")
        .accessibilityAdjustableAction { dir in
            if dir == .increment { seek(time + 5) } else if dir == .decrement { seek(time - 5) }
        }
        .accessibilityActions {
            ForEach(Array(marks.enumerated()), id: \.offset) { _, m in
                Button("Go to mark \(Transcript.chip(m.t)): \(m.note)") { seek(m.t) }
            }
        }
    }
}
