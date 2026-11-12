import SwiftUI

/// The Sunday look (Figma "Sunday iOS — Voice First", page "v4 — Voice first, overlay look"), taken from the
/// desktop overlay (popup/deck.css, popup/canvas.css): a deep navy field, glass panels with a
/// specular rim, Orbitron for labels, Rajdhani for words, JetBrains Mono for times, and the
/// deck's tones: cyan listening, sky thinking, mint answering, red trouble.
enum Palette {
    static let field = Color(hex: 0x03080E)
    static let bg = Color(hex: 0x030E18)
    static let bg2 = Color(hex: 0x051623)
    static let glass = Color(hex: 0x0A2232)
    static let sheet = Color(hex: 0x07161F)
    static let hair = Color.white.opacity(0.12)
    static let text = Color(hex: 0xE8FBFF)
    static let dim = Color(hex: 0xC4D9E1)
    static let faint = Color(hex: 0x8A9AA3)
    static let faint2 = Color(hex: 0x6F8089)
    static let cyan = Color(hex: 0x35E0FF)
    static let ice = Color(hex: 0xB4F6FF)
    static let mint = Color(hex: 0x4DF7C4)
    static let sky = Color(hex: 0x96D0FF)
    static let red = Color(hex: 0xFF5C6C)
    /// Text and glyphs that sit on the cyan.
    static let onCyan = Color(hex: 0x03141F)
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

/// The overlay's three faces, bundled in Shared/Fonts and named in each target's Info.plist.
enum DeckFont {
    enum Weight { case medium, semibold, bold }

    /// Orbitron: labels, the wordmark, the clock.
    static func display(_ size: CGFloat, _ w: Weight = .semibold) -> Font {
        .custom(w == .bold ? "Orbitron-Bold" : w == .medium ? "Orbitron-Medium" : "Orbitron-SemiBold", fixedSize: size)
    }
    /// Rajdhani: what is said, asked and written.
    static func body(_ size: CGFloat, _ w: Weight = .semibold) -> Font {
        .custom(w == .bold ? "Rajdhani-Bold" : w == .medium ? "Rajdhani-Medium" : "Rajdhani-SemiBold", fixedSize: size)
    }
    /// JetBrains Mono: times and values.
    static func mono(_ size: CGFloat, strong: Bool = false) -> Font {
        .custom(strong ? "JetBrainsMono-Medium" : "JetBrainsMono-Regular", fixedSize: size)
    }
}

/// What Sunday is doing, the way the deck's reactor shows it.
enum Mood: String, Codable, Hashable {
    case off, idle, listening, thinking, speaking

    /// The reactor's color (deck.css .reactor): cyan, sky while thinking, mint while answering.
    var reactor: Color {
        switch self {
        case .thinking: return Palette.sky
        case .speaking: return Palette.mint
        default: return Palette.cyan
        }
    }
    /// The state label's tone.
    var tone: Color {
        switch self {
        case .off, .idle: return Palette.faint
        case .listening: return Palette.cyan
        case .thinking: return Palette.sky
        case .speaking: return Palette.mint
        }
    }
    var label: String {
        switch self {
        case .off: return "Mic Off"
        case .idle: return "Standing By"
        case .listening: return "Listening"
        case .thinking: return "Thinking"
        case .speaking: return "Answering"
        }
    }
    var active: Bool { self == .listening || self == .thinking || self == .speaking }
}
