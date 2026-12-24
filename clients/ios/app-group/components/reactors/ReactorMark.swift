import SwiftUI

/// The app icon's three arcs and core, in ReactorParts.js `mark`'s measures; only the core is ever coloured.
/// The asset catalog's ReactorMark symbol is the same drawing, for a control or the inline widget.
struct ReactorMark: View {
    var size: CGFloat
    /// Nil takes the text's colour around it.
    var ink: Color?
    /// Nil is ink.
    var core: Color? = Theme.sunday

    private static let arc = 1.48

    var body: some View {
        let r = size / 2
        let line = ink.map(AnyShapeStyle.init) ?? AnyShapeStyle(.foreground)
        ZStack {
            Circle()
                .fill(core.map(AnyShapeStyle.init) ?? line)
                .frame(width: r * 0.72, height: r * 0.72)
            ForEach(0..<3, id: \.self) { k in
                Circle()
                    .trim(from: 0, to: Self.arc / (2 * .pi))
                    .stroke(line, style: StrokeStyle(lineWidth: r * 0.28, lineCap: .round))
                    .frame(width: r * 1.6, height: r * 1.6)
                    .rotationEffect(.radians(-.pi / 2 - Self.arc / 2 + Double(k) * 2 * .pi / 3))
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
