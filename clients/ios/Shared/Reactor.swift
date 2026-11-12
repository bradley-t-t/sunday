import SwiftUI

/// The deck's reactor (popup/deck.js reactorSVG), drawn the same way on a 360 grid: a ring of
/// ticks, four heavy segments with their three markers, the inner ring of dashes turning the
/// other way, the amber accent arc, a mark circling, 72 spokes that move with the voice, and the
/// breathing core. It is always turning: slowly at rest, faster while listening or answering,
/// fastest while thinking. `mini` is the small one from the deck's head bar.
struct Reactor: View {
    var mood: Mood
    var mini = false
    /// The live level, 0...1, of his voice or Sunday's.
    var level: Double = 0
    /// Widgets and Live Activities can't animate; they get one still moment.
    var animated = true
    /// Lock Screen accessories draw in one color.
    var tint: Color? = nil

    @State private var spin = Spin()

    var body: some View {
        if animated {
            TimelineView(.animation(minimumInterval: 1 / 30)) { tl in
                face(spin.advance(to: tl.date.timeIntervalSinceReferenceDate, mood: mood), t: tl.date.timeIntervalSinceReferenceDate)
            }
        } else {
            face(Spin.Phases.still, t: 41)
        }
    }

    private var color: Color { tint ?? mood.reactor }
    private var quiet: Bool { mood == .idle || mood == .off }

    private func face(_ p: Spin.Phases, t: Double) -> some View {
        GeometryReader { g in
            let side = min(g.size.width, g.size.height)
            Canvas { ctx, size in
                ReactorDrawing.draw(in: &ctx, size: size, mood: mood, mini: mini, phases: p, t: t,
                                    level: level, color: color, core: tint ?? (quiet ? color : .white),
                                    accent: tint ?? (mood == .thinking ? Palette.cyan : Palette.amber),
                                    slash: tint ?? Palette.red)
            }
            .opacity(quiet ? 0.82 : 1)
            .shadow(color: color.opacity(tint == nil ? 0.9 : 0), radius: side * (mini ? 0.05 : (quiet ? 0.012 : 0.02)))
        }
        .aspectRatio(1, contentMode: .fit)
        .accessibilityHidden(true)
    }
}

/// The reactor's turning parts keep their angle when the speed changes, so a new state speeds
/// them up instead of making them jump.
final class Spin {
    struct Phases {
        var ticks = 0.0, segs = 0.0, inner = 0.0, acc = 0.0, orbit = 0.0, core = 0.0
        static let still = Phases(ticks: 4, segs: 14, inner: -9, acc: 0, orbit: 52, core: 0.25)
    }
    private var last: Double?
    private var p = Phases.still

    func advance(to t: Double, mood: Mood) -> Phases {
        let dt = last.map { min(max(t - $0, 0), 0.25) } ?? 0
        last = t
        let busy = mood == .listening || mood == .speaking
        // deck.css: seconds per turn for each ring, by state.
        let seg = mood == .thinking ? 6.0 : busy ? 12 : 26
        let inner = busy ? 9.0 : 19
        let orbit = mood == .thinking ? 2.4 : busy ? 4 : 9
        let core = mood == .thinking ? 1.2 : 3.6
        p.ticks += dt * 360 / 70
        p.segs += dt * 360 / seg
        p.inner -= dt * 360 / inner
        p.acc += dt * 360 / 11
        p.orbit += dt * 360 / orbit
        p.core += dt / core
        return p
    }
}

enum ReactorDrawing {
    static let spokes = 72

    /// A level that moves like speech (deck.js level): two slow waves against each other.
    static func wave(_ phase: Double, _ ms: Double) -> Double {
        0.5 + 0.5 * sin(ms * 0.0061 + phase) * cos(ms * 0.0023 + phase * 0.6)
    }

    private static func pt(_ r: Double, _ deg: Double) -> CGPoint {
        let a = deg * .pi / 180
        return CGPoint(x: 180 + r * sin(a), y: 180 - r * cos(a))
    }
    private static func arc(_ path: inout Path, _ r: Double, _ a0: Double, _ a1: Double) {
        path.move(to: pt(r, a0))
        path.addArc(center: CGPoint(x: 180, y: 180), radius: r, startAngle: .degrees(a0 - 90), endAngle: .degrees(a1 - 90), clockwise: false)
    }
    private static func spoke(_ path: inout Path, _ r0: Double, _ r1: Double, _ a: Double) {
        path.move(to: pt(r0, a)); path.addLine(to: pt(r1, a))
    }

