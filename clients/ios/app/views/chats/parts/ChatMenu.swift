import SwiftUI

/// The chat screen's side menu: a new chat, the way back to the Reactor, and the chats:
/// the private ones in Private Mode, and the saved ones out of it.
struct ChatMenu: View {
    let chat: ChatContext
    /// A chat was picked, so the menu closes.
    let onPick: () -> Void
    let onTalk: () -> Void
    @State private var words = ""
    @Environment(\.accessibilityReduceMotion) private var still
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let days = days
        List {
            ForEach(days, id: \.name) { day in
                Section {
                    ForEach(day.chats) { row($0) }
                } header: {
                    Text(day.name).font(.caption.weight(.medium)).foregroundStyle(Theme.quiet).padding(.leading, 4)
                }
            }
            if days.isEmpty {
                Text(chat.isPrivate && chat.lock != .open ? "Locked" : words.isEmpty ? "No chats yet" : "No matches")
                    .font(.subheadline).foregroundStyle(Theme.quiet)
                    .listRowBackground(Color.clear).listRowSeparator(.hidden)
            }
        }
        .listStyle(.plain)
        .listSectionSpacing(6)
        .scrollContentBackground(.hidden)
        .scrollDismissesKeyboard(.interactively)
        .environment(\.defaultMinListRowHeight, 46)
        .contentMargins(.top, 0, for: .scrollContent)
        // The list's own button style, in the text's color: a plain button takes a swipe for a tap.
        .tint(.primary)
        .animation(Motion.spring(still), value: days.map { $0.chats.map(\.id) })
        .safeAreaBar(edge: .top, spacing: 0) { top }
        .safeAreaBar(edge: .bottom, spacing: 0) { talk }
        .task { await chat.refresh() }
    }

    private var top: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text(chat.isPrivate ? "Private Chats" : "Chats")
                    .font(.title2.weight(.semibold)).tracking(-0.5)
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                Button { chat.startOver(private: chat.isPrivate); onPick() } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(Theme.onAccent)
                        .frame(width: 36, height: 36)
                        .background(Theme.accent, in: .circle)
                        .frame(width: 44, height: 44)
                        .contentShape(.rect)
                }
                .buttonStyle(.chat)
                .accessibilityLabel("New Chat")
            }
            HStack(spacing: 9) {
                Image(systemName: "magnifyingglass").font(.footnote.weight(.semibold)).foregroundStyle(Theme.quiet)
                    .accessibilityHidden(true)
                TextField(text: $words, prompt: Text("Search").foregroundStyle(Theme.quiet)) { Text("Search") }
                    .font(.subheadline)
                    .autocorrectionDisabled()
                    .submitLabel(.search)
                if !words.isEmpty {
                    Button { words = "" } label: {
                        Image(systemName: "xmark").font(.caption.weight(.semibold)).foregroundStyle(Theme.quiet)
                            .frame(width: 44, height: 44).contentShape(.rect)
                    }
                    .buttonStyle(.chat)
                    .accessibilityLabel("Clear")
                    .padding(.trailing, -12)
                }
            }
            .padding(.horizontal, 12)
            .frame(minHeight: 44)
            .background(Theme.ground, in: .rect(cornerRadius: 10))
            .overlay { RoundedRectangle(cornerRadius: 10).strokeBorder(Theme.hairline) }
        }
        .padding(.leading, 20)
        .padding(.trailing, 14)
        .padding(.top, 6)
        .padding(.bottom, 8)
        .fading(Theme.panel, from: .top)
    }

    private var talk: some View {
        Button(action: onTalk) {
            HStack(spacing: 10) {
                Image(systemName: "waveform")
                Text("Talk to Sunday")
            }
            .font(.subheadline.weight(.medium))
            .frame(maxWidth: .infinity, minHeight: 48)
            .contentShape(.rect)
        }
        .buttonStyle(.chat)
        .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 24))
        .overlay { RoundedRectangle(cornerRadius: 24).strokeBorder(Theme.hairline) }
        .padding(.leading, 16)
        .padding(.trailing, 14)
        .padding(.bottom, 8)
        .fading(Theme.panel, from: .bottom)
    }

    private func row(_ entry: ChatEntry) -> some View {
        let isOpen = entry.id == chat.openID
        return Button {
            Task { await chat.open(entry.id); onPick() }
        } label: {
            HStack(spacing: 10) {
                Text(entry.title).font(.subheadline.weight(isOpen ? .medium : .regular))
                    .lineLimit(typeSize.isAccessibilitySize ? 2 : 1)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if entry.isWriting { ChatMark(mood: .writing).transition(.opacity) }
            }
            .padding(.horizontal, 4)
        }
        .listRowBackground(RoundedRectangle(cornerRadius: 10)
            .fill(isOpen ? Theme.ground : .clear)
            .strokeBorder(isOpen ? Theme.hairline : .clear)
            .padding(.leading, 10)
            .padding(.trailing, 8))
        .listRowSeparator(.hidden)
        .accessibilityAddTraits(isOpen ? .isSelected : [])
        .swipeActions { deleteButton(entry) }
        .contextMenu { deleteButton(entry) }
    }

    private func deleteButton(_ entry: ChatEntry) -> some View {
        Button("Delete", systemImage: "trash", role: .destructive) { Task { await chat.delete(entry.id) } }
            .tint(Theme.trouble)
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
