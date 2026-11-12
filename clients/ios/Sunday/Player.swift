import AVFoundation

/// Plays WAV pieces one after another as they arrive.
@MainActor
final class Player: NSObject, AVAudioPlayerDelegate {
    private var queue: [Data] = []
    private var current: AVAudioPlayer?
    private var waiters: [CheckedContinuation<Void, Never>] = []
    var onChange: ((Bool) -> Void)?

    var isPlaying: Bool { current != nil }

    /// One session for listening and talking. Other audio keeps playing while Sunday only
    /// listens, and ducks while Sunday talks. The phone's own mic is used (no Bluetooth
    /// hands-free mode), so music in headphones or the truck stays full quality.
    static func activateSession(ducking: Bool) {
        let s = AVAudioSession.sharedInstance()
        var options: AVAudioSession.CategoryOptions = [.defaultToSpeaker, .allowBluetoothA2DP, .allowAirPlay]
        options.insert(ducking ? .duckOthers : .mixWithOthers)
        if s.category != .playAndRecord || s.categoryOptions != options {
            try? s.setCategory(.playAndRecord, mode: .default, options: options)
        }
        try? s.setActive(true)
    }

    /// How loud the current piece is, 0...1, for the orb.
    var level: Double {
        guard let p = current else { return 0 }
        p.updateMeters()
        let db = p.averagePower(forChannel: 0)
        return Double(max(0, min(1, (db + 45) / 45)))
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
            if let p = try? AVAudioPlayer(data: wav) {
                p.delegate = self
                p.isMeteringEnabled = true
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
        Self.activateSession(ducking: false)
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
