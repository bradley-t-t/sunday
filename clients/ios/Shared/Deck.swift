import SwiftUI

// The deck's parts (popup/deck.css), shared by the app and its widgets.

/// The field the deck is drawn on: deep navy, lit from behind the reactor.
struct DeckField: View {
    /// Where the light sits, as a fraction of the space.
    var center = UnitPoint(x: 0.5, y: 0.36)
    var body: some View {
        ZStack {
            Palette.field
            EllipticalGradient(stops: [.init(color: Color(hex: 0x051F33, opacity: 0.5), location: 0),
                                       .init(color: Color(hex: 0x051F33, opacity: 0), location: 1)],
                               center: UnitPoint(x: 0.5, y: 1), startRadiusFraction: 0, endRadiusFraction: 0.5)
                .scaleEffect(x: 1.1, y: 0.45, anchor: .bottom)
            GeometryReader { g in
                EllipticalGradient(stops: [.init(color: Color(hex: 0x0F5275, opacity: 0.42), location: 0),
                                           .init(color: Color(hex: 0x062234, opacity: 0.18), location: 0.6),
                                           .init(color: Color(hex: 0x062234, opacity: 0), location: 1)],
                                   center: .center, startRadiusFraction: 0, endRadiusFraction: 0.5)
                    .frame(width: g.size.width * 1.24, height: g.size.height * 0.6)
                    .position(x: g.size.width * center.x, y: g.size.height * center.y)
            }
        }
        .ignoresSafeArea()
    }
}

/// The corner brackets, with a rule of ticks off the top left and bottom right.
struct DeckCorners: View {
    var opacity = 0.6
    var length: CGFloat = 30
    var ticks = true

