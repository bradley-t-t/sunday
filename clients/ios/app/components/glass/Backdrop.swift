import SwiftUI

/// Behind every screen: a soft white-to-gray wash in light, black-to-gray in dark, with gentle
/// pools of light and shade so the glass over it has something to bend. Pure grays, no hue.
struct Backdrop: View {
    @Environment(\.colorScheme) private var scheme

    private static let points: [SIMD2<Float>] = [
        [0, 0], [0.5, 0], [1, 0],
        [0, 0.45], [0.6, 0.5], [1, 0.4],
        [0, 1], [0.45, 1], [1, 1],
    ]

    private static let light: [UInt32] = [
        0xFFFFFF, 0xF2F2F2, 0xDEDEDE,
        0xEDEDED, 0xFAFAFA, 0xE4E4E4,
        0xD6D6D6, 0xEAEAEA, 0xF5F5F5,
    ]

    private static let dark: [UInt32] = [
        0x2B2B2B, 0x131313, 0x000000,
        0x0E0E0E, 0x1F1F1F, 0x070707,
        0x000000, 0x111111, 0x262626,
    ]

    var body: some View {
        MeshGradient(width: 3, height: 3, points: Self.points,
                     colors: (scheme == .dark ? Self.dark : Self.light).map { Color(hex: $0) })
            .ignoresSafeArea()
            .accessibilityHidden(true)
    }
}
