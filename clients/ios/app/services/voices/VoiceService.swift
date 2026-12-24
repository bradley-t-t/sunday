import AVFoundation
import AudioToolbox
import Speech

/// With Always listen on, the mic stays open and waits for "Sunday". The audio background mode keeps it
/// running while locked, but only as long as iOS keeps the audio session alive.
@MainActor
final class Voice {
    enum Phase: Equatable {
        case off        // mic closed
        case waiting    // mic open, waiting for "Sunday"
        case hearing    // taking down the question
        case busy       // Sunday is thinking or talking; what the mic hears is ignored
        case dictating  // taking down words for the chat's composer
    }

    private(set) var phase: Phase = .off {
        didSet {
            guard phase != oldValue else { return }
            if oldValue == .dictating {
                dictatedAt = Date()
                onDictationEnd?()
            }
            onPhase?()
        }
    }
    /// The finger that was holding has lifted: the recognizer is taking down its last words.
    private(set) var closing = false
    /// When the mic shut, or was found shut; nil while it's open or nothing has tried it yet.
    private(set) var shutSince: Date?

    /// Called with the question once the speaker stops talking.
    var onHeard: ((String) -> Void)?
    /// Called the moment "Sunday" is heard, so anything playing can stop.
    var onWake: (() -> Void)?
    var onPhase: (() -> Void)?
    /// Called with everything dictated so far, each time it changes.
    var onDictated: ((String) -> Void)?
    /// Called when dictation is over, whatever ended it.
    var onDictationEnd: (() -> Void)?
    /// Called after that when the recognizer kept failing.
    var onDictationFailed: (() -> Void)?
    /// Called when the mic opens or shuts.
    var onMic: (() -> Void)?

    var alwaysListen = true
    var quietToFinish: Double = 1.4

