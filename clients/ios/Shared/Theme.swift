import SwiftUI

/// The Sunday look (Figma "Sunday iOS — Voice First"), in Sunday's own colors, the ones its logo
/// and the desktop deck use (popup/build/logo.svg, popup/deck.css): deep navy, the logo's cyan and
/// ice, mint for ready, red for trouble.
enum Palette {
    static let bg = Color(hex: 0x030E18)
    static let bg2 = Color(hex: 0x051623)
    static let card = Color(hex: 0x071E2E)
    static let line = Color(hex: 0x253947)
    static let text = Color(hex: 0xE8FBFF)
    static let dim = Color(hex: 0xAFC2CC)
    static let faint = Color(hex: 0x7B8C95)
    static let cyan = Color(hex: 0x35E0FF)
    static let ice = Color(hex: 0xB4F6FF)
    static let sky = Color(hex: 0x96D0FF)
    static let mint = Color(hex: 0x4DF7C4)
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

/// What Sunday is doing, as the orb shows it.
enum Mood: String, Codable, Hashable {
    case off, idle, listening, thinking, speaking

    var light: Color {
        switch self {
        case .off: return Color(hex: 0x8FA3AD)
        case .idle: return Color(hex: 0xFFFFFF)
        case .listening: return Color(hex: 0xE8FBFF)
        case .thinking: return Color(hex: 0xE6F3FF)
        case .speaking: return Color(hex: 0xEFFFFA)
        }
    }
    var mid: Color {
        switch self {
        case .off: return Color(hex: 0x3A4E58)
        case .idle: return Palette.ice
        case .listening: return Palette.cyan
        case .thinking: return Palette.sky
        case .speaking: return Palette.mint
        }
    }
    var deep: Color {
        switch self {
        case .off: return Color(hex: 0x0E1A22)
        case .idle: return Palette.cyan
        case .listening: return Color(hex: 0x0A8FB8)
        case .thinking: return Color(hex: 0x2F6FB0)
        case .speaking: return Color(hex: 0x138A6E)
        }
    }
    /// The wash behind everything.
    var tint: Color {
        switch self {
        case .off: return Palette.faint
        case .idle: return Palette.cyan
        case .listening: return Palette.cyan
        case .thinking: return Palette.sky
        case .speaking: return Palette.mint
        }
    }
}

/// The orb itself, still: a lit sphere (idle, it is the logo's core) with a soft glow. The app animates around it.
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

/// Sunday's logo (popup/build/logo.svg) drawn as a view: the bright core, the ring with its
/// quarter arc from the top round to the right, and twelve ticks round the outside, in cyan.
/// Small sizes drop the ticks and thicken the ring, as the desktop's small icons do.
struct SundayMark: View {
    var size: CGFloat
    var ticks: Bool? = nil

    var body: some View {
        let showTicks = ticks ?? (size >= 44)
        let bold = !showTicks
        // The logo's units: ticks reach 384 from the centre, so 768 units fill the frame.
        let u = size / (showTicks ? 768 : 620)
        let ring: CGFloat = 262
        ZStack {
            if showTicks {
                ForEach(0..<12, id: \.self) { i in
                    let major = i % 3 == 0
                    let r1: CGFloat = major ? 318 : 334
                    let r2: CGFloat = major ? 384 : 368
                    Capsule()
                        .fill(Palette.cyan.opacity(major ? 0.95 : 0.45))
                        .frame(width: (major ? 18 : 12) * u, height: (r2 - r1 + (major ? 18 : 12)) * u)
                        .offset(y: -(r1 + r2) / 2 * u)
                        .rotationEffect(.degrees(Double(i) * 30))
                }
            }
            Circle()
                .stroke(Palette.cyan.opacity(bold ? 0.6 : 0.42), lineWidth: (bold ? 30 : 12) * u)
                .frame(width: ring * 2 * u, height: ring * 2 * u)
            Circle()
                .trim(from: 0, to: 0.25)
                .stroke(LinearGradient(colors: [Color(hex: 0xBFF8FF), Palette.cyan], startPoint: .topLeading, endPoint: .bottomTrailing),
                        style: StrokeStyle(lineWidth: (bold ? 64 : 44) * u, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .frame(width: ring * 2 * u, height: ring * 2 * u)
                .shadow(color: Palette.cyan.opacity(0.6), radius: 10 * u)
            Circle()
                .fill(RadialGradient(colors: [.white, Palette.ice, Palette.cyan], center: UnitPoint(x: 0.42, y: 0.38),
                                     startRadius: 0, endRadius: (bold ? 132 : 104) * 1.4 * u))
                .frame(width: (bold ? 132 : 104) * 2 * u, height: (bold ? 132 : 104) * 2 * u)
                .shadow(color: Palette.cyan.opacity(0.8), radius: 26 * u)
        }
        .frame(width: size, height: size)
        .accessibilityLabel("Sunday")
    }
}