    static func draw(in ctx: inout GraphicsContext, size: CGSize, mood: Mood, mini: Bool, phases p: Spin.Phases,
                     t: Double, level: Double, color: Color, core: Color, accent: Color, slash: Color) {
        let s = min(size.width, size.height) / 360
        ctx.translateBy(x: (size.width - 360 * s) / 2, y: (size.height - 360 * s) / 2)
        ctx.scaleBy(x: s, y: s)
        let shade = GraphicsContext.Shading.color(color)
        func stroke(_ path: Path, _ w: Double, _ o: Double = 1, cap: CGLineCap = .round) {
            ctx.stroke(path, with: .color(color.opacity(o)), style: StrokeStyle(lineWidth: w, lineCap: cap))
        }
        let breathe = 0.5 - 0.5 * cos(p.core * 2 * .pi)
        let k = mini ? 2.4 : 1.0

        if !mini {
            stroke(Path(ellipseIn: CGRect(x: 6, y: 6, width: 348, height: 348)), 1, 0.24)
            var ticks = Path()
            for a in stride(from: 0.0, to: 360, by: 6) { spoke(&ticks, a.truncatingRemainder(dividingBy: 30) == 0 ? 155 : 162, 168, a + p.ticks) }
            stroke(ticks, 1.2, 0.55)
        } else {
            stroke(Path(ellipseIn: CGRect(x: 8, y: 8, width: 344, height: 344)), k * 1.2, 0.35)
        }
        // The four heavy segments and, on the big one, their markers.
        var segs = Path()
        for (a0, a1) in [(10.0, 80.0), (100, 170), (190, 260), (280, 350)] { arc(&segs, 144, a0 + p.segs, a1 + p.segs) }
        stroke(segs, k * 5, 1, cap: .butt)
        if !mini {
            var tri = Path()
            for base in [0.0, 120, 240] {
                let a = base + p.segs
                tri.move(to: pt(158, a - 3.2)); tri.addLine(to: pt(158, a + 3.2)); tri.addLine(to: pt(147, a)); tri.closeSubpath()
            }
            ctx.fill(tri, with: shade)
            stroke(Path(ellipseIn: CGRect(x: 47, y: 47, width: 266, height: 266)), 1, 0.3)
            var inner = Path()
            for a in stride(from: 0.0, to: 360, by: 15) { spoke(&inner, 120, a.truncatingRemainder(dividingBy: 45) == 0 ? 129 : 124, a + p.inner) }
            stroke(inner, 1.2, 0.6)
        }
        var dashes = Path()
        for a in stride(from: 0.0, to: 360, by: 30) { arc(&dashes, 102, a + 4 + p.inner, a + 22 + p.inner) }
        stroke(dashes, k * 2.4, 0.85)
        if !mini {
            var acc = Path(); arc(&acc, 124, 228 + p.acc, 262 + p.acc)
            ctx.stroke(acc, with: .color(accent), style: StrokeStyle(lineWidth: 2.4, lineCap: .round))
        }
        if mood != .off {
            let o = pt(mini ? 138 : 136, p.orbit)
            let r = mini ? 12.0 : 4
            ctx.fill(Path(ellipseIn: CGRect(x: o.x - r, y: o.y - r, width: r * 2, height: r * 2)), with: shade)
        }
        if !mini {
            // The spokes: low and slow at rest, with his voice or Sunday's when there is one.
            let amp: Double = mood == .speaking ? 30 : mood == .listening ? 20 : mood == .thinking ? 9 : 6
            let live = mood == .speaking || mood == .listening
            let pace = live ? 1.0 : 0.35
            let gain = live ? 0.55 + 0.9 * min(max(level, 0), 1) : 1
            var bars = Path()
            for i in 0..<spokes {
                let phase = (Double(i) * 2.399).truncatingRemainder(dividingBy: .pi * 2)
                let r = 46 + amp * gain * wave(phase, t * 1000 * pace)
                spoke(&bars, 36, r, Double(i) * 360 / Double(spokes))
            }
            stroke(bars, 2, 0.9)
            stroke(Path(ellipseIn: CGRect(x: 153, y: 153, width: 54, height: 54)), 2)
        } else {
            stroke(Path(ellipseIn: CGRect(x: 146, y: 146, width: 68, height: 68)), k * 2.4)
        }
        // The core breathes: larger and paler, then back.
        let cr = (mini ? 16.0 : 11) * (1 + 0.32 * breathe)
        ctx.fill(Path(ellipseIn: CGRect(x: 180 - cr, y: 180 - cr, width: cr * 2, height: cr * 2)), with: .color(core.opacity(1 - 0.3 * breathe)))
        if mood == .off {
            var sl = Path()
            if mini { sl.move(to: CGPoint(x: 110, y: 250)); sl.addLine(to: CGPoint(x: 250, y: 110)) }
            else { sl.move(to: CGPoint(x: 118, y: 242)); sl.addLine(to: CGPoint(x: 242, y: 118)) }
            ctx.stroke(sl, with: .color(slash), style: StrokeStyle(lineWidth: mini ? 12 : 5, lineCap: .round))
        }
    }
}
