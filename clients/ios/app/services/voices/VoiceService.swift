import AVFoundation
import Accelerate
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

    private let engine = AVAudioEngine()
    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
    private var request: SFSpeechAudioBufferRecognitionRequest? {
        didSet { sink.set(request) }
    }
    private nonisolated let sink = Sink()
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

    private static let wake = try! NSRegularExpression(pattern: "\\b(?:hey |ok |okay )?sunday\\b[,.!?]?\\s*",
                                                       options: [.caseInsensitive])
    /// "Sunday" counts only at the start of what was said or of a sentence, so "see you Sunday
    /// at the game" in room talk isn't a wake.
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
                if type == .began {
                    self.running = false
                    self.endDictating()
                } else if type == .ended { await self.revive() }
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

    /// Taking down a question right now.
    var hearing: Bool { phase == .hearing && !closing }

    /// The mic has been shut for longer than the moment a route change takes.
    func micMissing(_ now: Date) -> Bool {
        shutSince.map { now.timeIntervalSince($0) > Self.shutGrace } ?? false
    }

    static let shutGrace: TimeInterval = 1.5

    /// How loud the mic is right now, 0 to 1.
    var level: Double { Level.from(decibels: sink.loudness) }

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
        guard await authorized() else {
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

    private func authorized() async -> Bool {
        let speech = SFSpeechRecognizer.authorizationStatus() == .authorized ? .authorized : await withCheckedContinuation { c in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) }
        }
        let mic = await AVAudioApplication.requestRecordPermission()
        return speech == .authorized && mic
    }

    private func openMic() async -> Bool {
        if running { return true }
        let opened = await startEngine()
        if opened {
            running = true
            startTicker()
        } else if shutSince == nil {
            shutSince = Date()
            onMic?()
        }
        return opened
    }

    private func startEngine() async -> Bool {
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
        if shutSince == nil { shutSince = Date() }
        ticker?.cancel()
        ticker = nil
        phase = .off
        clear()
    }

    /// After an interruption or a route change (CarPlay, a call), open the mic again.
    private func revive() async {
        guard phase != .off else { return }
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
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
                heard = carried.isEmpty ? words : carried + " " + words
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

    /// Returns where the addressed "Sunday" starts and the words after it, or nil when there's none
    /// or it means the day ("Sunday night"). `previous` is the transcript before a pause.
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

/// All the words of one recognition task. Apple doesn't say whether the results after an utterance run on
/// from it or begin again without it, so this takes either.
struct Transcript {
    private(set) var text = ""
    /// The newest result, the words before it, and when in the audio it ends: 0 when iOS gave no times, as
    /// it may in partial results.
    private var words = "", before = "", end: TimeInterval = 0
    /// The recognizer marked the newest result as the end of an utterance.
    private var isOver = false
    /// The last stretch that ended, and whether the results since then begin after it.
    private var last: (words: String, before: String, end: TimeInterval)?
    private var beginsAgain = false

    mutating func take(_ new: String, from start: TimeInterval, to newEnd: TimeInterval, isOver newIsOver: Bool) {
        let old = Self.split(words), now = Self.split(new)
        let begins: Bool
        // Times can say it begins again, never that it doesn't: doubled words can be deleted, lost ones are gone.
        if end > 0, newEnd > 0, start > end {
            begins = true
        } else if isOver {
            // Running on, it still has most of the utterance's words.
            begins = old.filter(now.contains).count * 2 < old.count || now.count * 2 < old.count
        } else {
            // A correction never drops most of the words, except into digits.
            begins = now.count * 2 < old.count && !new.contains(where: \.isNumber)
        }
        if isOver || begins {
            last = (words, before, end)
            beginsAgain = begins
        } else if let last, last.end > 0, newEnd > 0, start > last.end {
            beginsAgain = true
        }
        if let last { before = beginsAgain ? Self.join(last.before, last.words) : last.before }
        (words, end, isOver) = (new, newEnd, newIsOver)
        text = Self.join(before, new)
    }

    private static func join(_ a: String, _ b: String) -> String { a.isEmpty ? b : a + " " + b }

    private static func split(_ text: String) -> [String] {
        text.lowercased().split { !$0.isLetter && !$0.isNumber && $0 != "'" && $0 != "’" }.map(String.init)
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
