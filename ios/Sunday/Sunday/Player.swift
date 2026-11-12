import AVFoundation

/// Plays WAV pieces one after another as they arrive.
@MainActor
final class Player: NSObject, AVAudioPlayerDelegate {
    private var queue: [Data] = []
    private var current: AVAudioPlayer?
    private var waiters: [CheckedContinuation<Void, Never>] = []
    var onChange: ((Bool) -> Void)?

    var isPlaying: Bool { current != nil }

    static func activateSession() {
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.playAndRecord, mode: .spokenAudio,
                           options: [.defaultToSpeaker, .allowBluetoothA2DP, .allowBluetoothHFP, .duckOthers])
        try? s.setActive(true)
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
            Self.activateSession()
            if let p = try? AVAudioPlayer(data: wav) {
                p.delegate = self
                if p.play() {
                    current = p
                    onChange?(true)
                    return
                }
            }
        }
        current = nil
        finish()
    }

    private func finish() {
        onChange?(false)
        let w = waiters
        waiters.removeAll()
        w.forEach { $0.resume() }
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor in self.playNext() }
    }

    nonisolated func audioPlayerDecodeErrorDidOccur(_ player: AVAudioPlayer, error: Error?) {
        Task { @MainActor in self.playNext() }
    }
}
