import SwiftUI

/// The app icon's sun over its horizon, in ReactorParts.js `mark`'s measures; only the sun is ever coloured.
/// The asset catalog's HorizonMark symbol is the same drawing, for a control or the inline widget.
struct HorizonMark: View {
    var size: CGFloat
    /// Nil takes the text's colour around it.
    var ink: Color?
    /// Nil is ink.
    var sun: Color? = Theme.sunday

    /// Each line's middle and half its width, as parts of half the size.
    private static let lines: [(y: CGFloat, half: CGFloat)] = [(0.2, 0.93), (0.55, 0.71), (0.9, 0.42)]

    var body: some View {
        let line = ink.map(AnyShapeStyle.init) ?? AnyShapeStyle(.foreground)
        let r = size / 2 * 0.95
        ZStack {
            HalfDisc()
                .fill(sun.map(AnyShapeStyle.init) ?? line)
                .frame(width: r * 1.86, height: r * 0.93)
                .offset(y: -r * 0.535)
            ForEach(Self.lines, id: \.y) { at in
                Capsule()
                    .fill(line)
                    .frame(width: r * 2 * at.half, height: r * 0.21)
                    .offset(y: r * at.y)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    /// The top half of a circle, flat side down.
    private struct HalfDisc: Shape {
        func path(in box: CGRect) -> Path {
            var path = Path()
            path.addArc(center: CGPoint(x: box.midX, y: box.maxY), radius: box.width / 2,
                        startAngle: .degrees(180), endAngle: .degrees(0), clockwise: false)
            path.closeSubpath()
            return path
        }
    }
}
