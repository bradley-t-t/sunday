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
    @Published var problem: String?

    /// Called with the question once the speaker stops talking.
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
    /// "Sunday" said to it opens what was said: the start of what the mic took down, the start
    /// of a sentence in it, or right after a pause. "See you Sunday at the game" in the middle
    /// of talk in the room isn't for it.
    private static let opening = try! NSRegularExpression(pattern: "(?:^|[.!?]\\s+)((?:hey |ok |okay )?sunday\\b[,.!?]?\\s*)",
                                                          options: [.caseInsensitive])
    private static let afterPause = try! NSRegularExpression(pattern: "[\\s,.!?]*((?:hey |ok |okay )?sunday\\b[,.!?]?\\s*)",
                                                             options: [.caseInsensitive])
    /// The day, not a name: "Sunday's", "Sunday night", "Sunday morning service".
    private static let theDay = try! NSRegularExpression(
        pattern: "^(?:['’]s\\b|(?:night|nights|morning|mornings|afternoon|evening|evenings|brunch|lunch|dinner|school|service|services|mass|church|football|game|games|paper|best|funday)\\b)",
        options: [.caseInsensitive])
    /// How long nothing new was heard before "Sunday" for it to start something said to it.
    private static let wakePause: TimeInterval = 1.0
    /// Where the "Sunday" it is answering starts in the transcript, so the question is read
    /// from there on and not from an earlier mention.
    private var wakeAt = 0

    init() {
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
            let type = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt).flatMap(AVAudioSession.InterruptionType.init)
            Task { @MainActor in
                guard let self else { return }
                if type == .began { self.running = false } else if type == .ended { await self.revive() }
            }
        })
        let stopped: [(Notification.Name, AVAudioEngine?)] = [(.AVAudioEngineConfigurationChange, engine),
                                                              (AVAudioSession.mediaServicesWereResetNotification, nil)]
        for (name, object) in stopped {
            observers.append(center.addObserver(forName: name, object: object, queue: .main) { [weak self] _ in
                Task { @MainActor in
                    guard let self else { return }
                    self.running = false
                    await self.revive()
                }
            })
        }
    }

    // MARK: What the app asks for

    /// Opens the mic and waits for "Sunday".
    func startWaiting() async {
        guard await openMic(report: false) else { return }
        if phase == .off { phase = .waiting }
        restartTask(needingWake: true)
    }

    /// Listens for a question now, without the wake word (a tap, the Action button, a widget).
    func listenNow() async {
        guard await openMic(report: true) else { return }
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

    private func authorize(report: Bool) async -> Bool {
        let speech = SFSpeechRecognizer.authorizationStatus() == .authorized ? .authorized : await withCheckedContinuation { c in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) }
        }
        let mic = await AVAudioApplication.requestRecordPermission()
        if speech != .authorized || !mic {
            if report { problem = "Allow the microphone and speech recognition for Sunday in Settings." }
            return false
        }
        return true
    }

    /// `report` is true only when the speaker asked for voice (a tap, the Action button). The mic
    /// opening by itself in the background (launch, a call ending, a route change) fails
    /// quietly: it must not put a message up while the speaker is typing.
    private func openMic(report: Bool) async -> Bool {
        if running { return true }
        guard await authorize(report: report), let recognizer, recognizer.isAvailable else {
            if report { problem = problem ?? "Speech recognition isn't available right now." }
            return false
        }
        Player.activateSession(ducking: false)
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0 else {
            if report { problem = "There's no microphone to listen with." }
            return false
        }
        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { [sink] buffer, _ in
            sink.append(buffer)
        }
        engine.prepare()
        do { try engine.start() } catch {
            Log.failed("starting the microphone", error)
            if report { problem = "The microphone wouldn't start." }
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
        heard = ""
    }

    /// After an interruption or a route change (CarPlay, a call), open the mic again.
    private func revive() async {
        guard phase != .off else { return }
        let was = phase
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        running = false
        if await openMic(report: false) {
            restartTask(needingWake: was != .hearing)
            if was == .hearing { phase = .hearing } else if was != .busy { phase = .waiting }
        }
    }


    // MARK: Recognition

    /// When a recognition failure was last logged: a task that fails starts another at once.
    private var failureLoggedAt = Date.distantPast

    /// A recognition error worth logging, in words; nil for a cancel or for nothing said, which
    /// end most tasks.
    nonisolated private static func unexpected(_ error: Error) -> String? {
        let e = error as NSError
        switch (e.domain, e.code) {
        case ("kAFAssistantErrorDomain", 216), ("kAFAssistantErrorDomain", 1110), ("kLSRErrorDomain", 301): return nil
        default: return "\(e.domain) \(e.code): \(e.localizedDescription)"
        }
    }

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
            let failure = error.flatMap(Self.unexpected)
            Task { @MainActor in
                guard let self, self.generation == mine else { return }
                if let failure, Date().timeIntervalSince(self.failureLoggedAt) > 60 {
                    self.failureLoggedAt = Date()
                    Log.failed("recognizing speech", failure)
                }
                if let words { self.got(words) }
                if ended { self.taskEnded() }
            }
        }
    }

    private func got(_ words: String) {
        guard words != text else { return }
        let previous = text
        let paused = Date().timeIntervalSince(changedAt) >= Self.wakePause
        text = words
        changedAt = Date()
        switch phase {
        case .waiting:
            if let (at, after) = Self.addressed(words, previous: previous, paused: paused) {
                AudioServicesPlaySystemSound(1113)
                onWake?()
                wakeAt = at
                heard = after
                hearingSince = Date()
                phase = .hearing
            }
        case .hearing:
            if needsWake {
                heard = Self.afterWake(words, at: wakeAt) ?? heard
            } else {
                heard = words
            }
        case .busy:
            // While Sunday talks, only "Sunday" itself interrupts it, said near the start.
            if words.lowercased().hasPrefix("sunday"), let after = Self.afterWake(words, at: 0) {
                AudioServicesPlaySystemSound(1113)
                onWake?()
                needsWake = true
                wakeAt = 0
                heard = after
                hearingSince = Date()
                phase = .hearing
            }
        case .off:
            break
        }
    }

    /// The "Sunday" in `words` that was said to it, as where it starts and the words after it:
    /// the last one opening what was said or a sentence in it, or one heard right after a pause
    /// (`paused`, with `previous` the transcript before it). Nil when there's none, or when it's
    /// the day ("Sunday night").
    static func addressed(_ words: String, previous: String, paused: Bool) -> (Int, String)? {
        let ns = words as NSString
        var found = opening.matches(in: words, range: NSRange(location: 0, length: ns.length)).last?.range(at: 1)
        let start = (previous as NSString).length
        if found == nil, paused, !previous.isEmpty, words.hasPrefix(previous), start < ns.length {
            found = afterPause.firstMatch(in: words, options: .anchored,
                                          range: NSRange(location: start, length: ns.length - start))?.range(at: 1)
        }
        guard let r = found else { return nil }
        let after = ns.substring(from: r.location + r.length).trimmingCharacters(in: .whitespacesAndNewlines)
        let a = after as NSString
        if theDay.firstMatch(in: after, range: NSRange(location: 0, length: a.length)) != nil { return nil }
        return (r.location, after)
    }

    /// The words after the "Sunday" that starts at `at`, or nil if it isn't there (the
    /// transcript was rewritten); then the first "Sunday" near where it was.
    static func afterWake(_ words: String, at: Int) -> String? {
        let ns = words as NSString
        guard at <= ns.length else { return nil }
        let m = wake.firstMatch(in: words, options: .anchored, range: NSRange(location: at, length: ns.length - at))
            ?? wake.firstMatch(in: words, range: NSRange(location: max(0, at - 12), length: ns.length - max(0, at - 12)))
        guard let m else { return nil }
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
    func demo(_ phase: Phase, heard: String) {
        self.phase = phase
        self.heard = heard
    }
    #endif
}

/// Hands the mic's buffers to the current recognition request from the audio thread.
final class Sink: @unchecked Sendable {
    private let lock = NSLock()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    func set(_ r: SFSpeechAudioBufferRecognitionRequest?) { lock.lock(); request = r; lock.unlock() }
    func append(_ b: AVAudioPCMBuffer) { lock.lock(); request?.append(b); lock.unlock() }
}