    var body: some View {
        Canvas { ctx, size in
            let w = size.width, h = size.height, L = length
            var p = Path()
            p.move(to: CGPoint(x: 0, y: L)); p.addLine(to: .zero); p.addLine(to: CGPoint(x: L, y: 0))
            p.move(to: CGPoint(x: w - L, y: 0)); p.addLine(to: CGPoint(x: w, y: 0)); p.addLine(to: CGPoint(x: w, y: L))
            p.move(to: CGPoint(x: 0, y: h - L)); p.addLine(to: CGPoint(x: 0, y: h)); p.addLine(to: CGPoint(x: L, y: h))
            p.move(to: CGPoint(x: w - L, y: h)); p.addLine(to: CGPoint(x: w, y: h)); p.addLine(to: CGPoint(x: w, y: h - L))
            ctx.stroke(p, with: .color(Palette.cyan.opacity(opacity)), lineWidth: 1.5)
            guard ticks else { return }
            var t = Path()
            for i in stride(from: 0, through: 64, by: 8) {
                let tall: CGFloat = i % 32 == 0 ? 8 : 4
                t.move(to: CGPoint(x: 56 + CGFloat(i), y: 0)); t.addLine(to: CGPoint(x: 56 + CGFloat(i), y: tall))
                t.move(to: CGPoint(x: w - 56 - CGFloat(i), y: h)); t.addLine(to: CGPoint(x: w - 56 - CGFloat(i), y: h - tall))
            }
            ctx.stroke(t, with: .color(Palette.cyan.opacity(opacity * 0.8)), lineWidth: 1)
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// The orbit round the lens (deck.js drawOrbit): the range ring, the guides out to the sides,
/// the dotted ring and its ticks, turning once every 160 seconds.
struct DeckOrbit: View {
    /// The lens's diameter; the orbit and range rings are sized from it as on the deck.
    var lens: CGFloat
    var animated = true

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 15, paused: !animated)) { tl in
            let turn = animated ? tl.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 160) / 160 * 360 : 3
            Canvas { ctx, size in
                let c = CGPoint(x: size.width / 2, y: size.height / 2)
                let orbit = lens * 0.714, range = lens * 0.976
                let cyan = Palette.cyan
                ctx.stroke(Path(ellipseIn: CGRect(x: c.x - range, y: c.y - range, width: range * 2, height: range * 2)), with: .color(cyan.opacity(0.1)), lineWidth: 1)
                var guides = Path()
                guides.move(to: CGPoint(x: c.x - orbit - 18, y: c.y)); guides.addLine(to: CGPoint(x: 0, y: c.y))
                guides.move(to: CGPoint(x: c.x + orbit + 18, y: c.y)); guides.addLine(to: CGPoint(x: size.width, y: c.y))
                ctx.stroke(guides, with: .color(cyan.opacity(0.2)), style: StrokeStyle(lineWidth: 1, dash: [2, 6]))
                ctx.stroke(Path(ellipseIn: CGRect(x: c.x - orbit, y: c.y - orbit, width: orbit * 2, height: orbit * 2)),
                           with: .color(cyan.opacity(0.3)), style: StrokeStyle(lineWidth: 1, dash: [1, 5]))
                var minor = Path(), major = Path()
                for a in stride(from: 0.0, to: 360, by: 5) {
                    let r = (a + turn) * .pi / 180
                    let len: CGFloat = a.truncatingRemainder(dividingBy: 30) == 0 ? 12 : 6
                    let p0 = CGPoint(x: c.x + orbit * cos(r), y: c.y + orbit * sin(r))
                    let p1 = CGPoint(x: c.x + (orbit + len) * cos(r), y: c.y + (orbit + len) * sin(r))
                    if a.truncatingRemainder(dividingBy: 30) == 0 { major.move(to: p0); major.addLine(to: p1) } else { minor.move(to: p0); minor.addLine(to: p1) }
                }
                ctx.stroke(minor, with: .color(cyan.opacity(0.22)), lineWidth: 1)
                ctx.stroke(major, with: .color(cyan.opacity(0.55)), lineWidth: 1)
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// The glass lens the reactor sits in, with its dashed ring and the glow that breathes behind it.
struct DeckLens: View {
    var mood: Mood
    var size: CGFloat
    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 20)) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            let breath = 0.5 - 0.5 * cos(t / 3.6 * 2 * .pi)
            ZStack {
                Circle()
                    .fill(RadialGradient(colors: [mood.reactor.opacity(0.16), mood.reactor.opacity(0)], center: .center, startRadius: 0, endRadius: size * 0.56))
                    .frame(width: size * 1.12, height: size * 1.12)
                    .scaleEffect(1 - 0.04 * breath)
                    .opacity(1 - 0.65 * breath)
                Circle()
                    .stroke(Palette.cyan.opacity(0.28), style: StrokeStyle(lineWidth: 1, dash: [3, 4]))
                    .frame(width: size * 1.32, height: size * 1.32)
                    .rotationEffect(.degrees(t.truncatingRemainder(dividingBy: 90) / 90 * 360))
                Circle()
                    .fill(RadialGradient(stops: [.init(color: .white.opacity(0.06), location: 0),
                                                 .init(color: Color(hex: 0x030E18, opacity: 0.22), location: 0.6),
                                                 .init(color: Color(hex: 0x030E18, opacity: 0.3), location: 1)],
                                         center: UnitPoint(x: 0.35, y: 0.25), startRadius: 0, endRadius: size * 0.75))
                    .overlay(Circle().strokeBorder(.white.opacity(0.16), lineWidth: 1.5))
                    .overlay(Circle().inset(by: 1).trim(from: 0.6, to: 0.9).stroke(.white.opacity(0.22), lineWidth: 1).blur(radius: 0.5))
                    .shadow(color: Color(hex: 0x00040A, opacity: 0.35), radius: 30, y: 20)
                    .frame(width: size, height: size)
            }
        }
        .allowsHitTesting(false)
    }
}

