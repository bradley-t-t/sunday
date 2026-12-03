import ActivityKit
import Foundation
import SwiftUI
import UIKit
import WidgetKit

struct Exchange: Identifiable, Codable, Equatable {
    var id = UUID()
    var asked: String
    var when = Date()
    var status: Status = .waiting
    var note: String?
    var said: String?
    /// The Pi's number for the follow-up this entry carries, if it came as one.
    var followUp: Int?

    enum Status: String, Codable { case waiting, speaking, done, failed }

    /// The question with case, punctuation and spacing ignored, so "what time is it?" and
    /// "What time is it?" are the same request.
    var key: String {
        asked.lowercased().components(separatedBy: CharacterSet.alphanumerics.inverted).filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// Still being answered.
    var live: Bool { status == .waiting || status == .speaking }

    /// One request, one entry. When the same question comes in twice in a row within a couple of
    /// minutes (said with "Sunday" and then again by tap, the shortcut, a retry), only one is kept:
    /// the newest one that's answered or still being answered, or else the newest one. So a question
    /// that was cut off or went unanswered never sits next to its answered twin.
    static func merged(_ list: [Exchange], within: TimeInterval = 120) -> [Exchange] {
        var out: [Exchange] = []
        for e in list {
            if let last = out.last, !e.key.isEmpty, last.key == e.key,
               abs(e.when.timeIntervalSince(last.when)) <= within {
                let lastCounts = last.live || last.said != nil
                let newCounts = e.live || e.said != nil
                if newCounts || !lastCounts { out[out.count - 1] = e }
                continue
            }
            out.append(e)
        }
        return out
    }
}

/// The app's state: the conversation, what's playing, and what the mic is doing.
@MainActor
final class SundayContext: ObservableObject {
    @Published var history: [Exchange] = []
    /// True while audio is playing; it goes false in the gaps between streamed pieces too. The
    /// Live Activity skips those gaps (see `updateActivity`).
    @Published var speaking = false { didSet { if speaking != oldValue { updateActivity() } } }
    @Published var busy = false
    @Published var error: String?
    @Published var status = SharedStore.snapshot ?? StatusSnapshot()
    /// The tab in front.
    @Published var tab: AppTab = .home

    let voice = Voice()
    private let player = Player()
    private var replays: [UUID: [Data]] = [:]
    private var current: Task<Void, Never>?
    private var started = false
    private var activity: Activity<ListeningAttributes>?
    /// The entry being answered or played, for the Live Activity's lines.
    private var playing: UUID?
    /// The Live Activity's last state, so an update that changes nothing isn't sent.
    private var sent: ListeningAttributes.ContentState?
    var demo = false

    /// The app's one SundayContext, for the Live Activity's Stop button (StopSundayIntent).
    static weak var running: SundayContext?

    private static var saved: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("history.json")
    }

    init() {
        Self.running = self
        do {
            let old = try JSONDecoder().decode([Exchange].self, from: Data(contentsOf: Self.saved))
            history = old.map { var e = $0; if e.live { e.status = .failed; e.note = "Interrupted" }; return e }
            if tidy() { save() }
        } catch CocoaError.fileReadNoSuchFile {
            // None saved yet.
        } catch {
            Log.failed("reading the saved history", error)
        }
        player.onChange = { [weak self] playing in self?.speaking = playing }
        voice.onHeard = { [weak self] question in self?.submit(question, spoken: true) }
        voice.onWake = { [weak self] in self?.stopSpeaking(resume: false) }
        #if DEBUG
        demo = CommandLine.arguments.contains("-demo")
        #endif
    }

    /// What the voice is doing (the composer's strip, the Live Activity).
    var mood: Mood {
        if speaking { return .speaking }
        if busy { return .thinking }
        switch voice.phase {
        case .hearing: return .listening
        case .waiting, .busy: return .idle
        case .off: return Settings.alwaysListen ? .idle : .off
        }
    }

    /// The first time the app comes up: open the mic for "Sunday" and read the Pi's status.
    func start() async {
        guard !started, !demo else { return }
        started = true
        voice.alwaysListen = Settings.alwaysListen
        voice.quietToFinish = Settings.pause
        if Settings.alwaysListen { await voice.startWaiting() }
        updateActivity()
        startFollowUps()
        await FollowUpFeed.askForNotifications()
        await refreshStatus()
    }

    // MARK: Follow-ups

