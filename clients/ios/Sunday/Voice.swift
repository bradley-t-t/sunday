import AVFoundation
import AudioToolbox
import Speech

/// Sunday's ears. With "Always listen" on, the mic stays open (iOS shows the orange dot) and
/// on-device speech recognition waits for the word "Sunday"; whatever follows it, up to a
/// pause, is the question. The audio background mode keeps this running with the screen
/// locked or another app in front, for as long as iOS keeps the audio session alive.
@MainActor
final class Voice: ObservableObject {
    enum Phase: Equatable {
        case off        // mic closed
        case waiting    // mic open, waiting for "Sunday"
        case hearing    // taking down the question
        case busy       // Sunday is thinking or talking; what the mic hears is ignored
    }

    @Published private(set) var phase: Phase = .off
    @Published private(set) var heard = ""
    @Published private(set) var level: Double = 0
    @Published var problem: String?

    /// Called with the question once he stops talking.
    var onHeard: ((String) -> Void)?
    /// Called the moment "Sunday" is heard, so anything playing can stop.
    var onWake: (() -> Void)?

    var alwaysListen = true
    var quietToFinish: Double = 1.4

    private let engine = AVAudioEngine()
    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
    private var request: SFSpeechAudioBufferRecognitionRequest? {
        didSet { sink.set(request) }
    }
    /// Hands the mic's buffers to the current request straight from the audio thread.
    private nonisolated let sink = Sink()
    private var task: SFSpeechRecognitionTask?
    private var generation = 0
    private var text = ""
    private var needsWake = true
    private var changedAt = Date()
    private var taskStarted = Date()
    private var hearingSince = Date()
    private var ticker: Task<Void, Never>?
    private var observers: [NSObjectProtocol] = []
    private var running = false

    private static let wake = try! NSRegularExpression(pattern: "\\b(?:hey |ok |okay )?sunday\\b[,.!?]?\\s*",
                                                       options: [.caseInsensitive])

