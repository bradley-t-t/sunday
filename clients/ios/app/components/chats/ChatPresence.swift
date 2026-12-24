import SwiftUI

/// The ring, showing what is going on in the open chat.
struct ChatPresence: View {
    let chat: ChatContext
    let dictation: DictationContext
    let side: CGFloat
    var isShown = true

    var body: some View {
        ChatRing(mood: mood, side: side, isShown: isShown, level: { dictation.level })
    }

    private var mood: ChatRing.Mood {
        if dictation.isOn { return .dictating }
        switch chat.activity {
        case .resting: return .resting
        case .thinking: return .thinking
        case .writing: return .writing
        }
    }
}

/// The ring at the size of a letter, beside what Sunday is doing and in the menu of chats.
struct ChatMark: View {
    let mood: ChatRing.Mood
    @Environment(\.accessibilityReduceMotion) private var still
    @ScaledMetric(relativeTo: .caption) private var size = 9.0

    var body: some View {
        Circle()
            .strokeBorder(mood.color, lineWidth: 2)
            .frame(width: size, height: size)
            .phaseAnimator(still ? [1.0] : [1.0, 0.3]) { $0.opacity($1) } animation: { _ in .easeInOut(duration: 0.55) }
            .accessibilityElement()
            .accessibilityLabel("Sunday is writing")
    }
}
