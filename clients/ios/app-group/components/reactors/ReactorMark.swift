import SwiftUI

/// The Reactor at rest, in ReactorParts.js `mark`'s measures; only the core is ever coloured.
/// The asset catalog's ReactorMark symbol is the same drawing, for a control or the inline widget.
struct ReactorMark: View {
    var size: CGFloat
    /// Nil takes the text's colour around it.
    var ink: Color?
    var core: Color?

    private static let arc = 1.62

    var body: some View {
        let r = size / 2
        let line = ink.map(AnyShapeStyle.init) ?? AnyShapeStyle(.foreground)
        ZStack {
            Circle()
                .fill(core.map(AnyShapeStyle.init) ?? line)
                .frame(width: r * 0.54, height: r * 0.54)
            Circle()
                .stroke(line.opacity(0.75), lineWidth: r * 0.09)
                .frame(width: r * 1.06, height: r * 1.06)
            ForEach(0..<3, id: \.self) { k in
                Circle()
                    .trim(from: 0, to: Self.arc / (2 * .pi))
                    .stroke(line, style: StrokeStyle(lineWidth: r * 0.17, lineCap: .butt))
                    .frame(width: r * 1.6, height: r * 1.6)
                    .rotationEffect(.radians(-.pi / 2 - Self.arc / 2 + Double(k) * 2 * .pi / 3))
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
