import SwiftUI

/// The voice state's mark as a widget or Live Activity draws it, standing still: a gray dot when
/// ready or off, bars while listening or speaking, an ellipsis while thinking.
struct VoiceMark: View {
    var mood: Mood
    var size: CGFloat = 16

    var body: some View {
        Group {
            switch mood {
            case .off, .idle:
                Circle().frame(width: size * 0.5, height: size * 0.5)
            case .listening, .speaking:
                LevelBars(level: 0.7, color: mood.color, height: size)
            case .thinking:
                Image(systemName: "ellipsis").font(.system(size: size * 0.85, weight: .bold))
            }
        }
        .foregroundStyle(mood.color)
        .frame(minWidth: size, minHeight: size)
        .accessibilityHidden(true)
    }
}
