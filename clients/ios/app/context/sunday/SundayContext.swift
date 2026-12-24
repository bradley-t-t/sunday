import ActivityKit
import Foundation
import UIKit
import WidgetKit

/// The app's state: the question being answered, what's playing, and what the mic is doing.
@MainActor
final class SundayContext {
    /// The question being answered, or the last one.
    private struct Exchange {
        let asked: String
        let at = Date()
        var said: String?
        /// From its first sound to its last, the gaps between streamed pieces included.
        var speaking = false

        /// The question with case, punctuation and spacing ignored, so "what time is it?" and
        /// "What time is it?" are the same request.
        var key: String { Self.key(asked) }

        static func key(_ asked: String) -> String {
            asked.lowercased().components(separatedBy: CharacterSet.alphanumerics.inverted).filter { !$0.isEmpty }.joined(separator: " ")
        }
    }

    let voice = Voice()
    let home = HomeFeed()
    let dictation: DictationContext
    private let player = Player()
    private var exchange: Exchange?
    /// True while audio is playing; it goes false in the gaps between streamed pieces too.
    private var speaking = false { didSet { if speaking != oldValue { updateActivity() } } }
    private var busy = false
    private var current: Task<Void, Never>?
    private var started = false
    private var activity: Activity<ListeningAttributes>?
    /// The Live Activity's last state, so an update that changes nothing isn't sent.
    private var sent: ListeningAttributes.ContentState?
    private(set) var demo = false

    private var interruptedAt: Date?
    private var namedAt: Date?
    private var failedAt: Date?
    private var newsAt: Date?
    /// What the Pi was already working on when the question was asked.
    private var workBefore: Set<String> = []
    /// The finger that is down: since when, and what it came down on.
    private var touch: (at: Date, answering: Bool, hearing: Bool)?
    private var opening: Task<Void, Never>?
    /// When the question or follow-up being answered or said began.
    private var beganAt = Date.distantPast
    /// When a finger or Stop last stopped an answer: a follow-up tapped before that isn't said.
    private var stoppedAt = Date.distantPast
    /// Tapped follow-ups that wait for what began after them, in the order they were tapped.
    private var waitingFollowUps: [(n: Int, tapped: Date)] = []

    /// The app's one SundayContext, for the Live Activity's Stop button (StopSundayIntent).
    static weak var running: SundayContext?

    init() {
        dictation = DictationContext(voice: voice)
        Self.running = self
        dictation.onStart = { [weak self] in self?.stopSpeaking(resume: false) }
        player.onChange = { [weak self] playing in self?.speaking = playing }
        voice.onHeard = { [weak self] question in self?.ask(question) }
        voice.onWake = { [weak self] in self?.heardName() }
        voice.onPhase = { [weak self] in
            self?.updateActivity(after: 0)
            self?.sayWaiting()
        }
        voice.onMic = { [weak self] in self?.updateActivity(after: Voice.shutGrace) }
        home.onChange = { [weak self] in self?.homeChanged() }
        #if DEBUG
        demo = DemoLaunch.name != nil
        #endif
    }

    /// The first time the app comes up: open the mic for "Sunday" and read the Pi's status.
    func start() async {
        guard !started, !demo else { return }
        started = true
        voice.alwaysListen = Settings.alwaysListen
        voice.quietToFinish = Settings.pause
        if Settings.alwaysListen { await voice.startWaiting() } else { voice.resume() }
        startFollowUps()
        await FollowUpFeed.askForNotifications()
        await refreshStatus()
    }

    /// Back in front: iOS may have kept the mic when it couldn't be reopened from the background.
    func reopenMic() async {
        guard started, Settings.alwaysListen, voice.shutSince != nil else { return }
        await voice.startWaiting()
    }

    /// Keeps the mic open for "Sunday" from now on.
    func alwaysListen() async {
        Settings.alwaysListen = true
        voice.alwaysListen = true
        voice.endDictating()
        if voice.phase == .off { await voice.startWaiting() }
    }

    /// Sunday is saying something, the gaps between streamed pieces included. Stop clears `current`.
    private var talking: Bool { speaking || (current != nil && exchange?.speaking == true) }

    /// A question is out, or its last words are being taken down.
    private var asking: Bool { busy || (voice.phase == .hearing && voice.closing) }

