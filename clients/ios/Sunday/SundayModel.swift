import ActivityKit
import Foundation
import SwiftUI
import UIKit
import WidgetKit

struct Exchange: Identifiable, Codable {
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
final class SundayModel: ObservableObject {
    @Published var history: [Exchange] = []
    @Published var speaking = false
    @Published var busy = false
    @Published var error: String?
    /// The question being answered and the answer's words, for the main screen.
    @Published var asking: String?
    @Published var answer: String?
    @Published var status = SharedStore.snapshot ?? StatusSnapshot()

    let voice = Voice()
    private let player = Player()
    private var replays: [UUID: [Data]] = [:]
    private var current: Task<Void, Never>?
    private var started = false
    private var activity: Activity<ListeningAttributes>?
    var demo = false

    private static var saved: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("history.json")
    }

    init() {
        if let data = try? Data(contentsOf: Self.saved),
           let old = try? JSONDecoder().decode([Exchange].self, from: data) {
            history = old.map { var e = $0; if e.status == .waiting || e.status == .speaking { e.status = .failed; e.note = "Interrupted" }; return e }
            if tidy() { save() }
        }
        player.onChange = { [weak self] playing in self?.speaking = playing }
        voice.onHeard = { [weak self] question in self?.heard(question) }
        voice.onWake = { [weak self] in self?.stopSpeaking(resume: false) }
        #if DEBUG
        demo = CommandLine.arguments.contains("-demo")
        #endif
    }

