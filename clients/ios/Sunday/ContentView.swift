import SwiftUI

enum AppTab: Hashable {
    case chat, truck, activity, settings
}

/// The app: four tabs. Chat is the conversation and the way to talk; Truck has the truck's status,
/// its buttons, the routine and the briefing; Activity is the Pi's background jobs and the
/// follow-ups; Settings is how Sunday listens and where it lives.
struct ContentView: View {
    @EnvironmentObject var model: SundayModel
    @EnvironmentObject var pi: PiStore

    var body: some View {
        TabView(selection: $model.tab) {
            Tab("Chat", systemImage: "bubble.left.and.bubble.right", value: AppTab.chat) {
                ChatView()
            }
            Tab("Truck", systemImage: "truck.pickup.side", value: AppTab.truck) {
                TruckView()
            }
            Tab("Activity", systemImage: "checklist", value: AppTab.activity) {
                ActivityView()
            }
            .badge(pi.jobs?.active.count ?? 0)
            Tab("Settings", systemImage: "gearshape", value: AppTab.settings) {
                SettingsView()
            }
        }
    }
}

/// Where the Pi stands, for the Chat toolbar and Settings: Online, Offline or Claude is out.
struct Connection {
    var label: String
    var color: Color

    init(_ status: StatusSnapshot) {
        if status.fetchedAt == nil {
            label = "Connecting"
            color = .secondary
        } else if !status.piOnline {
            label = "Offline"
            color = Theme.danger
        } else if status.claudeOut == true {
            label = "Claude is out"
            color = Theme.warning
        } else {
            label = "Online"
            color = Theme.success
        }
    }
}

extension Date {
    /// "Today", "Yesterday", or "Wednesday, November 19".
    var dayName: String {
        let cal = Calendar.current
        if cal.isDateInToday(self) { return "Today" }
        if cal.isDateInYesterday(self) { return "Yesterday" }
        if cal.isDate(self, equalTo: Date(), toGranularity: .year) {
            return formatted(.dateTime.weekday(.wide).month(.wide).day())
        }
        return formatted(date: .complete, time: .omitted)
    }

    /// "Today 5:00 PM", "Tomorrow 6:35 AM", or "Mon 6:35 AM".
    var nextName: String {
        let cal = Calendar.current
        let time = formatted(date: .omitted, time: .shortened)
        if cal.isDateInToday(self) { return "Today " + time }
        if cal.isDateInTomorrow(self) { return "Tomorrow " + time }
        if abs(timeIntervalSinceNow) < 6 * 86400 { return formatted(.dateTime.weekday(.abbreviated)) + " " + time }
        return formatted(.dateTime.month(.abbreviated).day()) + " " + time
    }

    /// "5 minutes ago", "yesterday".
    var relativeName: String {
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .full
        f.dateTimeStyle = .named
        if abs(timeIntervalSinceNow) < 45 { return "just now" }
        return f.localizedString(for: self, relativeTo: Date())
    }
}

extension TimeInterval {
    /// "4m 10s", "1h 5m".
    var shortDuration: String {
        let s = Int(max(0, self))
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m \(s % 60)s" }
        return "\(s / 3600)h \((s % 3600) / 60)m"
    }
}