    private let microphone = Microphone()
    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
    private var request: SFSpeechAudioBufferRecognitionRequest? {
        didSet { microphone.sink.set(request) }
    }
    private var task: SFSpeechRecognitionTask?
    private var generation = 0
    private var heard = ""
    private var text = ""
    /// A finger is holding: the question ends when it lifts, never on a pause.
    private var held = false
    /// What was taken down before the recognizer had to start over in the middle of a question.
    private var carried = ""
    private var closedAt = Date()
    /// Dictation opened the mic itself, so the mic shuts after it.
    private var openedToDictate = false
    /// Recognition tasks in a row that failed without a word.
    private var failures = 0
    /// What the recognition task running now has heard of the dictation.
    private var transcript = Transcript()
    /// When dictation ended, until the speaker has paused: a "Sunday" before then belongs to what was dictated.
    private var dictatedAt: Date?
    private var needsWake = true
    private var changedAt = Date()
    private var taskStarted = Date()
    private var hearingSince = Date()
    private var ticker: Task<Void, Never>?
    private var observers: [NSObjectProtocol] = []
    private var running = false {
        didSet {
            guard running != oldValue else { return }
            shutSince = running ? nil : Date()
            onMic?()
        }
    }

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
                if type == .began {
                    self.running = false
                    self.endDictating()
                } else if type == .ended { await self.revive() }
            }
        })
        let stopped: [(Notification.Name, AVAudioEngine?)] = [(.AVAudioEngineConfigurationChange, microphone.engine),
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

    /// Taking down a question right now.
    var hearing: Bool { phase == .hearing && !closing }

    /// The mic has been shut for longer than the moment a route change takes.
    func micMissing(_ now: Date) -> Bool {
        shutSince.map { now.timeIntervalSince($0) > Self.shutGrace } ?? false
    }

    static let shutGrace: TimeInterval = 1.5

    /// How loud the mic is right now, 0 to 1.
    var level: Double { microphone.level }

    func startWaiting() async {
        guard await openMic() else { return }
        if phase == .off { phase = .waiting }
        if phase == .waiting { restartTask(needingWake: true) }
    }

    /// Listens for a question now, without the wake word. With `held`, until `endHearing`. False
    /// when there's no mic to listen with.
    func listenNow(held: Bool) async -> Bool {
        guard await openMic() else { return false }
        clear()
        self.held = held
        restartTask(needingWake: false)
        hearingSince = Date()
        phase = .hearing
        return true
    }

    /// A finger came down on a question already being taken down.
    func grip() {
        guard phase == .hearing else { return }
        held = true
    }

    /// The finger lifted, and the question goes on until a pause.
    func letGo() {
        held = false
        hearingSince = Date()
    }

    /// The question is over: asks it once the recognizer has its last words.
    func endHearing() {
        guard hearing else { return }
        held = false
        close()
    }

    private func close() {
        closing = true
        closedAt = Date()
        request?.endAudio()
        request = nil
    }

    /// Takes down everything said until `finishDictating` or `endDictating`, through any pause. Returns why
    /// it can't, or nil, also when something else took the mic meanwhile.
    func startDictating() async -> DictationContext.Refusal? {
        clear()
        openedToDictate = phase == .off
        failures = 0
        phase = .dictating
        generation += 1
        task?.cancel()
        request?.endAudio()
        request = nil
        let refusal = await openToDictate()
        guard phase == .dictating else {
            if phase == .off { closeMic() }
            return nil
        }
        if refusal == nil { restartTask(needingWake: false) } else { endDictating() }
        return refusal
    }

    private func openToDictate() async -> DictationContext.Refusal? {
        guard await microphone.authorized() else {
            return AVAudioApplication.shared.recordPermission == .granted ? .speech : .microphone
        }
        guard recognizer?.supportsOnDeviceRecognition == true else { return .unsupported }
        return await openMic() ? nil : .noMic
    }

    /// The owner is done: dictation ends once the recognizer has its last words.
    func finishDictating() {
        guard phase == .dictating, !closing else { return }
        close()
    }

    /// Ends dictation at once and puts the mic back as it was.
    func endDictating() {
        guard phase == .dictating else { return }
        clear()
        if alwaysListen && !openedToDictate {
            phase = .waiting
            restartTask(needingWake: true)
        } else {
            closeMic()
        }
    }

    /// Stops taking down a question without asking it.
    func cancelHearing() {
        guard phase == .hearing else { return }
        resume()
    }

    /// Sunday is answering: keep the mic open but ignore it.
    func hold() {
        phase = .busy
        clear()
        restartTask(needingWake: true)
    }

    private func clear() {
        heard = ""
        carried = ""
        held = false
        closing = false
    }

    /// The answer is over: wait for "Sunday" again, or close the mic.
    func resume() {
        if phase == .dictating { return endDictating() }
        clear()
        if alwaysListen && running {
            phase = .waiting
            restartTask(needingWake: true)
        } else {
            closeMic()
        }
    }

    private func openMic() async -> Bool {
        if running { return true }
        let opened = await microphone.start(for: recognizer)
        if opened {
            running = true
            startTicker()
        } else if shutSince == nil {
            shutSince = Date()
            onMic?()
        }
        return opened
    }

    private func closeMic() {
        generation += 1
        task?.cancel()
        task = nil
        request?.endAudio()
        request = nil
        if running {
            microphone.stop()
        }
        running = false
        if shutSince == nil { shutSince = Date() }
        ticker?.cancel()
        ticker = nil
        phase = .off
        clear()
    }

    /// After an interruption or a route change (CarPlay, a call), open the mic again.
    private func revive() async {
        guard phase != .off else { return }
        microphone.stop()
        running = false
        if await openMic() {
            // Opening takes a moment, and the phase can change in it.
            if phase == .off { return closeMic() }
            if phase == .dictating, closing { return endDictating() }
            carried = heard
            restartTask(needingWake: phase != .hearing && phase != .dictating)
        } else {
            endDictating()
        }
    }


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
        transcript = Transcript()
        needsWake = needingWake
        changedAt = Date()
        taskStarted = Date()
        guard running, let recognizer else { return }
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        request.addsPunctuation = true
        request.contextualStrings = ["Sunday"]
        // What is dictated never goes to Apple's servers, where it would otherwise go without on-device support.
        if recognizer.supportsOnDeviceRecognition || phase == .dictating { request.requiresOnDeviceRecognition = true }
        self.request = request
        task = recognizer.recognitionTask(with: request) { [weak self] result, error in
            let words = result?.bestTranscription.formattedString
            let segments = result?.bestTranscription.segments
            let start = segments?.first?.timestamp ?? 0, end = segments?.last.map { $0.timestamp + $0.duration } ?? 0
            let isFinal = result?.isFinal ?? false
            let isOver = isFinal || result?.speechRecognitionMetadata != nil
            let ended = error != nil || isFinal
            let failure = error.flatMap(Self.unexpected)
            Task { @MainActor in
                guard let self, self.generation == mine else { return }
                if let failure, Date().timeIntervalSince(self.failureLoggedAt) > 60 {
                    self.failureLoggedAt = Date()
                    Log.failed("recognizing speech", failure)
                }
                if let words {
                    if self.phase == .dictating { self.takeDown(words, from: start, to: end, isOver: isOver) } else { self.got(words) }
                }
                if ended { self.taskEnded(failed: failure != nil) }
            }
        }
    }

    private func got(_ words: String) {
        guard words != text else { return }
        let previous = text
        let paused = Date().timeIntervalSince(changedAt) >= Self.wakePause
        text = words
        changedAt = Date()
        if dictatedAt != nil, phase != .hearing { return }
        switch phase {
        case .waiting:
            if let (at, after) = WakeWord.addressed(words, previous: previous, paused: paused) {
                AudioServicesPlaySystemSound(1113)
                onWake?()
                wakeAt = at
                heard = after
                hearingSince = Date()
                phase = .hearing
            }
        case .hearing:
            if needsWake {
                heard = WakeWord.afterWake(words, at: wakeAt) ?? heard
            } else {
                heard = carried.isEmpty ? words : carried + " " + words
            }
        case .busy:
            // While Sunday talks, only "Sunday" itself interrupts it, said near the start.
            if words.lowercased().hasPrefix("sunday"), let after = WakeWord.afterWake(words, at: 0) {
                AudioServicesPlaySystemSound(1113)
                onWake?()
                needsWake = true
                wakeAt = 0
                heard = after
                hearingSince = Date()
                phase = .hearing
            }
        case .off, .dictating:
            break
        }
    }

    private func takeDown(_ words: String, from start: TimeInterval, to end: TimeInterval, isOver: Bool) {
        guard !words.isEmpty else { return }
        failures = 0
        transcript.take(words, from: start, to: end, isOver: isOver)
        heard = carried.isEmpty ? transcript.text : carried + " " + transcript.text
        onDictated?(heard)
    }

    private func taskEnded(failed: Bool) {
        // On-device recognition ends a task after a long silence; start another.
        if phase == .dictating {
            if closing { return endDictating() }
            failures = failed ? failures + 1 : 0
            if failures == 5 {
                endDictating()
                onDictationFailed?()
                return
            }
            carried = heard
            if running { restartTask(needingWake: false) }
            return
        }
        if phase == .hearing {
            if closing || (!held && !heard.isEmpty) { finish(); return }
            if held {
                carried = heard
                if running { restartTask(needingWake: false) }
                return
            }
        }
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
        if let since = dictatedAt, phase == .waiting || phase == .busy {
            // Room talk that never pauses can't keep the wake word off.
            if quiet > 1.5 || now.timeIntervalSince(since) > 8 {
                dictatedAt = nil
                restartTask(needingWake: true)
            }
            return
        }
        switch phase {
        case .hearing where closing:
            if now.timeIntervalSince(closedAt) > 1.2 { finish() }
        case .dictating where closing:
            if now.timeIntervalSince(closedAt) > 1.2 { endDictating() }
        case .hearing where held:
            break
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
}
