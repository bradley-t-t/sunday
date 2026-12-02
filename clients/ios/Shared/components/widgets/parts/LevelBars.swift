import SwiftUI

/// Four level bars, for the mic or the voice.
struct LevelBars: View {
    var level: Double
    var color: Color = Theme.accent
    var height: CGFloat = 16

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
        let v = floor + (1 - floor) * min(1, max(0, level)) * Self.shape[i]
        return height * v
    }
}
