import AVFoundation

/// Plays WAV pieces one after another as they arrive.
@MainActor
final class Player: NSObject, AVAudioPlayerDelegate {
    private var queue: [Data] = []
    private var current: AVAudioPlayer?
    private var waiters: [CheckedContinuation<Void, Never>] = []
    var onChange: ((Bool) -> Void)?

    /// One session for listening and talking. It always mixes with other audio, so opening
    /// the app never interrupts music or moves it to another speaker: no default-to-speaker
    /// option, and no output override at launch. Music ducks only while Sunday talks. The
    /// phone's own mic is used (no Bluetooth hands-free mode), so music in headphones or the
    /// truck stays full quality.
    static func activateSession(ducking: Bool) {
        let s = AVAudioSession.sharedInstance()
        var options: AVAudioSession.CategoryOptions = [.mixWithOthers, .allowBluetoothA2DP, .allowAirPlay]
        if ducking { options.insert(.duckOthers) }
        if s.category != .playAndRecord || s.categoryOptions != options {
            do { try s.setCategory(.playAndRecord, mode: .default, options: options) } catch { Log.failed("setting the audio category", error) }
        }
        do { try s.setActive(true) } catch { Log.failed("activating the audio session", error) }
        // Only while speaking, and only when the route is the quiet earpiece (no headphones,
        // Bluetooth or car connected): say it out loud on the phone's speaker.
        if ducking, s.currentRoute.outputs.contains(where: { $0.portType == .builtInReceiver }) {
            do { try s.overrideOutputAudioPort(.speaker) } catch { Log.failed("moving the reply to the speaker", error) }
        }
    }

    func enqueue(_ wav: Data) {
        queue.append(wav)
        if current == nil { playNext() }
    }

    func stop() {
        queue.removeAll()
        current?.stop()
        current = nil
        finish()
    }

    /// Returns once everything queued so far has played.
    func drain() async {
        if current == nil && queue.isEmpty { return }
        await withCheckedContinuation { waiters.append($0) }
    }

    private func playNext() {
        while !queue.isEmpty {
            let wav = queue.removeFirst()
            Self.activateSession(ducking: true)
            do {
                let p = try AVAudioPlayer(data: wav)
                p.delegate = self
                if p.play() {
                    current = p
                    onChange?(true)
                    return
                }
                Log.failed("playing a piece of the reply", "\(wav.count) bytes would not play")
            } catch {
                Log.failed("reading a piece of the reply (\(wav.count) bytes)", error)
            }
        }
        current = nil
        finish()
    }

    private func finish() {
        Self.activateSession(ducking: false)
        try? AVAudioSession.sharedInstance().overrideOutputAudioPort(.none)
        onChange?(false)
        let w = waiters
        waiters.removeAll()
        w.forEach { $0.resume() }
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor in self.playNext() }
    }

    nonisolated func audioPlayerDecodeErrorDidOccur(_ player: AVAudioPlayer, error: Error?) {
        if let error { Log.failed("decoding a piece of the reply", error) } else { Log.failed("decoding a piece of the reply", "no reason given") }
        Task { @MainActor in self.playNext() }
    }
}
