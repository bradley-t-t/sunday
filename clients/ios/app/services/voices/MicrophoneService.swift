import AVFoundation
import Accelerate
import Speech

/// The phone's microphone: the permission for it, and the engine that hands its buffers to the sink.
@MainActor
final class Microphone {
    let engine = AVAudioEngine()
    nonisolated let sink = Sink()

    /// How loud the mic is right now, 0 to 1.
    var level: Double { Level.from(decibels: sink.loudness) }

    func authorized() async -> Bool {
        let speech = SFSpeechRecognizer.authorizationStatus() == .authorized ? .authorized : await withCheckedContinuation { c in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) }
        }
        let mic = await AVAudioApplication.requestRecordPermission()
        return speech == .authorized && mic
    }

    func start(for recognizer: SFSpeechRecognizer?) async -> Bool {
        guard await authorized(), let recognizer, recognizer.isAvailable else { return false }
        Player.activateSession(ducking: false)
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0 else { return false }
        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { [sink] buffer, _ in
            sink.append(buffer)
        }
        engine.prepare()
        do { try engine.start() } catch {
            Log.failed("starting the microphone", error)
            return false
        }
        return true
    }

    func stop() {
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
    }
}

/// Hands the mic's buffers to the current recognition request from the audio thread, and keeps how
/// loud the newest one was.
final class Sink: @unchecked Sendable {
    private let lock = NSLock()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    /// The newest buffer in decibels, a piece at a time: iOS sends a tenth of a second at once,
    /// which is too coarse to move to.
    private var pieces: [Float] = []
    private var arrived: TimeInterval = 0
    private static let piece: TimeInterval = 0.025

    func set(_ r: SFSpeechAudioBufferRecognitionRequest?) { lock.lock(); request = r; lock.unlock() }

    func append(_ b: AVAudioPCMBuffer) {
        let loud = Self.measure(b)
        lock.lock()
        request?.append(b)
        pieces = loud
        arrived = ProcessInfo.processInfo.systemUptime
        lock.unlock()
    }

    /// The newest buffer's loudness, played out over the time it lasts.
    var loudness: Float {
        lock.lock()
        defer { lock.unlock() }
        let age = ProcessInfo.processInfo.systemUptime - arrived
        guard !pieces.isEmpty, age < 0.4 else { return -160 }
        return pieces[min(pieces.count - 1, Int(age / Self.piece))]
    }

    private static func measure(_ b: AVAudioPCMBuffer) -> [Float] {
        guard let samples = b.floatChannelData?[0] else { return [] }
        let total = Int(b.frameLength), length = max(1, Int(b.format.sampleRate * piece))
        return stride(from: 0, to: total, by: length).map { start in
            var rms: Float = 0
            vDSP_rmsqv(samples + start, 1, &rms, vDSP_Length(min(length, total - start)))
            return rms > 0 ? 20 * log10(rms) : -160
        }
    }
}
