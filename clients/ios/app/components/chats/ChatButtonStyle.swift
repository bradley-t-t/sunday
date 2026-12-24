import SwiftUI

/// A button that is only its label: it fades under a finger, and one that can't be pressed keeps its
/// color, which says so already.
struct ChatButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.45 : 1)
    }
}

extension ButtonStyle where Self == ChatButtonStyle {
    static var chat: ChatButtonStyle { ChatButtonStyle() }
}
