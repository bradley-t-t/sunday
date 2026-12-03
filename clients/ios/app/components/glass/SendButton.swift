import SwiftUI

/// The send button at the end of a message field: an arrow in an ink disc.
struct SendButton: View {
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: "arrow.up.circle.fill")
                .font(.system(size: 30))
                .symbolRenderingMode(.palette)
                .foregroundStyle(Theme.onAccent, Theme.accent)
        }
        .buttonStyle(.plain)
        .padding(.bottom, 7)
        .accessibilityLabel("Send")
    }
}
