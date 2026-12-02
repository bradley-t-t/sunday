import SwiftUI

/// Whether something is up, without a color: a solid ink dot when it is, a hollow ring when it
/// isn't. The words beside it say the rest.
struct StatusDot: View {
    var up: Bool
    var size: CGFloat = 8

    var body: some View {
        Group {
            if up {
                Circle().fill(Theme.accent)
            } else {
                Circle().strokeBorder(Theme.accent, lineWidth: max(1.2, size * 0.18))
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