    /// What the orb shows.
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
        if let p = voice.problem { error = p }
        updateActivity()
        startFollowUps()
        await FollowUpFeed.askForNotifications()
        await refreshStatus()
    }

    // MARK: Follow-ups

    private var followUpTask: Task<Void, Never>?

    /// Anything that took longer than its question could wait, from wherever it was asked (the
    /// Pi's followups.py): it goes in the thread, and it's a notification while the app isn't
    /// in front. It's said aloud only while he's talking to the app (`stillTalking`), never on
    /// its own. The Pi holds each request open until one lands.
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
        SharedStore.rememberAnswer(asked: item.asked, said: item.text)
        WidgetCenter.shared.reloadAllTimelines()
        return id
    }

    /// How recently his last question on this phone was asked for an answer to it to be said
    /// aloud when it lands: past this he has moved on, and it waits in the thread.
    static let talkingWindow: TimeInterval = 180

    /// The last thing he asked this phone (by voice, tap or typing), and when.
    private var lastAsked: (id: UUID, at: Date)?

    /// He is talking to the app: it's open in front of him, nothing else is being said or heard,
    /// and `id` is the question he asked it a moment ago, still the last thing in the thread. On
    /// 2026-11-18 the app read out follow-ups nobody had just asked it for, only for being open.
    private func stillTalking(_ id: UUID) -> Bool {
        guard UIApplication.shared.applicationState == .active, !busy, !speaking,
              voice.phase != .hearing, history.last?.id == id, let last = lastAsked, last.id == id else { return false }
        return Date().timeIntervalSince(last.at) < Self.talkingWindow
    }

    private func followUp(_ item: FollowUpFeed.Item) async {
        guard let id = file(item) else { return }
        let inFront = UIApplication.shared.applicationState == .active
        if !inFront { await FollowUpFeed.notify(item) }
        FollowUpFeed.markSeen(item.n)     // in the thread, and a notification when the app isn't in front
        guard inFront, !busy, !speaking, voice.phase != .hearing else { return }
        asking = item.asked
        answer = item.text
        // Said aloud only when it answers the last question he asked this phone, while he's
        // still talking to it; anything else waits on the screen and in the thread.
        guard stillTalking(id), let wav = try? await SundayClient().followUpAudio(item.n),
              stillTalking(id) else { return }
        replays[id] = [wav]
        voice.hold()
        player.enqueue(wav)
        current = Task {
            await player.drain()
            if !Task.isCancelled { finished() }
        }
    }

    /// A follow-up's notification was tapped: show it on the main screen.
    func showFollowUp(asked: String, said: String) {
        guard !busy, !speaking else { return }
        asking = asked.isEmpty ? nil : asked
        answer = said
    }

    func refreshStatus() async {
        guard !demo else { return }
        status = await StatusFetch.fetch()
        WidgetCenter.shared.reloadAllTimelines()
    }

    func setAlwaysListen(_ on: Bool) async {
        Settings.alwaysListen = on
        await voice.setAlwaysListen(on)
        updateActivity()
    }

    // MARK: Talking

    /// The orb was tapped: stop Sunday talking, stop listening, or start listening.
    func tapOrb() async {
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

    private func heard(_ question: String) {
        let briefing = question.range(of: #"^(?:read me |give me |play )?(?:the |my )?(?:driving |morning )?briefing\W*$"#,
                                      options: [.regularExpression, .caseInsensitive]) != nil
        if briefing { self.briefing() } else { ask(question) }
    }

    /// Asks Sunday and plays the answer as it arrives, the same way the streaming shortcut does.
    func ask(_ text: String) {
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
        asking = text
        answer = nil
        lastAsked = (exchange.id, Date())
        history.append(exchange)
        save()
        let id = exchange.id
        busy = true
        updateActivity()
        current = Task {
            let client = SundayClient()
            let sid = String(UInt64.random(in: 100_000_000...999_999_999_999))
            var pieces: [Data] = []
            do {
                let (first, said) = try await client.start(sid, text: text)
                pieces.append(first)
                answer = said
                update(id) { $0.status = .speaking; $0.said = said }
                if let said { SharedStore.rememberAnswer(asked: text, said: said) }
                busy = false
                player.enqueue(first)
                while !Task.isCancelled, let wav = try await client.next(sid) {
                    pieces.append(wav)
                    player.enqueue(wav)
                }
                await player.drain()
                replays[id] = pieces
                update(id) { $0.status = .done }
            } catch {
                if !pieces.isEmpty { replays[id] = pieces }
                let message = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
                update(id) { $0.status = Task.isCancelled ? .done : .failed; $0.note = Task.isCancelled ? ($0.said == nil ? "Stopped" : nil) : message }
                if !Task.isCancelled { self.error = message }
            }
            busy = false
            if !Task.isCancelled { finished() }
        }
    }

    /// The driving briefing, read now whether or not CarPlay armed it (said by voice: "briefing").
    func briefing() {
        stopSpeaking(resume: false)
        voice.hold()
        error = nil
        asking = "Briefing"
        answer = nil
        let exchange = Exchange(asked: "Briefing")
        history.append(exchange)
        save()
        let id = exchange.id
        busy = true
        updateActivity()
        current = Task {
            let client = SundayClient()
            do {
                let said = try await client.briefingText()
                answer = said
                update(id) { $0.said = said; $0.status = .speaking }
                let wav = try await client.briefingAudio()
                replays[id] = [wav]
                busy = false
                player.enqueue(wav)
                await player.drain()
                update(id) { $0.status = .done }
            } catch {
                let message = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
                update(id) { $0.status = .failed; $0.note = message }
                self.error = message
            }
            busy = false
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
        voice.hold()
        pieces.forEach(player.enqueue)
        current = Task {
            await player.drain()
            if !Task.isCancelled { finished() }
        }
    }

    func stopSpeaking(resume: Bool) {
        current?.cancel()
        current = nil
        player.stop()
        busy = false
        if resume { voice.resume(); updateActivity() }
    }

    var speakingLevel: Double { player.level }

    func clearHistory() {
        history.removeAll()
        replays.removeAll()
        save()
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
        if let data = try? JSONEncoder().encode(keep) { try? data.write(to: Self.saved, options: .atomic) }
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
        let line: String
        switch mood {
        case .listening: line = "Listening…"
        case .thinking: line = "Thinking…"
        case .speaking: line = "Speaking"
        default: line = "Listening for “Sunday”"
        }
        let state = ListeningAttributes.ContentState(mood: mood, line: line)
        let content = ActivityContent(state: state, staleDate: nil)
        if open {
            if let activity {
                Task { await activity.update(content) }
            } else {
                activity = Activity<ListeningAttributes>.activities.first
                if let activity { Task { await activity.update(content) } }
                else { activity = try? Activity.request(attributes: ListeningAttributes(), content: content) }
            }
        } else if let a = activity ?? Activity<ListeningAttributes>.activities.first {
            activity = nil
            Task { await a.end(content, dismissalPolicy: .immediate) }
        }
    }

    #if DEBUG
    /// Launch with `-demo idle|listening|thinking|speaking|long|type|typelong|history|settings|widgets` to see a
    /// state for the design check, with no mic and nothing sent anywhere.
    func setUpDemo(_ name: String) {
        demo = true
        status = .sample
        history = [
            Exchange(asked: "Briefing", when: Date().addingTimeInterval(-11000), status: .done,
                     said: "Jim Zuriga’s follow-up is two days overdue, and Cody South’s is due today."),
            Exchange(asked: "Text Cody I’m running late", when: Date().addingTimeInterval(-6000), status: .done, said: "Sent."),
            Exchange(asked: "What’s the weather tomorrow?", when: Date().addingTimeInterval(-1600), status: .done,
                     said: "68 and cloudy in Springfield, rain likely after 3."),
            Exchange(asked: "Is the truck locked?", when: Date().addingTimeInterval(-600), status: .done,
                     said: "Locked at 7:40 PM, from your last command.")
        ]
        switch name {
        case "listening": voice.demo(.hearing, heard: "Is the truck locked and what’s on my calendar tomorrow?", level: 0.6)
        case "thinking": voice.demo(.busy, heard: ""); busy = true; asking = "Is the truck locked and what’s on my calendar tomorrow?"
        case "speaking":
            voice.demo(.busy, heard: ""); speaking = true; asking = "Is the truck locked and what’s on my calendar tomorrow?"
            answer = "The truck was locked at 7:40 PM. Tomorrow you have a 10 AM call with Cody South and the James Scott follow-up."
        case "long", "typelong":
            // An answer too long for the big orb: the orb moves up and the words become the thread.
            let q = "What have you done today?"
            let said = "This morning I fixed the truck start check, so a start that Uconnect reports twice now counts as running instead of refused. "
                + "I rebuilt the iPhone app on the new voice-first screen and put it on your phone once Xcode was signed back in. "
                + "The pipeline calendar sync is caught up, the James Scott follow-up is on the calendar for tomorrow, and the email check has been green all night. "
                + "The truck is locked at home, and it's 68 and cloudy in Springfield with rain likely after 3. "
                + "Two things still need you: the Microsoft mail credentials for rh-mail, and a look at the Garden Club server, which has been timing out on ssh."
            history.append(Exchange(asked: q, when: Date().addingTimeInterval(-20), status: .speaking, said: said))
            voice.demo(.busy, heard: ""); speaking = true; asking = q; answer = said
        default: voice.demo(.waiting, heard: "")
        }
    }
    #endif
}
