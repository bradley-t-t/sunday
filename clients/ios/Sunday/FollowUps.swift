import BackgroundTasks
import UIKit
import UserNotifications

/// Anything that took longer than its question could wait, from wherever it was asked (the
/// Pi's followups.py, through the gateway's /car/followups). SundayModel reads it while the
/// app runs, which with Always listen on is most of the time, and a background refresh reads
/// it while the app is asleep. Apple's push isn't used: a personal team gets none.
enum FollowUpFeed {
    struct Item: Codable {
        let n: Int
        let asked: String
        let text: String
        let at: Double?
        let from: String?
        /// The answer summed up for the notification, two sentences at most (from the Pi).
        let brief: String?
    }

    static let refreshID = "com.trentontaylor.sunday.followups"
    static let thread = "sunday-followups"
    private static let seenKey = "followups-seen"
    private static let stashKey = "followups-stash"

    /// The ones newer than what this phone has seen, oldest first. The first time, none: it
    /// starts from now, not from everything the Pi has kept. Nothing is marked seen here, only
    /// once it is in the thread or a notification (markSeen): on 2026-11-18 one was marked seen
    /// as it arrived, the app was stopped before it was filed, and it never showed anywhere.
    static func fetchNew(wait: Int) async throws -> [Item] {
        let defaults = UserDefaults.standard
        let seen = defaults.object(forKey: seenKey) as? Int
        let got = try await SundayClient().followUps(after: seen ?? 0, wait: seen == nil ? 0 : wait)
        guard let seen else {
            defaults.set(got.latest, forKey: seenKey)
            return []
        }
        if got.items.isEmpty && got.latest < seen {
            defaults.set(got.latest, forKey: seenKey)   // the Pi started its list again
            return []
        }
        return got.items.filter { $0.n > seen }.sorted { $0.n < $1.n }
    }

    static func markSeen(_ n: Int) {
        let defaults = UserDefaults.standard
        if n > (defaults.object(forKey: seenKey) as? Int ?? 0) { defaults.set(n, forKey: seenKey) }
    }

    /// Ones read while the app was asleep, kept for the thread the next time it's up.
    static func stash(_ items: [Item]) {
        guard !items.isEmpty else { return }
        let all = takeStash() + items
        if let data = try? JSONEncoder().encode(Array(all.suffix(50))) { UserDefaults.standard.set(data, forKey: stashKey) }
    }

    static func takeStash() -> [Item] {
        let defaults = UserDefaults.standard
        guard let data = defaults.data(forKey: stashKey) else { return [] }
        defaults.removeObject(forKey: stashKey)
        return (try? JSONDecoder().decode([Item].self, from: data)) ?? []
    }

    // MARK: Notifications

    static func askForNotifications() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
    }

    /// A follow-up's notification says what came back in two sentences at most, with no copy
    /// of his question: on 2026-11-30 he asked for that, after notifications that repeated
    /// what he had typed above the whole answer. The thread has the rest.
    static func notify(_ item: Item) async {
        let content = UNMutableNotificationContent()
        content.title = "Sunday"
        content.body = brief(item.brief?.isEmpty == false ? item.brief! : item.text)
        content.userInfo = ["asked": item.asked, "said": item.text]
        content.sound = .default
        content.threadIdentifier = thread
        content.interruptionLevel = .active
        let request = UNNotificationRequest(identifier: "followup-\(item.n)", content: content, trigger: nil)
        try? await UNUserNotificationCenter.current().add(request)
    }

    /// `text` as two sentences at most, plain: Markdown's marks dropped and lines run together.
    static func brief(_ text: String, sentences: Int = 2, limit: Int = 220) -> String {
        var plain = text.replacingOccurrences(of: #"(?m)^\s*(?:[-*+•]|\d+[.)]|#+)\s+"#, with: "",
                                              options: .regularExpression)
        plain = plain.replacingOccurrences(of: #"\[([^\]]*)\]\([^)]*\)"#, with: "$1", options: .regularExpression)
        plain = plain.replacingOccurrences(of: #"[*_`~]+"#, with: "", options: .regularExpression)
        plain = plain.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        guard let pattern = try? NSRegularExpression(pattern: #"[^.!?]+(?:[.!?]+["')\]]*|$)"#) else { return plain }
        let found = pattern.matches(in: plain, range: NSRange(plain.startIndex..., in: plain))
            .compactMap { Range($0.range, in: plain).map { plain[$0].trimmingCharacters(in: .whitespaces) } }
            .filter { !$0.isEmpty }
        var out = found.prefix(sentences).joined(separator: " ")
        if out.isEmpty { out = plain }
        if out.count > limit, let cut = out.prefix(limit).lastIndex(of: " ") {
            out = String(out[..<cut]) + "…"
        }
        return out
    }

    // MARK: Background refresh, while the app is asleep

    static func registerRefresh() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: refreshID, using: nil) { task in
            guard let task = task as? BGAppRefreshTask else { task.setTaskCompleted(success: false); return }
            scheduleRefresh()
            let work = Task {
                do {
                    let items = try await fetchNew(wait: 0)
                    for item in items { await notify(item) }
                    stash(items)
                    for item in items { markSeen(item.n) }
                    task.setTaskCompleted(success: true)
                } catch {
                    task.setTaskCompleted(success: false)
                }
            }
            task.expirationHandler = { work.cancel() }
        }
    }

    static func scheduleRefresh() {
        let request = BGAppRefreshTaskRequest(identifier: refreshID)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
        try? BGTaskScheduler.shared.submit(request)
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    /// A follow-up's notification was tapped: (the question, the answer).
    @MainActor static var onOpen: (@MainActor (String, String) -> Void)?

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        FollowUpFeed.registerRefresh()
        return true
    }

    func applicationDidEnterBackground(_ application: UIApplication) {
        FollowUpFeed.scheduleRefresh()
    }

    /// With the app in front, a follow-up is in the thread he's looking at and nothing more:
    /// he asked for no notifications while it's open (2026-11-30). The truck routine's is shown
    /// with its sound: it is the only word of what the truck did.
    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        switch notification.request.content.threadIdentifier {
        case TruckRoutine.thread: [.banner, .list, .sound]
        case FollowUpFeed.thread: []
        default: []
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse) async {
        let info = response.notification.request.content.userInfo
        let asked = info["asked"] as? String ?? "", said = info["said"] as? String ?? ""
        await MainActor.run { AppDelegate.onOpen?(asked, said) }
    }
}
