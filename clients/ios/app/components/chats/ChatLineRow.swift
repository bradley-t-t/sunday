import SwiftUI

/// One line of a chat: the owner's in a bubble, Sunday's as plain text under the steps it took.
struct ChatLineRow: View {
    let line: ChatLine
    let isWriting: Bool

    var body: some View {
        switch line.who {
        case .you:
            Text(line.text)
                .textSelection(.enabled)
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
                .background(Theme.well, in: .rect(cornerRadius: 20))
                .frame(maxWidth: .infinity, alignment: .trailing)
                .padding(.leading, 48)
        case .sunday:
            VStack(alignment: .leading, spacing: 10) {
                if !line.steps.isEmpty { ChatSteps(steps: line.steps) }
                if !line.text.isEmpty { MarkdownText(text: line.text) }
                if isWriting { PulseDot() }
                if let trouble = line.trouble { Text(trouble.words).foregroundStyle(Theme.trouble) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

struct ChatSteps: View {
    let steps: [String]

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(steps.enumerated()), id: \.offset) { _, step in
                HStack(spacing: 8) {
                    Circle().fill(Theme.sunday).frame(width: 5, height: 5)
                    Text(step).lineLimit(1).truncationMode(.middle)
                }
            }
        }
        .font(.subheadline)
        .foregroundStyle(.secondary)
    }
}

/// Sunday is writing.
private struct PulseDot: View {
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var dim = false

    var body: some View {
        Circle()
            .fill(Theme.sunday)
            .frame(width: 10, height: 10)
            .opacity(dim ? 0.25 : 1)
            .animation(still ? nil : .easeInOut(duration: 0.5).repeatForever(), value: dim)
            .onAppear { dim = !still }
            .accessibilityLabel("Sunday is writing")
    }
}