/// The deck's glass: a dark tint over the blur, a light wash along the top and the specular rim,
/// bright at the top left and fading round the edge.
struct DeckGlass: ViewModifier {
    var radius: CGFloat = 16
    var tint: Double = 0.55
    var blur = true

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .background {
                ZStack {
                    if blur { Rectangle().fill(.ultraThinMaterial).environment(\.colorScheme, .dark) }
                    Palette.glass.opacity(blur ? tint : min(1, tint + 0.3))
                    EllipticalGradient(colors: [.white.opacity(0.08), .white.opacity(0)], center: UnitPoint(x: 0.15, y: 0),
                                       startRadiusFraction: 0, endRadiusFraction: 0.7)
                }
                .clipShape(shape)
            }
            .overlay(shape.strokeBorder(DeckGlass.rim, lineWidth: 1))
            .shadow(color: Color(hex: 0x00040A, opacity: 0.35), radius: 24, y: 14)
    }

    static let rim = LinearGradient(stops: [.init(color: .white.opacity(0.6), location: 0), .init(color: .white.opacity(0.08), location: 0.28),
                                            .init(color: .white.opacity(0.04), location: 0.6), .init(color: .white.opacity(0.26), location: 1)],
                                    startPoint: .topLeading, endPoint: .bottomTrailing)
}

extension View {
    func deckGlass(_ radius: CGFloat = 16, tint: Double = 0.55, blur: Bool = true) -> some View {
        modifier(DeckGlass(radius: radius, tint: tint, blur: blur))
    }
}

/// A status dot, lit in its tone.
struct DeckDot: View {
    var color: Color
    var size: CGFloat = 7
    var glow = true
    var body: some View {
        Circle().fill(color).frame(width: size, height: size)
            .shadow(color: glow ? color.opacity(0.9) : .clear, radius: 5)
    }
}

/// An Orbitron label, spaced out and in capitals.
struct DeckLabel: View {
    var text: String
    var color: Color = Palette.faint
    var size: CGFloat = 9.5
    var spacing: CGFloat = 0.22
    var glow = false
    init(_ text: String, color: Color = Palette.faint, size: CGFloat = 9.5, spacing: CGFloat = 0.22, glow: Bool = false) {
        self.text = text; self.color = color; self.size = size; self.spacing = spacing; self.glow = glow
    }
    var body: some View {
        Text(text.uppercased())
            .font(DeckFont.display(size))
            .tracking(size * spacing)
            .foregroundStyle(color)
            .shadow(color: glow ? color.opacity(0.7) : .clear, radius: 6)
            .lineLimit(1)
    }
}

/// The deck's round glass button; `on` lights it in its tone.
struct DeckRound: View {
    var symbol: String
    var size: CGFloat = 46
    var on = false
    var tone: Color = Palette.cyan
    var iconColor: Color? = nil
    var label: String
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: size * 0.38, weight: .light))
                .foregroundStyle(iconColor ?? tone)
                .frame(width: size, height: size)
                .background(Circle().fill(on ? tone.opacity(0.16) : .white.opacity(0.06)))
                .overlay(Circle().strokeBorder(on ? tone.opacity(0.6) : .white.opacity(0.18), lineWidth: 1))
                .overlay(Circle().inset(by: 1).trim(from: 0.55, to: 0.95).stroke(.white.opacity(on ? 0 : 0.2), lineWidth: 1))
                .shadow(color: on ? tone.opacity(0.45) : .clear, radius: 8)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// The caption's level bars (deck.js waveBars): neighbours rise and fall together.
struct DeckWave: View {
    var tone: Color
    var on: Bool
    var level: () -> Double = { 0.5 }
    var count = 48
    var height: CGFloat = 30
    var barWidth: CGFloat = 2.4
    var animated = true

    var body: some View {
        Group {
            if animated && on {
                TimelineView(.animation(minimumInterval: 1 / 30)) { tl in bars(ms: tl.date.timeIntervalSinceReferenceDate * 1000) }
            } else {
                bars(ms: 5200)
            }
        }
        .frame(height: height)
        .accessibilityHidden(true)
    }

    private func bars(ms: Double) -> some View {
        let gain = animated ? 0.6 + 0.8 * min(max(level(), 0), 1) : 1
        return Canvas { ctx, size in
            let n = count
            let gap = (size.width - CGFloat(n) * barWidth) / CGFloat(max(n - 1, 1))
            for i in 0..<n {
                let env = 0.3 + 0.7 * sin(Double.pi * Double(i) / Double(n - 1))
                let s = on ? min(1, 0.08 + 0.92 * ReactorDrawing.wave(Double(i) * 1.7, ms) * env * gain) : 0.06
                let h = max(2, size.height * s)
                let r = CGRect(x: CGFloat(i) * (barWidth + gap), y: (size.height - h) / 2, width: barWidth, height: h)
                ctx.fill(Path(roundedRect: r, cornerRadius: barWidth / 2), with: .color(tone))
            }
        }
        .shadow(color: tone.opacity(0.8), radius: 4)
    }
}

