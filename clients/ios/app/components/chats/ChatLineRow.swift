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

/// How the last of a reply's steps stands; those before it are finished.
enum ChatStepEnd {
    case working, finished, failed

    var color: Color {
        switch self {
        case .working: return Theme.sunday
        case .finished: return Theme.finished
        case .failed: return Theme.trouble
        }
    }

    var symbol: String {
        switch self {
        case .working: return "circle.fill"
        case .finished: return "checkmark"
        case .failed: return "exclamationmark"
        }
    }
}

/// The steps a reply took, folded into one row that opens. While it is being written the row says
/// the step it is on.
struct ChatSteps: View {
    let steps: [String]
    let end: ChatStepEnd
    @State private var isOpen = false
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button { withAnimation(Motion.spring(still)) { isOpen.toggle() } } label: {
                HStack(spacing: 8) {
                    Image(systemName: end.symbol).foregroundStyle(end.color).fontWeight(.bold)
                        .imageScale(.small)
                        .contentTransition(Motion.symbol(still))
                    Text(end == .working ? steps.last ?? "" : count)
                        .lineLimit(1).truncationMode(.middle)
                        .contentTransition(.opacity)
                    Image(systemName: "chevron.right").imageScale(.small).fontWeight(.semibold)
                        .rotationEffect(.degrees(isOpen ? 90 : 0))
                }
                .font(.footnote.weight(.medium))
                .foregroundStyle(Theme.quiet)
                .padding(.horizontal, 12)
                .frame(minHeight: 34)
                .background(Theme.panel, in: .rect(cornerRadius: 10))
                .overlay { RoundedRectangle(cornerRadius: 10).strokeBorder(Theme.hairline) }
                .padding(.vertical, 5)
                .contentShape(.rect)
            }
            .buttonStyle(.chat)
            .accessibilityLabel(end == .failed ? "\(count), Failed" : count)
            .accessibilityValue(isOpen ? "Open" : "Closed")
            if isOpen { ChatStepList(steps: steps, end: end).padding(.top, 8).padding(.leading, 4).transition(Motion.rise(still)) }
        }
    }

    private var count: String { steps.count == 1 ? "1 Step" : "\(steps.count) Steps" }
}

/// Steps in order, strung on one line.
struct ChatStepList: View {
    let steps: [String]
    let end: ChatStepEnd

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(steps.enumerated()), id: \.offset) { at, step in
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Circle().fill((at == steps.count - 1 ? end : .finished).color)
                        .frame(width: 6, height: 6).offset(y: -2)
                    Text(step).lineLimit(2).truncationMode(.middle).foregroundStyle(Theme.quiet)
                }
                .padding(.bottom, at == steps.count - 1 ? 0 : 10)
                .background(alignment: .topLeading) {
                    if at < steps.count - 1 {
                        Rectangle().fill(Theme.hairline).frame(width: 1).padding(.top, 15).offset(x: 2.5)
                    }
                }
            }
        }
        .font(.footnote)
        .accessibilityElement(children: .combine)
    }
}
