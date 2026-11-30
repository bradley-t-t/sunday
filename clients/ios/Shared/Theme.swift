import SwiftUI
import UIKit

/// Sunday's tokens: black, white and glass, and no other color. The ink is black in light and
/// white in dark, with the system's own labels on top. A state (online, the truck locked, a run
/// that failed) is told by its symbol and its words, never by a color. Light and dark follow the
/// phone.
enum Theme {
    /// The ink: his bubble, the main buttons, the active voice state, links, toggles. Black in
    /// light, white in dark. The app's asset catalog has the same as AccentColor.
    static let accent = Color(light: 0x000000, dark: 0xFFFFFF)
    /// What sits on the ink: white in light, black in dark.
    static let onAccent = Color(light: 0xFFFFFF, dark: 0x000000)
    /// A switch that's on: the ink in light, a mid gray in dark, where the switch's white knob
    /// would vanish into white.
    static let switchOn = Color(light: 0x000000, dark: 0x9A9A9A)
    /// The app icon's gradient, top to bottom: near black to black, with the white sun on it.
    static let iconTop = Color(hex: 0x1C1C1E)
    static let iconBottom = Color(hex: 0x000000)

    /// A truck button, a glass card of rows, and a chat bubble.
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
    init(hex: UInt32, opacity: Double = 1) {
        self.init(.sRGB,
                  red: Double((hex >> 16) & 0xFF) / 255,
                  green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255,
                  opacity: opacity)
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

/// What Sunday's voice is doing, with the same words and colors on every platform.
enum Mood: String, Codable, Hashable {
    case off, idle, listening, thinking, speaking, trouble

    var label: String {
        switch self {
        case .off: return "Mic off"
        case .idle: return "Ready"
        case .listening: return "Listening"
        case .thinking: return "Thinking"
        case .speaking: return "Speaking"
        case .trouble: return "Something went wrong"
        }
    }

    /// The ink while it's hearing, speaking or in trouble (with the triangle), gray otherwise.
    var color: Color {
        switch self {
        case .listening, .speaking, .trouble: return Theme.accent
        default: return .secondary
        }
    }

    /// Something is happening: hearing a question, working on it, or saying the answer.
    var active: Bool { self == .listening || self == .thinking || self == .speaking }
    /// The level bars move with the mic or the voice.
    var moves: Bool { self == .listening || self == .speaking }
}

/// Four level bars that follow the mic or the voice. `phase` (seconds) keeps them from moving in
/// lockstep; without it they sit still, as in a widget.
struct LevelBars: View {
    var level: Double
    var color: Color = Theme.accent
    var height: CGFloat = 16
    var phase: Double?

    private static let shape: [Double] = [0.55, 1.0, 0.78, 0.42]

    var body: some View {
        HStack(alignment: .center, spacing: height * 0.16) {
            ForEach(0..<4, id: \.self) { i in
                Capsule()
                    .fill(color)
                    .frame(width: max(2.5, height * 0.19), height: bar(i))
            }
        }
        .frame(height: height)
        .animation(.easeOut(duration: 0.15), value: level)
        .accessibilityHidden(true)
    }

    private func bar(_ i: Int) -> CGFloat {
        let floor = 0.22
        var s = Self.shape[i]
        if let phase { s *= 0.72 + 0.28 * sin(phase * 7 + Double(i) * 1.7) }
        let v = floor + (1 - floor) * min(1, max(0, level)) * s
        return height * v
    }
}

/// Whether something is up, without a color: a solid ink dot when it is, a hollow ring when it
/// isn't. The words beside it say the rest.
struct StatusDot: View {
    var up: Bool
    var size: CGFloat = 8

    var body: some View {
        Group {
            if up {
                Circle().fill(Theme.accent)
            } else {
                Circle().strokeBorder(Theme.accent, lineWidth: max(1.2, size * 0.18))
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The voice state's mark: a gray dot when ready, `mic.slash` when the mic is off, bars while
/// listening or speaking, a spinner while thinking, a triangle for trouble. `still` draws no
/// spinner, for a widget or Live Activity.
struct VoiceMark: View {
    var mood: Mood
    var level: Double = 0.5
    var phase: Double?
    var still = false
    var size: CGFloat = 16

    var body: some View {
        Group {
            switch mood {
            case .off:
                Image(systemName: "mic.slash").font(.system(size: size * 0.85, weight: .semibold))
            case .idle:
                Circle().frame(width: size * 0.5, height: size * 0.5)
            case .listening, .speaking:
                LevelBars(level: level, color: mood.color, height: size, phase: phase)
            case .thinking:
                if still {
                    Image(systemName: "ellipsis").font(.system(size: size * 0.85, weight: .bold))
                } else {
                    ProgressView().controlSize(.small)
                }
            case .trouble:
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: size * 0.85, weight: .semibold))
            }
        }
        .foregroundStyle(mood.color)
        .frame(minWidth: size, minHeight: size)
        .accessibilityHidden(true)
    }
}