    private var followUpTask: Task<Void, Never>?

    /// Anything that took longer than its question could wait, from wherever it was asked (the
    /// Pi's FollowUpService.py): it goes in the thread, and it's a notification only while the app
    /// isn't open in front of the user. It's said aloud only when the question came by voice and
    /// the speaker is still talking to the app (`stillTalking`). The Pi holds each request open until one lands.
    private func startFollowUps() {
        guard followUpTask == nil, !demo else { return }
        caughtUp()
        followUpTask = Task { [weak self] in
            var misses = 0
            while !Task.isCancelled, self != nil {
                do {
                    let items = try await FollowUpFeed.fetchNew(wait: 25)
                    misses = 0
                    for item in items {
                        await self?.followUp(item)
                        FollowUpFeed.markSeen(item.n)
                    }
                } catch {
                    // Once for each run of failures.
                    if misses == 0 { Log.failed("reading the follow-ups", error) }
                    misses += 1
                    try? await Task.sleep(for: .seconds(min(60, 5 * misses)))
                }
            }
        }
    }

    /// The app is up again: what a background refresh read meanwhile goes in the thread (it
    /// was already a notification).
    func caughtUp() {
        for item in FollowUpFeed.takeStash() { _ = file(item) }
    }

    /// Puts a follow-up in the thread: the question it answers gets the answer, anything else
    /// comes in as its own entry. Nil when it's there already.
    private func file(_ item: FollowUpFeed.Item) -> UUID? {
        guard !history.contains(where: { $0.followUp == item.n }) else { return nil }
        let key = Exchange(asked: item.asked).key
        let id: UUID
        if let i = history.lastIndex(where: { !key.isEmpty && $0.key == key && !$0.live
                                              && Date().timeIntervalSince($0.when) < 12 * 3600 }) {
            history[i].said = item.text
            history[i].status = .done
            history[i].note = nil
            history[i].followUp = item.n
            id = history[i].id
        } else {
            var e = Exchange(asked: item.asked.isEmpty ? "Follow-up" : item.asked, status: .done, said: item.text)
            e.followUp = item.n
            history.append(e)
            id = e.id
        }
        save()
        SharedStore.rememberAnswer(said: item.text)
        WidgetCenter.shared.reloadAllTimelines()
        return id
    }

    /// How recently the last question on this phone was asked for its answer to be said aloud
    /// when it lands: past this the speaker has moved on, and it waits in the thread.
    static let talkingWindow: TimeInterval = 180

    /// The last thing asked on this phone (by voice, tap or typing), when, and whether it was said.
    private var lastAsked: (id: UUID, at: Date, spoken: Bool)?

    /// The speaker is talking to the app: it's open in front, nothing else is being said or heard,
    /// and `id` is the question said (not typed) to it a moment ago, still the last thing in
    /// the thread. Only then is a late answer said aloud.
    private func stillTalking(_ id: UUID) -> Bool {
        guard UIApplication.shared.applicationState == .active, !busy, !speaking,
              voice.phase != .hearing, history.last?.id == id, let last = lastAsked, last.id == id,
              last.spoken else { return false }
        return Date().timeIntervalSince(last.at) < Self.talkingWindow
    }

    private func followUp(_ item: FollowUpFeed.Item) async {
        guard let id = file(item) else { return }
        // Open in front, it's in the thread on screen: no notification on top.
        let inFront = UIApplication.shared.applicationState == .active
        if !inFront { await FollowUpFeed.notify(item) }
        FollowUpFeed.markSeen(item.n)
        guard inFront, stillTalking(id) else { return }
        let wav: Data
        do { wav = try await SundayClient().followUpAudio(item.n) } catch {
            Log.failed("reading a follow-up's audio", error)
            return
        }
        guard stillTalking(id) else { return }
        replays[id] = [wav]
        playing = id
        voice.hold()
        player.enqueue(wav)
        finishOnceDrained()
    }

    /// Plays an answer again: the sound kept from when it was said, or for a follow-up, its
    /// words as sound from the Pi.
    func play(_ e: Exchange) async {
        if canReplay(e.id) { replay(e.id); return }
        guard let n = e.followUp, !demo else { return }
        do {
            let wav = try await SundayClient().followUpAudio(n)
            replays[e.id] = [wav]
            replay(e.id)
        } catch {
            self.error = error.localizedDescription
        }
    }

