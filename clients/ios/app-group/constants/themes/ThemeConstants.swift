import SwiftUI
import UIKit

/// Sunday's tokens: black, white and glass, and no other color. The ink is black in light and
/// white in dark, with the system's own labels on top. A state (online, the truck locked, a run
/// that failed) is told by its symbol and its words, never by a color. Light and dark follow the
/// phone.
enum Theme {
    /// The ink: the user's bubble, the main buttons, the active voice state, links. Black in light,
    /// white in dark. The app's asset catalog has the same as AccentColor.
    static let accent = Color(light: 0x000000, dark: 0xFFFFFF)
    /// What sits on the ink: white in light, black in dark.
    static let onAccent = Color(light: 0xFFFFFF, dark: 0x000000)
    /// The app icon's gradient, top to bottom: near black to black, with the white sun on it.
    static let iconTop = Color(hex: 0x1C1C1E)
    static let iconBottom = Color(hex: 0x000000)

    /// A glass card (a truck button, a Home pane, the Ask field), a panel of rows, and a chat bubble.
    static let cardRadius: CGFloat = 22
    static let panelRadius: CGFloat = 26
    static let bubbleRadius: CGFloat = 20

    /// Behind a widget: a soft white-to-gray in light, gray-to-black in dark, so it reads as a
    /// pane of glass. In the clear and tinted Home Screen looks the system swaps in its own glass.
    static let widgetBackground = LinearGradient(
        colors: [Color(light: 0xFFFFFF, dark: 0x2A2A2A), Color(light: 0xE9E9E9, dark: 0x0B0B0B)],
        startPoint: .top, endPoint: .bottom)
}

extension Color {
    init(hex: UInt32) {
        self.init(.sRGB,
                  red: Double((hex >> 16) & 0xFF) / 255,
                  green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255)
    }

    /// A color with a light and a dark value, resolved wherever it's drawn (app or widget).
    init(light: UInt32, dark: UInt32) {
        func ui(_ hex: UInt32) -> UIColor {
            UIColor(red: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
                    blue: CGFloat(hex & 0xFF) / 255, alpha: 1)
        }
        self.init(uiColor: UIColor { $0.userInterfaceStyle == .dark ? ui(dark) : ui(light) })
    }
}

/// What Sunday's voice is doing, in the words the other Sunday apps use.
enum Mood: String, Codable, Hashable {
    case off, idle, listening, thinking, speaking

    var label: String {
        switch self {
        case .off: return "Mic off"
        case .idle: return "Ready"
        case .listening: return "Listening"
        case .thinking: return "Thinking"
        case .speaking: return "Speaking"
        }
    }

    /// The ink while it's hearing or speaking, gray otherwise.
    var color: Color {
        switch self {
        case .listening, .speaking: return Theme.accent
        default: return .secondary
        }
    }

    /// Something is happening: hearing a question, working on it, or saying the answer.
    var active: Bool { self == .listening || self == .thinking || self == .speaking }
}

// MARK: Times in words

extension Date {
    /// "4:55 PM".
    var shortTime: String { formatted(date: .omitted, time: .shortened) }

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

    /// "Today 4:55 PM", "Tomorrow 6:25 AM", or "Mon 6:25 AM".
    var nextName: String {
        let cal = Calendar.current
        if cal.isDateInToday(self) { return "Today " + shortTime }
        if cal.isDateInTomorrow(self) { return "Tomorrow " + shortTime }
        if abs(timeIntervalSinceNow) < 6 * 86400 { return formatted(.dateTime.weekday(.abbreviated)) + " " + shortTime }
        return formatted(.dateTime.month(.abbreviated).day()) + " " + shortTime
    }

    /// "5 minutes ago", "yesterday".
    var relativeName: String {
        if abs(timeIntervalSinceNow) < 45 { return "just now" }
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .full
        f.dateTimeStyle = .named
        return f.localizedString(for: self, relativeTo: Date())
    }
}
