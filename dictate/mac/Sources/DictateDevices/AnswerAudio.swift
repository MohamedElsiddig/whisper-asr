// Whisper Dictate (macOS) — P8.1 item 4 Read aloud: plays the assistant's spoken answer (`/v1/audio/speech` WAV) with
// AVAudioPlayer on the default output. Memory only: the audio is never written to disk. Stop on esc / Stop / the card
// closing. No permission is needed to play.
import AVFoundation
import DictateCore
import Foundation

@MainActor public final class AVAnswerPlayer: NSObject, AnswerPlayer, AVAudioPlayerDelegate {
    private var player: AVAudioPlayer? = nil
    private var onEnd: (@MainActor () -> Void)? = nil

    public override init() { super.init() }

    public func play(_ wav: Data, onEnd: @escaping @MainActor () -> Void) throws(DictateError) -> Double {
        stop()
        let p: AVAudioPlayer
        do { p = try AVAudioPlayer(data: wav) } catch {
            throw .http(code: 200, detail: "the spoken answer could not be played")
        }
        p.delegate = self
        guard p.prepareToPlay(), p.play() else { throw .http(code: 200, detail: "the spoken answer could not be played") }
        player = p
        self.onEnd = onEnd
        return p.duration
    }

    public func stop() {
        onEnd = nil
        player?.stop()
        player = nil
    }

    public var position: Double { player?.currentTime ?? 0 }

    nonisolated public func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor [weak self] in
            guard let self else { return }
            let end = self.onEnd
            self.onEnd = nil
            self.player = nil
            end?()
        }
    }
}