    /// Publishes the Pi's status and the Home counts at once, then adds the routine lines when
    /// that slower request comes back, into whatever is newest by then.
    func refreshStatus() async {
        guard !demo else { return }
        var s = await StatusFetch.fetch()
        fillHomeLines(&s)
        status = s
        SharedStore.snapshot = s
        WidgetCenter.shared.reloadAllTimelines()
        guard let list = try? await SundayClient().routines() else { return }
        let before = SharedStore.snapshot ?? status
        var stored = before
        fillRoutineLines(list, &stored)
        fillRoutineLines(list, &status)
        guard stored != before else { return }
        SharedStore.snapshot = stored
        WidgetCenter.shared.reloadAllTimelines()
    }

    // MARK: What the widgets list

    /// The Home page as HomeStore keeps it on disk (HomeStore.file, written on every update).
    private static var homeFile: URL { URL.cachesDirectory.appending(path: "home-page.json") }
    private struct SavedHome: Decodable {
        struct Body: Decodable { var home: HomePage? }
        var data: Body?
    }

    /// Fills the Home counts and their rows from the Home page's last copy, keeping the routine
    /// rows. Left as is when the copy can't be read.
    private func fillHomeLines(_ s: inout StatusSnapshot) {
        guard let data = try? Data(contentsOf: Self.homeFile),
              let page = (try? JSONDecoder().decode(SavedHome.self, from: data))?.data?.home else { return }
        s.needsYou = page.attention.count
        s.working = page.working.count
        let needs = page.attention.map { WidgetRow(title: $0.title, side: "Needs you", kind: "needs") }
        let working = page.working.map { item in
            // Home shows a running item's time since it started; a widget can't tick, so minutes.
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
    /// the Home rows.
    private func fillRoutineLines(_ list: RoutineList, _ s: inout StatusSnapshot) {
        let all = list.all
        let failing = all.filter { $0.result == "failed" }
        s.failingRoutines = failing.count
        let failed = failing.map { WidgetRow(title: $0.name, side: $0.sideText, kind: "failed") }
        var next: [WidgetRow] = []
        if let r = all.first(where: { $0.next != nil && !["running", "failed", "paused"].contains($0.result) }) {
            s.nextRoutine = "\(r.name) \(r.sideText)"
            next = [WidgetRow(title: r.name, side: r.sideText, kind: "next")]
        } else {
            s.nextRoutine = ""
        }
        let home = s.rows.filter { $0.kind == "needs" || $0.kind == "working" }
        s.rows = Array((home + failed + next).prefix(4))
    }

    /// A status the Pi sent with something else (a truck button's answer).
    func apply(_ newStatus: StatusSnapshot) {
        status = newStatus
        SharedStore.snapshot = newStatus
        WidgetCenter.shared.reloadAllTimelines()
    }

    func setAlwaysListen(_ on: Bool) async {
        Settings.alwaysListen = on
        await voice.setAlwaysListen(on)
        updateActivity()
    }

    // MARK: Talking

    /// The mic button: stop Sunday talking, stop listening, or start listening.
    func tapMic() async {
        if speaking || busy { stopSpeaking(resume: true); return }
        if voice.phase == .hearing { voice.cancelHearing(); updateActivity(); return }
        await listenNow()
    }

    func listenNow() async {
        stopSpeaking(resume: false)
        error = nil
        await voice.listenNow()
        if let p = voice.problem { error = p }
        updateActivity()
    }

    /// Something said, typed or picked from a suggestion. Said by voice it's answered aloud;
    /// typed or tapped it's answered in text only. Either way the answer lands in the chat.
    func submit(_ question: String, spoken: Bool = false) {
        // A routine's page is open: the message is about that routine, so it goes to its chat
        // with its id and is answered against it, never to the general conversation.
        if let routine = openRoutine {
            Task { await routine.send(question) }
            return
        }
        ask(question, spoken: spoken)
    }

    /// The chat of the routine whose page is open, if one is.
    weak var openRoutine: RoutineChatContext?

    /// Asks Sunday and plays the answer as it arrives, the same way the streaming shortcut does.
    func ask(_ text: String, spoken: Bool = true) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let exchange = Exchange(asked: text)
        // The same question is already being answered (it came in twice, say by voice and by the
        // shortcut): let that answer finish instead of starting over with a second entry.
        if let last = history.last, last.live, last.key == exchange.key, busy || speaking,
           exchange.when.timeIntervalSince(last.when) < 60 {
            voice.hold()
            return
        }
        stopSpeaking(resume: false)
        voice.hold()
        error = nil
        lastAsked = (exchange.id, Date(), spoken)
        history.append(exchange)
        save()
        let id = exchange.id
        playing = id
        busy = true
        updateActivity()
        current = Task {
            let client = SundayClient()
            let sid = String(UInt64.random(in: 100_000_000...999_999_999_999))
            var pieces: [Data] = []
            do {
                let (first, said) = try await client.start(sid, text: text, chat: !spoken)
                pieces.append(first)
                update(id) { $0.status = spoken ? .speaking : .waiting; $0.said = said }
                if let said { SharedStore.rememberAnswer(said: said) }
                busy = false
                if spoken { player.enqueue(first) }
                while !Task.isCancelled, let wav = try await client.next(sid) {
                    pieces.append(wav)
                    if spoken { player.enqueue(wav) }
                }
                if spoken {
                    await player.drain()
                    replays[id] = pieces
                }
                update(id) { $0.status = .done }
            } catch {
                if spoken, !pieces.isEmpty { replays[id] = pieces }
                let message = error.localizedDescription
                update(id) { $0.status = Task.isCancelled ? .done : .failed; $0.note = Task.isCancelled ? ($0.said == nil ? "Stopped" : nil) : message }
                if !Task.isCancelled { self.error = message }
            }
            busy = false
            if !Task.isCancelled { finished() }
        }
    }

    private func finishOnceDrained() {
        current = Task {
            await player.drain()
            if !Task.isCancelled { finished() }
        }
    }

    private func finished() {
        voice.resume()
        updateActivity()
        WidgetCenter.shared.reloadAllTimelines()
        Task { await refreshStatus() }
    }

    func canReplay(_ id: UUID) -> Bool { replays[id] != nil }

    func replay(_ id: UUID) {
        guard let pieces = replays[id] else { return }
        stopSpeaking(resume: false)
        playing = id
        voice.hold()
        pieces.forEach(player.enqueue)
        finishOnceDrained()
    }

    func stopSpeaking(resume: Bool) {
        current?.cancel()
        current = nil
        player.stop()
        busy = false
        if resume { voice.resume(); updateActivity() }
    }

    /// Why the last thing didn't work, while nothing else is going on.
    var trouble: String? { mood.active ? nil : (error ?? voice.problem) }

    func dismissTrouble() {
        error = nil
        voice.problem = nil
    }

    /// Folds repeated requests into one entry (see `Exchange.merged`). True if anything changed.
    @discardableResult
    private func tidy() -> Bool {
        let kept = Exchange.merged(history)
        guard kept.count != history.count else { return false }
        let ids = Set(kept.map(\.id))
        replays = replays.filter { ids.contains($0.key) }
        history = kept
        return true
    }

    private func save() {
        tidy()
        let keep = Array(history.suffix(200))
        do { try JSONEncoder().encode(keep).write(to: Self.saved, options: .atomic) } catch { Log.failed("saving the history", error) }
    }

    private func update(_ id: UUID, _ change: (inout Exchange) -> Void) {
        guard let i = history.firstIndex(where: { $0.id == id }) else { return }
        change(&history[i])
        save()
    }

    // MARK: Live Activity (lock screen and Dynamic Island while the mic is open)

    func updateActivity() {
        guard !demo, ActivityAuthorizationInfo().areActivitiesEnabled else { return }
        let open = voice.phase != .off
        let entry = history.first { $0.id == playing }
        // A spoken reply that is still streaming counts as speaking, even while the player waits
        // for its next piece. Stop clears `current` and the end of the reply marks the entry done.
        let mood = current != nil && entry?.status == .speaking ? .speaking : self.mood
        let line = mood.active ? mood.label : "Listening for “Sunday”"
        let detail: String
        switch mood {
        case .idle, .listening: detail = "Say its name, or tap to talk"
        case .speaking: detail = entry?.said ?? ""
        default: detail = ""
        }
        let said = mood == .thinking || mood == .speaking ? (entry?.asked ?? "") : ""
        let state = ListeningAttributes.ContentState(mood: mood, line: line, detail: Self.short(detail), said: Self.short(said))
        let content = ActivityContent(state: state, staleDate: nil)
        if open {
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
