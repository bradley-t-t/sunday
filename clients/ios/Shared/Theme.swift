import SwiftUI

/// The Sunday look (Figma "Sunday iOS — Voice First"): near-black, warm sun orb, one accent per state.
enum Palette {
    static let bg = Color(hex: 0x07080C)
    static let bg2 = Color(hex: 0x11131C)
    static let card = Color(hex: 0x161925)
    static let line = Color(hex: 0x262A38)
    static let text = Color(hex: 0xF4F2EE)
    static let dim = Color(hex: 0x8E92A3)
    static let faint = Color(hex: 0x5A5E6E)
    static let amber = Color(hex: 0xFFB547)
    static let sun = Color(hex: 0xFF7A45)
    static let violet = Color(hex: 0x8B7BFF)
    static let teal = Color(hex: 0x4FD1C5)
    static let green = Color(hex: 0x34D399)
    static let red = Color(hex: 0xF87171)
    static let ink = Color(hex: 0x1A1208)
}

extension Color {
    init(hex: UInt32, opacity: Double = 1) {
        self.init(.sRGB,
                  red: Double((hex >> 16) & 0xFF) / 255,
                  green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255,
                  opacity: opacity)
    }
}

/// What Sunday is doing, as the orb shows it.
enum Mood: String, Codable, Hashable {
    case off, idle, listening, thinking, speaking

    var light: Color {
        switch self {
        case .off: return Color(hex: 0x9A9AA6)
        case .idle: return Color(hex: 0xFFD08A)
        case .listening: return Color(hex: 0xFFE0A3)
        case .thinking: return Color(hex: 0xD6CFFF)
        case .speaking: return Color(hex: 0xB8FFF6)
        }
    }
    var mid: Color {
        switch self {
        case .off: return Color(hex: 0x4A4C58)
        case .idle: return Color(hex: 0xFF8A4C)
        case .listening: return Color(hex: 0xFFA040)
        case .thinking: return Palette.violet
        case .speaking: return Palette.teal
        }
    }
    var deep: Color {
        switch self {
        case .off: return Color(hex: 0x1E2029)
        case .idle: return Color(hex: 0xC2410C)
        case .listening: return Color(hex: 0xE2561E)
        case .thinking: return Color(hex: 0x3B2DB0)
        case .speaking: return Color(hex: 0x1E7FB8)
        }
    }
    /// The wash behind everything.
    var tint: Color {
        switch self {
        case .off: return Palette.faint
        case .idle: return Palette.sun
        case .listening: return Palette.amber
        case .thinking: return Palette.violet
        case .speaking: return Palette.teal
        }
    }
}

/// The orb itself, still: a lit sphere with a soft glow. The app animates around it.
struct OrbBall: View {
    var mood: Mood
    var size: CGFloat
    var glow = true

    var body: some View {
        Circle()
            .fill(RadialGradient(colors: [mood.light, mood.mid, mood.deep],
                                 center: UnitPoint(x: 0.36, y: 0.3),
                                 startRadius: 0, endRadius: size * 0.78))
            .frame(width: size, height: size)
            .shadow(color: glow ? mood.mid.opacity(0.55) : .clear, radius: size * 0.28)
    }
}