/// The work-in-progress track (deck.css .track): a lit bar sweeping across while Sunday works.
struct DeckTrack: View {
    var tone: Color
    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30)) { tl in
            let f = tl.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1.8) / 1.8
            let eased = 1 - pow(1 - f, 2.2)
            GeometryReader { g in
                let w = g.size.width * 0.38
                ZStack(alignment: .leading) {
                    Capsule().fill(.white.opacity(0.12))
                    Capsule().fill(tone).frame(width: w).shadow(color: tone, radius: 5)
                        .offset(x: -w + (g.size.width + w) * eased)
                }
                .clipShape(Capsule())
            }
        }
        .frame(height: 3)
        .accessibilityHidden(true)
    }
}

/// A chip: a dot and a label in a glass pill tinted with its tone.
struct DeckChip: View {
    var text: String
    var tone: Color
    var body: some View {
        HStack(spacing: 8) {
            DeckDot(color: tone, size: 6)
            DeckLabel(text, color: Palette.text, size: 8)
        }
        .padding(.leading, 11).padding(.trailing, 13).frame(height: 24)
        .background(Capsule().fill(tone.opacity(0.12)).background(Capsule().fill(Color(hex: 0x030E18, opacity: 0.4))))
        .overlay(Capsule().strokeBorder(.white.opacity(0.22), lineWidth: 1))
    }
}

/// The canvas's chip button: a label in a pill outlined in its tone.
struct DeckChipButton: View {
    var text: String
    var tone: Color = Palette.cyan
    var action: () -> Void
    var body: some View {
        Button(action: action) {
            DeckLabel(text, color: Palette.text, size: 8.5, spacing: 0.18)
                .padding(.horizontal, 14).frame(height: 30)
                .background(Capsule().fill(tone.opacity(0.1)))
                .overlay(Capsule().strokeBorder(tone.opacity(0.4), lineWidth: 1))
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
    }
}

/// An on/off switch in the deck's way: mint and lit when on.
struct DeckToggleStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        Button { configuration.isOn.toggle() } label: {
            HStack {
                configuration.label
                Spacer(minLength: 12)
                let on = configuration.isOn
                ZStack(alignment: on ? .trailing : .leading) {
                    Capsule().fill(on ? Palette.mint.opacity(0.16) : .white.opacity(0.06))
                        .overlay(Capsule().strokeBorder(on ? Palette.mint.opacity(0.6) : .white.opacity(0.18), lineWidth: 1))
                    Circle().fill(on ? Palette.mint : Palette.faint).frame(width: 20, height: 20).padding(4)
                        .shadow(color: on ? Palette.mint.opacity(0.8) : .clear, radius: 5)
                }
                .frame(width: 48, height: 28)
                .shadow(color: on ? Palette.mint.opacity(0.35) : .clear, radius: 8)
                .animation(.spring(duration: 0.3), value: on)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

/// The deck's brand mark: the ring, its quarter arc and the core.
struct DeckBrandMark: View {
    var size: CGFloat = 26
    var color: Color = Palette.cyan
    var body: some View {
        Canvas { ctx, sz in
            let s = sz.width / 30
            ctx.scaleBy(x: s, y: s)
            ctx.stroke(Path(ellipseIn: CGRect(x: 2, y: 2, width: 26, height: 26)), with: .color(color), lineWidth: 1.6)
            var a = Path(); a.addArc(center: CGPoint(x: 15, y: 15), radius: 13, startAngle: .degrees(-90), endAngle: .degrees(0), clockwise: false)
            ctx.stroke(a, with: .color(color), lineWidth: 3)
            ctx.fill(Path(ellipseIn: CGRect(x: 10.5, y: 10.5, width: 9, height: 9)), with: .color(color))
        }
        .frame(width: size, height: size)
        .shadow(color: color.opacity(0.6), radius: 5)
        .accessibilityHidden(true)
    }
}