    init() {
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
            let type = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt).flatMap(AVAudioSession.InterruptionType.init)
            Task { @MainActor in
                guard let self else { return }
                if type == .began { self.running = false } else if type == .ended { await self.revive() }
            }
        })
        observers.append(center.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                self.running = false
                await self.revive()
            }
        })
        observers.append(center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                self.running = false
                await self.revive()
            }
        })
    }

    // MARK: What the app asks for

    /// Opens the mic and waits for "Sunday".
    func startWaiting() async {
        guard await openMic() else { return }
        if phase == .off { phase = .waiting }
        restartTask(needingWake: true)
    }

    /// Listens for a question now, without the wake word (a tap, the Action button, a widget).
    func listenNow() async {
        guard await openMic() else { return }
        restartTask(needingWake: false)
        heard = ""
        hearingSince = Date()
        phase = .hearing
    }

    /// Stops taking down a question without asking it.
    func cancelHearing() {
        guard phase == .hearing else { return }
        resume()
    }

    /// Sunday is answering: keep the mic open but ignore it.
    func hold() {
        phase = .busy
        heard = ""
        restartTask(needingWake: true)
    }

    /// The answer is over: wait for "Sunday" again, or close the mic.
    func resume() {
        heard = ""
        if alwaysListen && running {
            phase = .waiting
            restartTask(needingWake: true)
        } else {
            closeMic()
        }
    }

    func setAlwaysListen(_ on: Bool) async {
        alwaysListen = on
        if on, phase == .off { await startWaiting() }
        if !on, phase == .waiting { closeMic() }
    }

    // MARK: The mic

    private func authorize() async -> Bool {
        let speech = SFSpeechRecognizer.authorizationStatus() == .authorized ? .authorized : await withCheckedContinuation { c in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) }
        }
        let mic = await AVAudioApplication.requestRecordPermission()
        if speech != .authorized || !mic {
            problem = "Allow the microphone and speech recognition for Sunday in Settings."
            return false
        }
        return true
    }

    private func openMic() async -> Bool {
        if running { return true }
        guard await authorize(), let recognizer, recognizer.isAvailable else {
            problem = problem ?? "Speech recognition isn't available right now."
            return false
        }
        Player.activateSession(ducking: false)
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0 else {
            problem = "There's no microphone to listen with."
            return false
        }
        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            self?.feed(buffer)
        }
        engine.prepare()
        do { try engine.start() } catch {
            problem = "The microphone wouldn't start."
            return false
        }
        problem = nil
        running = true
        startTicker()
        return true
    }

    private func closeMic() {
        generation += 1
        task?.cancel()
        task = nil
        request?.endAudio()
        request = nil
        if running {
            engine.stop()
            engine.inputNode.removeTap(onBus: 0)
        }
        running = false
        ticker?.cancel()
        ticker = nil
        phase = .off
        level = 0
        heard = ""
    }

    /// After an interruption or a route change (CarPlay, a call), open the mic again.
    private func revive() async {
        guard phase != .off else { return }
        let was = phase
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        running = false
        if await openMic() {
            restartTask(needingWake: was != .hearing)
            if was == .hearing { phase = .hearing } else if was != .busy { phase = .waiting }
        }
    }

    private nonisolated func feed(_ buffer: AVAudioPCMBuffer) {
        // A rough level for the orb.
        var power: Float = 0
        if let data = buffer.floatChannelData?[0] {
            let n = Int(buffer.frameLength)
            var sum: Float = 0
            for i in stride(from: 0, to: n, by: 4) { sum += data[i] * data[i] }
            power = sqrt(sum / Float(max(n / 4, 1)))
        }
        sink.append(buffer)
        Task { @MainActor [weak self] in
            guard let self else { return }
            self.level = self.level * 0.6 + Double(min(power * 12, 1)) * 0.4
        }
    }

    // MARK: Recognition

    private func restartTask(needingWake: Bool) {
        generation += 1
        let mine = generation
        task?.cancel()
        request?.endAudio()
        text = ""
        needsWake = needingWake
        changedAt = Date()
        taskStarted = Date()
        guard running, let recognizer else { return }
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        request.addsPunctuation = true
        request.contextualStrings = ["Sunday"]
        if recognizer.supportsOnDeviceRecognition { request.requiresOnDeviceRecognition = true }
        self.request = request
        task = recognizer.recognitionTask(with: request) { [weak self] result, error in
            let words = result?.bestTranscription.formattedString
            let ended = error != nil || (result?.isFinal ?? false)
            Task { @MainActor in
                guard let self, self.generation == mine else { return }
                if let words { self.got(words) }
                if ended { self.taskEnded() }
            }
        }
    }

    private func got(_ words: String) {
        guard words != text else { return }
        text = words
        changedAt = Date()
        switch phase {
        case .waiting:
            if let after = Self.afterWake(words) {
                AudioServicesPlaySystemSound(1113)
                onWake?()
                heard = after
                hearingSince = Date()
                phase = .hearing
            }
        case .hearing:
            if needsWake {
                heard = Self.afterWake(words) ?? heard
            } else {
                heard = words
            }
        case .busy:
            // While Sunday talks, only "Sunday" itself interrupts it, said near the start.
            if words.lowercased().hasPrefix("sunday"), let after = Self.afterWake(words) {
                AudioServicesPlaySystemSound(1113)
                onWake?()
                needsWake = true
                heard = after
                hearingSince = Date()
                phase = .hearing
            }
        case .off:
            break
        }
    }

    /// The words after the first "Sunday", or nil if it wasn't said.
    static func afterWake(_ words: String) -> String? {
        let ns = words as NSString
        guard let m = wake.firstMatch(in: words, range: NSRange(location: 0, length: ns.length)) else { return nil }
        return ns.substring(from: m.range.location + m.range.length).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func taskEnded() {
        // On-device recognition ends a task after a long silence; start another.
        if phase == .hearing, !heard.isEmpty { finish(); return }
        if running { restartTask(needingWake: phase != .hearing || needsWake) }
    }

    private func finish() {
        let question = heard.trimmingCharacters(in: .whitespacesAndNewlines)
        hold()
        if question.isEmpty { resume() } else { onHeard?(question) }
    }

    private func startTicker() {
        ticker?.cancel()
        ticker = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(200))
                self?.tick()
            }
        }
    }

    private func tick() {
        let now = Date()
        let quiet = now.timeIntervalSince(changedAt)
        switch phase {
        case .hearing:
            if !heard.isEmpty, quiet >= quietToFinish { finish() }
            else if heard.isEmpty, now.timeIntervalSince(hearingSince) > 7 { resume() }
        case .waiting:
            // Keep each task short so the transcript (and the work) stays small.
            if now.timeIntervalSince(taskStarted) > 45, quiet > 1.5 { restartTask(needingWake: true) }
            else if text.count > 300, quiet > 1 { restartTask(needingWake: true) }
        default:
            break
        }
    }

    #if DEBUG
    /// For the design screenshots (launched with -demo): shows a state without the mic.
    func demo(_ phase: Phase, heard: String, level: Double = 0.5) {
        self.phase = phase
        self.heard = heard
        self.level = level
    }
    #endif
}

final class Sink: @unchecked Sendable {
    private let lock = NSLock()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    func set(_ r: SFSpeechAudioBufferRecognitionRequest?) { lock.lock(); request = r; lock.unlock() }
    func append(_ b: AVAudioPCMBuffer) { lock.lock(); request?.append(b); lock.unlock() }
}