    private func facts(_ now: Date) -> ReactorFacts {
        ReactorFacts(
            reachable: home.reachable,
            micOpen: !voice.micMissing(now),
            talking: talking,
            hearing: voice.hearing,
            asking: asking,
            askedAt: busy ? exchange?.at : now,
            beganWork: busy && home.picture.working.contains { !workBefore.contains($0.id) },
            needsYou: home.picture.needsYou,
            working: home.picture.isWorking,
            interruptedAt: interruptedAt,
            namedAt: namedAt,
            failedAt: failedAt,
            newsAt: newsAt,
            finishedAt: home.finishedAt)
    }

    /// What Sunday is doing right now, for the Reactor.
    func reactor(_ now: Date) -> ReactorState { .resolve(facts(now), now: now) }

    /// The voice the Reactor moves to in that state, 0 to 1; nil when there's none.
    func level(_ state: ReactorState) -> Double? {
        switch state {
        case .you: return voice.level
        case .talking: return player.level
        default: return nil
        }
    }

    var operations: Int { max(1, home.picture.running) }
    var steps: Int { home.steps }

    /// A press this long is a hold: the question ends when the finger lifts.
    private static let holdTime: TimeInterval = 0.35

    /// A finger came down: whatever Sunday was doing stops, and it listens at once. Whether it was a
    /// tap or a hold shows when the finger lifts.
    func press() {
        guard touch == nil, !demo else { return }
        touch = (Date(), talking || busy, voice.phase == .hearing)
        if voice.phase == .hearing { voice.grip(); return }
        if talking { interruptedAt = Date() } else { namedAt = Date() }
        opening = Task { await listen(held: true) }
    }

    /// The finger left. A hold asks what was heard. A tap on Sunday answering or listening leaves it
    /// stopped; any other tap leaves it listening until a pause.
    func lift(_ how: ReactorCanvas.Lift) {
        guard let began = touch else { return }
        touch = nil
        let held = Date().timeIntervalSince(began.at) >= Self.holdTime
        let taken = how == .taken || (how == .swiped && !held)
        Task {
            await opening?.value
            if taken {
                if began.hearing { voice.letGo() } else { voice.cancelHearing() }
            } else if held {
                voice.endHearing()
            } else if began.answering || began.hearing {
                if began.answering { dropFollowUps() }
                voice.cancelHearing()
            } else {
                voice.letGo()
            }
        }
    }

    /// Listens until a pause (a control, a widget, the Action button, a link).
    func listenNow() async { await listen(held: false) }

    private func listen(held: Bool) async {
        stopSpeaking(resume: false)
        failedAt = nil
        if await !voice.listenNow(held: held) {
            voice.resume()
            fail("listening", "the microphone couldn't be opened")
        }
    }

    private func heardName() {
        if talking { interruptedAt = Date() } else { namedAt = Date() }
        failedAt = nil
        stopSpeaking(resume: false)
    }

    private func fail(_ what: String, _ why: String) {
        Log.failed(what, why)
        failedAt = Date()
        updateActivity()
        updateActivity(after: ReactorState.troubleTime)
    }

