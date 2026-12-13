import SwiftUI

/// The open chat's name over the model that answers next, which opens the list of models.
struct ChatModelMenu: View {
    let chat: ChatContext
    let inChat: Bool
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        if let model = chat.model, !chat.models.isEmpty {
            Menu {
                if chat.isPrivate {
                    Section("Private chats stay on Sunday's own model.") { choice(model) }
                } else {
                    ForEach(chat.models) { choice($0) }
                }
            } label: {
                label(model.name)
            }
            .menuOrder(.fixed)
            .accessibilityLabel(inChat ? "\(chat.title), Model" : "Model")
            .accessibilityValue(model.name)
            .accessibilityAddTraits(.isHeader)
        } else {
            Text(chat.title).font(.headline).lineLimit(1).accessibilityAddTraits(.isHeader)
        }
    }

    private func choice(_ model: ChatModel) -> some View {
        Toggle(isOn: Binding { model.id == chat.model?.id } set: { _ in chat.choose(model) }) {
            Text(model.name)
            Text(model.detail)
        }
    }

    private func label(_ name: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            if inChat {
                Text(chat.title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.accent)
            }
            HStack(spacing: 4) {
                Text(name)
                Image(systemName: "chevron.down").imageScale(.small).fontWeight(.semibold)
            }
            .font(inChat ? .caption.weight(.medium) : .headline)
            .foregroundStyle(inChat ? Theme.quiet : Theme.accent)
        }
        .lineLimit(typeSize.isAccessibilitySize ? 2 : 1)
        .multilineTextAlignment(.leading)
        .frame(minHeight: 44)
        .contentShape(.rect)
    }
}
