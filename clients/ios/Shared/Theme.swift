import SwiftUI
import UIKit

/// Sunday 5's tokens: one accent used sparingly, the system's own backgrounds and labels, and
/// the system status colors. Light and dark both follow the phone.
enum Theme {
    /// The one accent: the primary button, his bubble, the active voice state, links, toggles.
    /// Light #3B5BDB, dark #748FFC. The app's asset catalog has the same as AccentColor.
    static let accent = Color(light: 0x3B5BDB, dark: 0x748FFC)
    /// The app icon's gradient, top to bottom.
    static let iconTop = Color(hex: 0x5C7CFA)
    static let iconBottom = Color(hex: 0x3B5BDB)

    /// The system colors read the same as the spec's success, warning and danger.
    static let success = Color.green
    static let warning = Color.orange
    static let danger = Color.red

    static let cardRadius: CGFloat = 12
    static let bubbleRadius: CGFloat = 18
    static let buttonRadius: CGFloat = 8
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

    var color: Color {
        switch self {
        case .listening, .speaking: return Theme.accent
        case .trouble: return Theme.danger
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
