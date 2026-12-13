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

/// The ring at the size of a letter, beside a model's name and in the menu of chats.
struct ChatMark: View {
    let mood: ChatRing.Mood
    @Environment(\.accessibilityReduceMotion) private var still
    @ScaledMetric(relativeTo: .caption) private var size = 9.0

    var body: some View {
        Circle()
            .strokeBorder(mood == .resting ? Theme.quiet : mood.color, lineWidth: mood == .resting ? 1.5 : 2)
            .frame(width: size, height: size)
            .phaseAnimator(mood == .resting || still ? [1.0] : [1.0, 0.3]) { $0.opacity($1) } animation: { _ in .easeInOut(duration: 0.55) }
            .accessibilityElement()
            .accessibilityLabel("Sunday is writing")
            .accessibilityHidden(mood == .resting)
    }
}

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

extension View {
    /// A bar over a list: the list fades into the bar's color instead of showing through its words.
    func fading(_ color: Color, from edge: VerticalEdge) -> some View {
        background {
            VStack(spacing: 0) {
                if edge == .top { color }
                // As long on a bar of any height, so it never reaches the words of a tall one.
                LinearGradient(colors: [color, color.opacity(0)],
                               startPoint: edge == .top ? .top : .bottom, endPoint: edge == .top ? .bottom : .top)
                    .frame(height: 20)
                if edge == .bottom { color }
            }
            .padding(edge == .top ? .bottom : .top, -14)
            .ignoresSafeArea()
            .allowsHitTesting(false)
        }
    }
}

extension DictationContext {
    /// From the press that starts it to the last word it takes down.
    var isOn: Bool { phase == .opening || phase == .listening || phase == .closing }
}
