import SwiftUI

/// The chat screen's side menu: a new chat, the way back to the Reactor, and the chats:
/// the private ones in Private Mode, and the saved ones out of it.
struct ChatMenuView: View {
    let chat: ChatContext
    /// A chat was picked, so the menu closes.
    let onPick: () -> Void
    let onTalk: () -> Void
    @State private var words = ""

    var body: some View {
        List {
            Section {
                Button("New Chat", systemImage: "plus") { chat.startOver(private: chat.isPrivate); onPick() }
                Button("Talk to Sunday", systemImage: "waveform", action: onTalk)
                Label {
                    TextField("Search", text: $words).autocorrectionDisabled()
                } icon: {
                    Image(systemName: "magnifyingglass")
                }
            }
            .plainRow()
            ForEach(days, id: \.name) { day in
                Section(day.name) {
                    ForEach(day.chats) { entry in
                        Button {
                            Task { await chat.open(entry.id); onPick() }
                        } label: {
                            HStack(spacing: 10) {
                                Text(entry.title).lineLimit(1).frame(maxWidth: .infinity, alignment: .leading)
                                if entry.isWriting { PulseDot() }
                            }
                        }
                        .listRowBackground(RoundedRectangle(cornerRadius: 10).fill(entry.id == chat.openID ? Theme.well : .clear).padding(.horizontal, 8))
                        .listRowSeparator(.hidden)
                        .accessibilityAddTraits(entry.id == chat.openID ? .isSelected : [])
                        .swipeActions { deleteButton(entry) }
                        .contextMenu { deleteButton(entry) }
                    }
                }
            }
            if days.isEmpty {
                Text(words.isEmpty ? "No chats yet" : "No matches").foregroundStyle(.secondary).plainRow()
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        // The list's own button style, in the text's color: a plain button takes a swipe for a tap.
        .tint(.primary)
        .task { await chat.refresh() }
    }

    private func deleteButton(_ entry: ChatEntry) -> some View {
        Button("Delete", systemImage: "trash", role: .destructive) { Task { await chat.delete(entry.id) } }
            .tint(.red)
    }

    /// The chats that match the search, newest first, under the day they were last used.
    private var days: [(name: String, chats: [ChatEntry])] {
        let shown = chat.chats.filter { $0.isPrivate == chat.isPrivate && (words.isEmpty || $0.title.localizedCaseInsensitiveContains(words)) }
        let named = Dictionary(grouping: shown) { Self.day($0.date) }
        return ["Today", "Yesterday", "This Week", "Earlier"].compactMap { name in named[name].map { (name, $0) } }
    }

    private static func day(_ date: Date) -> String {
        let calendar = Calendar.current
        if calendar.isDateInToday(date) { return "Today" }
        if calendar.isDateInYesterday(date) { return "Yesterday" }
        let start = calendar.startOfDay(for: .now)
        return date >= calendar.date(byAdding: .day, value: -6, to: start) ?? start ? "This Week" : "Earlier"
    }
}

private extension View {
    func plainRow() -> some View { listRowBackground(Color.clear).listRowSeparator(.hidden) }
}
