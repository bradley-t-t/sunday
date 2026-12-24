import SwiftUI

/// One line of a chat: the owner's in a soft bubble, Sunday's plain on the ground, under a word for
/// how it is going while it is being written.
struct ChatLineRow: View, Equatable {
    let line: ChatLine
    /// What Sunday is doing on this line; nil once it is over.
    let mood: ChatRing.Mood?
    /// The computer that writes it is still waking up.
    let isWaking: Bool
    /// Its files that can be shown here.
    let opens: [String]
    let onFile: (String) -> Void
    let onRetry: () -> Void

    @Environment(\.accessibilityReduceMotion) private var still

    static func == (a: ChatLineRow, b: ChatLineRow) -> Bool {
        a.line == b.line && a.mood == b.mood && a.isWaking == b.isWaking && a.opens == b.opens
    }

    var body: some View {
        switch line.who {
        case .you:
            Text(line.text)
                .font(.body)
                .lineSpacing(4)
                .textSelection(.enabled)
                .padding(.horizontal, 16)
                .padding(.vertical, 11)
                .background(Theme.well, in: .rect(cornerRadius: 20, style: .continuous))
                .frame(maxWidth: .infinity, alignment: .trailing)
                .padding(.leading, 56)
        case .sunday:
            VStack(alignment: .leading, spacing: 10) {
                if let mood { state(mood).transition(.opacity) }
                if !line.steps.isEmpty { ChatSteps(steps: line.steps, end: mood != nil ? .working : line.trouble != nil ? .failed : .finished).transition(Motion.rise(still)) }
                if !line.text.isEmpty { MarkdownText(text: line.text) }
                if !line.files.isEmpty { files.transition(Motion.rise(still)) }
                if let trouble = line.trouble { self.trouble(trouble).transition(Motion.rise(still)) }
            }
            .animation(Motion.spring(still), value: line.steps)
            .animation(Motion.spring(still), value: line.files)
            .animation(Motion.spring(still), value: line.trouble)
            .animation(Motion.spring(still), value: mood == nil)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .contain)
            .accessibilityLabel("Sunday")
        }
    }

    private func state(_ mood: ChatRing.Mood) -> some View {
        HStack(spacing: 7) {
            ChatMark(mood: mood)
            Text(isWaking ? ChatStatus.waking.words : mood == .thinking ? "Thinking" : "Writing")
                .foregroundStyle(mood.color)
                .contentTransition(.opacity)
        }
        .font(.caption.weight(.medium))
        .animation(Motion.spring(still), value: mood)
    }

    private var files: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { chips }
            VStack(alignment: .leading, spacing: 8) { chips }
        }
    }

    private var chips: some View {
        ForEach(line.files, id: \.self) { file in
            let isOpenable = opens.contains(file)
            Button { onFile(file) } label: {
                HStack(spacing: 8) {
                    Image(systemName: "doc").foregroundStyle(Theme.quiet)
                    Text((file as NSString).lastPathComponent).lineLimit(1).truncationMode(.middle)
                        .foregroundStyle(isOpenable && mood == nil ? Theme.accent : Theme.quiet)
                }
                .font(.footnote.weight(.medium))
                .padding(.horizontal, 12)
                .frame(minHeight: 44)
                .overlay { RoundedRectangle(cornerRadius: 10).strokeBorder(Theme.hairline) }
                .contentShape(.rect)
            }
            .buttonStyle(.chat)
            .disabled(!isOpenable || mood != nil)
            .accessibilityHint(isOpenable ? "" : "It is on another computer.")
        }
    }

    private func trouble(_ trouble: ChatLine.Trouble) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 9) {
                Circle().fill(Theme.trouble).frame(width: 7, height: 7).accessibilityHidden(true)
                Text(trouble.words).font(.body).lineSpacing(4)
            }
            Button(action: onRetry) {
                Text("Try Again").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.onAccent)
                    .padding(.horizontal, 16)
                    .frame(minHeight: 36)
                    .background(Theme.accent, in: .capsule)
                    .padding(.vertical, 4)
                    .contentShape(.rect)
            }
            .buttonStyle(.chat)
            .accessibilityHint("Puts the message back in the field.")
            .padding(.leading, 16)
        }
        .padding(.horizontal, 14)
        .padding(.top, 14)
        .padding(.bottom, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.trouble.opacity(0.08), in: .rect(cornerRadius: 14))
    }
}
