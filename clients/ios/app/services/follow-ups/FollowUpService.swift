import BackgroundTasks
import UserNotifications

/// Late answers from the gateway's /car/followups, read while the app runs and by background
/// refresh while it sleeps. Apple gives a personal developer team no push, so one the app doesn't
/// claim within seconds is pushed by the Pi through the ntfy app, and its tap opens sunday://followup/<n>.
enum FollowUpFeed {
    struct Item: Decodable {
        let n: Int
        let asked: String
        let text: String
        /// The answer summed up for the notification, two sentences at most (from the Pi).
        let brief: String?
    }

    static let refreshID = "com.trentontaylor.sunday.followups"
    static let thread = "sunday-followups"
    private static let seenKey = "followups-seen"

    /// Unseen ones, oldest first; none on the first call. Doesn't mark them seen (markSeen does,
    /// once shown), so one that arrives as the app stops is read again next time.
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

    private static let mark = "followup-"

    /// The follow-up a notification is for, or nil when it's for something else.
    static func number(_ notification: String) -> Int? {
        notification.hasPrefix(mark) ? Int(notification.dropFirst(mark.count)) : nil
    }

    static func askForNotifications() async {
        do { _ = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) } catch {
            Log.failed("asking to show notifications", error)
        }
    }

    /// Claims it from the Pi's push; true when the phone already has the Pi's notification for it.
    /// Unreachable, it counts as not pushed: two notifications beat none.
    static func claim(_ item: Item) async -> Bool {
        do { return try await SundayClient().claimFollowUp(item.n) } catch {
            Log.failed("claiming a follow-up", error)
            return false
        }
    }

    /// sunday://followup/<n>, the tap on the Pi's pushed notification.
    static func number(link url: URL) -> Int? {
        url.host == "followup" ? Int(url.lastPathComponent) : nil
    }

    /// A follow-up's notification says what came back in two sentences at most, without the
    /// question. Tapped, the app says all of it.
    static func notify(_ item: Item) async {
        let content = UNMutableNotificationContent()
        content.title = "Sunday"
        content.body = brief(item.brief?.isEmpty == false ? item.brief! : item.text)
        content.sound = .default
        content.threadIdentifier = thread
        content.interruptionLevel = .active
        let request = UNNotificationRequest(identifier: mark + String(item.n), content: content, trigger: nil)
        do { try await UNUserNotificationCenter.current().add(request) } catch { Log.failed("showing a follow-up's notification", error) }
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

    static func registerRefresh() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: refreshID, using: nil) { task in
            guard let task = task as? BGAppRefreshTask else { task.setTaskCompleted(success: false); return }
            scheduleRefresh()
            let work = Task {
                do {
                    let items = try await fetchNew(wait: 0)
                    for item in items {
                        if !(await claim(item)) { await notify(item) }
                    }
                    if let newest = items.last { SharedStore.rememberAnswer(said: newest.text) }
                    for item in items { markSeen(item.n) }
                    task.setTaskCompleted(success: true)
                } catch {
                    Log.failed("the background refresh of follow-ups", error)
                    task.setTaskCompleted(success: false)
                }
            }
            task.expirationHandler = { work.cancel() }
        }
    }

    static func scheduleRefresh() {
        let request = BGAppRefreshTaskRequest(identifier: refreshID)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
        do { try BGTaskScheduler.shared.submit(request) } catch { Log.failed("scheduling the follow-up refresh", error) }
    }
}
