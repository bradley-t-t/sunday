import SwiftUI
import UIKit

enum Theme {
    /// The orange of the app icon's core, on every control. The app's asset catalog has the same as AccentColor.
    static let accent = sunday
    /// Black in light, white in dark.
    static let ink = Color(light: 0x000000, dark: 0xFFFFFF)
    /// What sits on the accent: white in light, black in dark.
    static let onAccent = Color(light: 0xFFFFFF, dark: 0x000000)
    /// Behind the Reactor: white in light, black in dark.
    static let ground = onAccent

    /// Behind the chat's side menu, and behind a bubble or a block of code.
    static let panel = Color(light: 0xF6F6F6, dark: 0x0D0D0D)
    static let well = Color(light: 0xF1F1F1, dark: 0x181818)
    /// Sunday's own color and trouble's, from ReactorParts.js HEX.
    static let sunday = Color(light: 0xC74600, dark: 0xFF9A3D)
    static let trouble = Color(light: 0xD8281C, dark: 0xFF4A40)
    /// The owner's color and thinking's, from the same HEX. Cyan is for marks in light, never text.
    static let owner = Color(light: 0x0091B5, dark: 0x3FDCFF)
    static let thinking = Color(light: 0x6A34DF, dark: 0xA974FF)
    /// What is finished, from the same HEX. For marks in light, never text.
    static let finished = Color(light: 0x0D964A, dark: 0x3FE482)

    /// Second to the ink, and still 4.5 to 1 on the ground, a panel and a well. The system's
    /// secondary isn't in light.
    static let quiet = Color(light: 0x68686E, dark: 0x9A9AA2)
    /// The edge of a panel, a card or a field.
    static let hairline = Color.primary.opacity(0.11)

    /// Behind a widget: a soft white-to-gray in light, gray-to-black in dark, so it reads as a
    /// pane of glass. In the clear and tinted Home Screen looks the system swaps in its own glass.
    static let widgetBackground = LinearGradient(
        colors: [Color(light: 0xFFFFFF, dark: 0x2A2A2A), Color(light: 0xE9E9E9, dark: 0x0B0B0B)],
        startPoint: .top, endPoint: .bottom)

    /// The mark's core in the Live Activity, from ReactorParts.js HEX; nil is ink.
    static func core(_ state: ReactorState) -> Color? {
        switch state {
        case .you: return Color(light: 0x0091B5, dark: 0x3FDCFF)
        case .ready, .news, .talking, .working: return sunday
        case .thinking: return Color(light: 0x6A34DF, dark: 0xA974FF)
        case .needsYou: return Color(light: 0x8A6D00, dark: 0xFFE03A)
        case .trouble, .micOff: return trouble
        default: return nil
        }
    }
}

/// How the chat moves: one spring for everything, and only a fade with Reduce Motion.
enum Motion {
    static func spring(_ still: Bool) -> Animation {
        still ? .easeOut(duration: 0.2) : .interpolatingSpring(stiffness: 380, damping: 32)
    }

    /// One symbol becoming another in a button.
    static func symbol(_ still: Bool) -> ContentTransition {
        still ? .opacity : .symbolEffect(.replace, options: .speed(2))
    }

    /// A line or a notice that arrives rises a little as it fades in.
    static func rise(_ still: Bool) -> AnyTransition {
        still ? .opacity : .offset(y: 8).combined(with: .opacity)
    }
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

extension Date {
    /// "4:55 PM".
    var shortTime: String { formatted(date: .omitted, time: .shortened) }
}