    /// Asks Sunday and plays the answer as it arrives, the same way the streaming shortcut does.
    func ask(_ text: String) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        // The same question is already being answered (it came in twice, say by voice and by the
        // shortcut): let that answer finish instead of starting over.
        if let last = exchange, busy || talking, last.key == Exchange.key(text), Date().timeIntervalSince(last.at) < 60 {
            voice.hold()
            return
        }
        stopSpeaking(resume: false)
        voice.hold()
        failedAt = nil
        exchange = Exchange(asked: text)
        beganAt = Date()
        workBefore = Set(home.picture.working.map(\.id))
        busy = true
        updateActivity()
        updateActivity(after: ReactorState.thinkingTime)
        current = Task {
            let client = SundayClient()
            let sid = String(UInt64.random(in: 100_000_000...999_999_999_999))
            do {
                let (first, said) = try await client.start(sid, text: text)
                try Task.checkCancellation()
                exchange?.said = said
                exchange?.speaking = true
                if let said { SharedStore.rememberAnswer(said: said) }
                busy = false
                player.enqueue(first)
                while let wav = try await client.next(sid) {
                    try Task.checkCancellation()
                    player.enqueue(wav)
                }
                await player.drain()
            } catch {
                guard !Task.isCancelled else { return }
                await player.drain()
                guard !Task.isCancelled else { return }
                fail("answering a question", error.localizedDescription)
            }
            if !Task.isCancelled { finished() }
        }
    }

    private func finished() {
        busy = false
        exchange?.speaking = false
        voice.resume()
        updateActivity()
        WidgetCenter.shared.reloadAllTimelines()
        Task { await refreshStatus() }
    }

    func stopSpeaking(resume: Bool) {
        current?.cancel()
        current = nil
        player.stop()
        busy = false
        exchange?.speaking = false
        if resume {
            dropFollowUps()
            voice.resume()
            updateActivity()
        }
    }

    private var followUpTask: Task<Void, Never>?

    /// Late answers from the Pi's FollowUpService.py. The Pi holds each request open until one arrives.
    private func startFollowUps() {
        guard followUpTask == nil else { return }
        followUpTask = Task { [weak self] in
            var misses = 0
            while !Task.isCancelled, self != nil {
                do {
                    let items = try await FollowUpFeed.fetchNew(wait: 25)
                    misses = 0
                    for item in items { await self?.followUp(item) }
                } catch {
                    // Once for each run of failures.
                    if misses == 0 { Log.failed("reading the follow-ups", error) }
                    misses += 1
                    try? await Task.sleep(for: .seconds(min(60, 5 * misses)))
                }
            }
        }
    }

    /// How recently the last question on this phone was asked for its answer to be said aloud
    /// when it lands: past this the speaker has moved on, and it's a notification.
    private static let talkingWindow: TimeInterval = 180

    private var inFront: Bool { UIApplication.shared.applicationState == .active }

    /// True when the app is in front, nothing else is being said, heard or dictated, and the follow-up answers
    /// the last question asked on this phone, not long ago.
    private func answersLast(_ item: FollowUpFeed.Item) -> Bool {
        guard inFront, !busy, !talking, voice.phase != .hearing, voice.phase != .dictating, let last = exchange, !last.key.isEmpty,
              last.key == Exchange.key(item.asked) else { return false }
        return Date().timeIntervalSince(last.at) < Self.talkingWindow
    }

    /// Said aloud when it answers the last question; otherwise it's a notification.
    private func followUp(_ item: FollowUpFeed.Item) async {
        SharedStore.rememberAnswer(said: item.text)
        WidgetCenter.shared.reloadAllTimelines()
        if inFront { newsAt = Date() }
        if answersLast(item) {
            let audio = Task { try await SundayClient().followUpAudio(item.n) }
            try? await Task.sleep(for: .seconds(ReactorState.newsTime))
            do {
                let wav = try await audio.value
                if answersLast(item) {
                    FollowUpFeed.markSeen(item.n)
                    exchange?.said = item.text
                    say(wav)
                    return
                }
            } catch {
                Log.failed("reading a follow-up's audio", error)
            }
        }
        await FollowUpFeed.notify(item)
        FollowUpFeed.markSeen(item.n)
    }

    /// Says a follow-up whose notification was tapped, over what began before the tap but not over
    /// what began after it: then it waits.
    func say(followUp n: Int, tapped: Date) async {
        do {
            let wav = try await SundayClient().followUpAudio(n)
            guard stoppedAt < tapped else { return }
            let isAnsweringNewer = beganAt > tapped && (busy || talking)
            guard !isAnsweringNewer, voice.phase != .hearing, voice.phase != .dictating else {
                waitingFollowUps.append((n, tapped))
                waitingFollowUps.sort { $0.tapped < $1.tapped }
                return
            }
            stopSpeaking(resume: false)
            exchange = nil
            say(wav)
        } catch {
            fail("reading a follow-up's audio", error.localizedDescription)
            sayWaiting()
        }
    }

    private func sayWaiting() {
        guard !waitingFollowUps.isEmpty, !busy, !talking, voice.phase == .waiting || voice.phase == .off else { return }
        let next = waitingFollowUps.removeFirst()
        Task { await say(followUp: next.n, tapped: next.tapped) }
    }

    private func dropFollowUps() {
        stoppedAt = Date()
        waitingFollowUps = []
    }

    private func say(_ wav: Data) {
        beganAt = Date()
        voice.hold()
        player.enqueue(wav)
        current = Task {
            await player.drain()
            if !Task.isCancelled { finished() }
        }
    }

    /// Reads the Pi's status, then adds the routine lines when that slower request comes back.
    private func refreshStatus() async {
        await StatusFetch.fetch()
        keep { fillHomeLines(&$0) }
        guard let list = try? await SundayClient().routines() else { return }
        keep { fillRoutineLines(list, &$0) }
    }

    private func homeChanged() {
        keep { fillHomeLines(&$0) }
        updateActivity()
    }

    private func keep(_ edit: (inout StatusSnapshot) -> Void) {
        if SharedStore.change(edit) { WidgetCenter.shared.reloadAllTimelines() }
    }

    /// Fills what needs the owner and what's running from the Pi's live picture, keeping the routine
    /// rows. Left as is until a picture has come in.
    private func fillHomeLines(_ s: inout StatusSnapshot) {
        guard home.seenAt != nil else { return }
        let picture = home.picture
        s.needsYou = picture.attention.count
        s.working = picture.working.count
        let needs = picture.attention.map { WidgetRow(title: $0.title, side: "Needs you", kind: "needs") }
        let working = picture.working.map { item in
            // A widget can't tick, so a running item's time since it started is in minutes.
            var side = ""
            if item.state == "running", let d = item.date, d < .now {
                let m = Int(Date.now.timeIntervalSince(d) / 60)
                side = m < 60 ? "\(m)m" : "\(m / 60)h"
            }
            return WidgetRow(title: item.title, side: side, kind: "working")
        }
        let routines = s.rows.filter { $0.kind == "failed" || $0.kind == "next" }
        s.rows = Array((needs + working + routines).prefix(4))
    }

    /// Fills the failing count, the next routine and their rows from the routine list, keeping
    /// the live picture's rows.
    private func fillRoutineLines(_ list: RoutineList, _ s: inout StatusSnapshot) {
        let failing = list.all.filter { $0.result == "failed" }
        s.failingRoutines = failing.count
        let failed = failing.map { WidgetRow(title: $0.name, side: $0.sideText, kind: "failed") }
        var next: [WidgetRow] = []
        if let r = list.all.first(where: { $0.next != nil && !["running", "failed", "paused"].contains($0.result) }) {
            s.nextRoutine = "\(r.name) \(r.sideText)"
            next = [WidgetRow(title: r.name, side: r.sideText, kind: "next")]
        } else {
            s.nextRoutine = ""
        }
        let home = s.rows.filter { $0.kind == "needs" || $0.kind == "working" }
        s.rows = Array((home + failed + next).prefix(4))
    }

    /// How long the Live Activity trusts a picture of the Pi it can't refresh.
    private static let pictureTime: TimeInterval = 600

    private func updateActivity(after seconds: TimeInterval) {
        Task {
            try? await Task.sleep(for: .seconds(seconds + 0.1))
            updateActivity()
        }
    }

    private func updateActivity() {
        guard !demo, ActivityAuthorizationInfo().areActivitiesEnabled else { return }
        // Dictation is on the chat's own screen: one already up stays, and none is started for it.
        guard voice.phase != .dictating || activity != nil else { return }
        let now = Date()
        let shown = ReactorState.resolve(facts(now).lasting, now: now)
        let detail: String
        switch shown {
        case .ready, .you: detail = "Say its name, or tap to talk"
        case .talking: detail = exchange?.said ?? ""
        default: detail = ""
        }
        let said = asking || talking ? (exchange?.asked ?? "") : ""
        let state = ListeningAttributes.ContentState(state: shown, detail: Self.short(detail), said: Self.short(said))
        // Only the picture behind these two can be out of date while the app is in the background.
        let fromHome = shown == .needsYou || (shown == .working && !asking)
        let content = ActivityContent(state: state, staleDate: fromHome ? home.seenAt?.addingTimeInterval(Self.pictureTime) : nil)
        if voice.phase != .off {
            if let activity {
                guard state != sent else { return }
                Task { await activity.update(content) }
            } else {
                activity = Activity<ListeningAttributes>.activities.first
                if let activity { Task { await activity.update(content) } }
                else {
                    do { activity = try Activity.request(attributes: ListeningAttributes(), content: content) } catch {
                        Log.failed("starting the live activity", error)
                    }
                }
            }
            sent = state
        } else if let a = activity ?? Activity<ListeningAttributes>.activities.first {
            activity = nil
            sent = nil
            Task { await a.end(content, dismissalPolicy: .immediate) }
        }
    }

    /// At most 200 characters, ending in "…" when cut, so an update stays under ActivityKit's 4 KB.
    private static func short(_ text: String) -> String {
        text.count <= 200 ? text : String(text.prefix(199)) + "…"
    }
}
