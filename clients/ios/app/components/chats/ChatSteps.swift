import SwiftUI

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
