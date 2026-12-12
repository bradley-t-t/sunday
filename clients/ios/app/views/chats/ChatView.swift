import SwiftUI

/// Sunday, written to: the open chat, the chats in a menu that slides in from the left, and
/// the details in a sheet.
struct ChatView: View {
    @Bindable var chat: ChatContext
    /// Goes back to the Reactor.
    let onTalk: () -> Void
    @State private var text = ""
    @State private var menuOpen = false
    @State private var detailsOpen = false
    @FocusState private var typing: Bool
    @Environment(\.scenePhase) private var phase

    private static let menuWidth: CGFloat = 310

    var body: some View {
        ZStack(alignment: .leading) {
            conversation
                .disabled(menuOpen)
                .overlay {
                    Color.black.opacity(menuOpen ? 0.35 : 0)
                        .ignoresSafeArea()
                        .allowsHitTesting(menuOpen)
                        .onTapGesture { showMenu(false) }
                        .accessibilityHidden(true)
                }
                .offset(x: menuOpen ? Self.menuWidth : 0)
            if menuOpen {
                ChatMenuView(chat: chat, onPick: { showMenu(false) }, onTalk: onTalk)
                    .frame(width: Self.menuWidth)
                    .background(Theme.panel, ignoresSafeAreaEdges: .all)
                    .transition(.move(edge: .leading))
                    .accessibilityAddTraits(.isModal)
                    .accessibilityAction(.escape) { showMenu(false) }
            }
        }
        .background(Theme.ground)
        .overlay {
            // iOS keeps a picture of the screen for the app switcher, and a private chat isn't in it.
            if chat.isPrivate, phase != .active { Theme.ground.ignoresSafeArea() }
        }
        .sheet(isPresented: $detailsOpen) { ChatDetailsView(chat: chat) }
        .task { await chat.start() }
        .onChange(of: phase) { if phase == .active { Task { await chat.catchUp() } } }
    }

    private func showMenu(_ open: Bool) {
        typing = false
        withAnimation(.snappy(duration: 0.28)) { menuOpen = open }
    }

    private var conversation: some View {
        NavigationStack {
            // The lines stay put under the greeting: swapping one for the other would take the
            // keyboard away as the first message is sent.
            lines
                .overlay { if chat.lines.isEmpty { greeting } }
                .background(Theme.ground)
                .safeAreaInset(edge: .bottom) { composer }
                .navigationTitle(chat.title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button("Chats", systemImage: "sidebar.left") { showMenu(true) }
                    }
                    ToolbarItemGroup(placement: .topBarTrailing) {
                        Button("Private Mode", systemImage: chat.isPrivate ? "lock.fill" : "lock.open") {
                            chat.startOver(private: !chat.isPrivate)
                        }
                        .accessibilityValue(chat.isPrivate ? "On" : "Off")
                        Button("Details", systemImage: "info.circle") { typing = false; detailsOpen = true }
                    }
                }
        }
        .gesture(DragGesture(minimumDistance: 24).onEnded { drag in
            if drag.startLocation.x < 40, drag.translation.width > 60 { showMenu(true) }
        })
    }

    private var greeting: some View {
        VStack(spacing: 6) {
            Text(chat.isPrivate ? "Private Mode" : Self.hello(Date())).font(.title.weight(.medium))
            if chat.isPrivate {
                Text("Kept here until you delete it, then gone for good.").font(.subheadline).foregroundStyle(.secondary)
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .contentShape(.rect)
        .onTapGesture { typing = false }
    }

    private static func hello(_ now: Date) -> String {
        switch Calendar.current.component(.hour, from: now) {
        case 5..<12: return "Good morning, sir."
        case 12..<18: return "Good afternoon, sir."
        case 18...: return "Good evening, sir."
        default: return "Good night, sir."
        }
    }

    private var lines: some View {
        ScrollView {
            LazyVStack(spacing: 22) {
                ForEach(chat.lines) { line in
                    ChatLineRow(line: line, isWriting: chat.isWriting && line.id == chat.lines.last?.id)
                }
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 14)
        }
        .defaultScrollAnchor(.bottom, for: .initialOffset)
        .defaultScrollAnchor(.bottom, for: .sizeChanges)
        .scrollDismissesKeyboard(.interactively)
    }

    private var composer: some View {
        HStack(alignment: .bottom, spacing: 8) {
            TextField("Message Sunday", text: $text, axis: .vertical)
                .lineLimit(1...6)
                .focused($typing)
                .padding(.vertical, 8)
            Button(action: act) {
                Image(systemName: symbol)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(Theme.onAccent)
                    .frame(width: 36, height: 36)
                    .background(Theme.accent, in: .circle)
            }
            .accessibilityLabel(chat.isWriting ? "Stop" : empty ? "Talk to Sunday" : "Send")
        }
        .padding(.leading, 18)
        .padding(.trailing, 6)
        .padding(.vertical, 6)
        .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 24))
        .padding(.horizontal, 12)
        .padding(.bottom, 8)
    }

    private var empty: Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    private var symbol: String { chat.isWriting ? "stop.fill" : empty ? "waveform" : "arrow.up" }

    private func act() {
        if chat.isWriting { return chat.stop() }
        if empty { return onTalk() }
        chat.send(text)
        text = ""
    }
}
