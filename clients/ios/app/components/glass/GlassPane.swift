import SwiftUI

extension View {
    /// A pane of glass behind this: a card by default, or a bubble with `Theme.bubbleRadius`.
    /// `interactive` makes it give under the finger.
    func glassPane(_ radius: CGFloat = Theme.cardRadius, interactive: Bool = false) -> some View {
        glassEffect(.regular.interactive(interactive), in: .rect(cornerRadius: radius, style: .continuous))
    }
}
