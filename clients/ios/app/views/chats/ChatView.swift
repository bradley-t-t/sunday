import QuickLook
import SwiftUI

/// Sunday, written to: the open chat on a sheet that slides aside for the menu of chats, and the
/// details in a panel from below.
struct ChatView: View {
    let chat: ChatContext
    let dictation: DictationContext
    /// Goes back to the Reactor.
    let onTalk: () -> Void
    /// The Devices sheet is open.
    @Binding var devicesOpen: Bool

    @State private var text = ""
    @State private var menuOpen = false
    /// How far a finger has pulled the menu from where it was.
    @State private var pull: CGFloat = 0
    @State private var detailsOpen = false
    @State private var file: URL?
    /// The open chat has lines. Kept here so that this view, the header and the composer don't read
    /// the lines, which change on every word.
    @State private var inChat = false
    @FocusState private var typing: Bool
    @Environment(\.scenePhase) private var phase
    @Environment(\.accessibilityReduceMotion) private var still

    private static let menuWidth: CGFloat = 316
    private static let corner: CGFloat = 46

    var body: some View {
        ZStack(alignment: .leading) {
            if slide > 0 {
                ChatMenu(chat: chat, onPick: { showMenu(false) }, onTalk: onTalk)
                    .frame(width: Self.menuWidth)
                    .offset(x: still ? 0 : (out - 1) * 48)
                    .opacity(out)
                    .accessibilityAddTraits(.isModal)
                    .accessibilityAction(.escape) { showMenu(false) }
            }
            conversation
                // The ring holds still while this is off, so nothing draws under the menu or a sheet.
                .disabled(menuOpen || detailsOpen || file != nil)
                .overlay { aside }
                .mask { sheet.ignoresSafeArea() }
                // It moves as one: without this, what appears on it meanwhile is placed where it will end.
                .geometryGroup()
                .offset(x: slide)
        }
        .background(Theme.panel, ignoresSafeAreaEdges: .all)
        .overlay {
            // iOS keeps a picture of the screen for the app switcher, and a private chat isn't in it.
            if chat.isPrivate, phase != .active { Theme.ground.ignoresSafeArea() }
        }
        .sheet(isPresented: $detailsOpen) { ChatDetailsView(chat: chat) }
        .sheet(isPresented: $devicesOpen) { DevicesView().tint(Theme.accent) }
        .quickLookPreview($file)
        .task { await chat.start() }
        .onChange(of: phase) {
            if phase == .active { Task { await chat.catchUp() } }
            // A file's preview lies over the cover.
            else if chat.isPrivate { file = nil }
            if phase == .background { chat.relock() }
        }
        .onChange(of: chat.lock) { was, _ in
            guard was == .open else { return }
            text = ""
            dictation.cancel()
        }
        .onDisappear {
            dictation.cancel()
            chat.relock()
        }
    }

    private var slide: CGFloat { min(Self.menuWidth, max(0, (menuOpen ? Self.menuWidth : 0) + pull)) }
    /// How far the conversation is out of the way, 0 to 1.
    private var out: CGFloat { slide / Self.menuWidth }
    /// The conversation's outline, whose corners round as it leaves the screen's edge.
    private var sheet: RoundedRectangle { RoundedRectangle(cornerRadius: Self.corner * out, style: .continuous) }

    private func showMenu(_ open: Bool) {
        typing = false
        // The words dictated so far are already in the field.
        if open { dictation.cancel() }
        withAnimation(Motion.spring(still)) { menuOpen = open; pull = 0 }
    }

    private var conversation: some View {
        ChatLines(chat: chat, inChat: $inChat, onFile: show, onRetry: retry)
        // The lines stay put under the greeting: swapping one for the other would take the
        // keyboard away as the first message is sent.
        .overlay { ChatGreeting(chat: chat, dictation: dictation, isShown: !inChat) { typing = false } }
        .safeAreaBar(edge: .top, spacing: 0) { header }
        .safeAreaBar(edge: .bottom, spacing: 0) {
            if chat.isPrivate, chat.lock != .open {
                PrivateLock(chat: chat)
            } else {
                ChatComposer(chat: chat, dictation: dictation, text: $text, typing: $typing, inChat: inChat, onTalk: onTalk)
            }
        }
        .background(Theme.ground, ignoresSafeAreaEdges: .all)
        .gesture(edgeSwipe)
    }

    private var edgeSwipe: some Gesture {
        DragGesture(minimumDistance: 16)
            .onChanged { drag in
                guard drag.startLocation.x < 40, drag.translation.width > 0 else { return }
                typing = false
                pull = drag.translation.width
            }
            .onEnded { drag in
                guard drag.startLocation.x < 40 else { return }
                showMenu(drag.predictedEndTranslation.width > 120)
            }
    }

    /// Over the conversation while the menu is out: it dims, and a tap or a swipe back brings it home.
    private var aside: some View {
        ZStack {
            Theme.ground.opacity(0.45 * out)
            sheet.strokeBorder(Theme.hairline).opacity(out)
        }
        .ignoresSafeArea()
        .contentShape(.rect)
        .allowsHitTesting(menuOpen)
        .onTapGesture { showMenu(false) }
        .gesture(DragGesture(minimumDistance: 12)
            .onChanged { pull = min(0, $0.translation.width) }
            .onEnded { showMenu($0.predictedEndTranslation.width > -100) })
        .accessibilityHidden(true)
    }

    private var header: some View {
        HStack(spacing: 0) {
            Button { showMenu(true) } label: {
                VStack(alignment: .leading, spacing: 6) {
                    Capsule().frame(width: 19, height: 2)
                    Capsule().frame(width: 12, height: 2)
                }
                .frame(width: 44, height: 44)
                .contentShape(.rect)
            }
            .accessibilityLabel("Chats")
            ChatModelMenu(chat: chat, inChat: inChat).padding(.leading, 4)
            Spacer(minLength: 12)
            Button {
                dictation.cancel()
                withAnimation(Motion.spring(still)) { chat.startOver(private: !chat.isPrivate) }
            } label: {
                Image(systemName: chat.isPrivate ? "lock.fill" : "lock.open")
                    .contentTransition(Motion.symbol(still))
                    .frame(width: 44, height: 44)
                    .contentShape(.rect)
            }
            .accessibilityLabel("Private Mode")
            .accessibilityValue(chat.isPrivate ? "On" : "Off")
            Button { typing = false; devicesOpen = true } label: {
                Image(systemName: "appletvremote.gen4").frame(width: 44, height: 44).contentShape(.rect)
            }
            .accessibilityLabel("Devices")
            Button { typing = false; detailsOpen = true } label: {
                Image(systemName: "info.circle").frame(width: 44, height: 44).contentShape(.rect)
            }
            .accessibilityLabel("Details")
        }
        .font(.system(size: 18))
        .buttonStyle(.chat)
        .padding(.horizontal, 8)
        .padding(.bottom, 4)
        .fading(Theme.ground, from: .top)
    }

    /// Puts a message back in the field, before whatever is being written there.
    private func retry(_ asked: String) {
        // The words dictated so far are already in the field.
        dictation.cancel()
        if !text.hasPrefix(asked) { text = [asked, text].filter { !$0.isEmpty }.joined(separator: "\n") }
        typing = true
    }

    private func show(_ path: String) { Task { file = await chat.file(path) } }
}

/// The open chat's lines, newest at the bottom.
private struct ChatLines: View {
    let chat: ChatContext
    @Binding var inChat: Bool
    let onFile: (String) -> Void
    /// Puts the message a failed reply was for back in the field.
    let onRetry: (String) -> Void
    /// The first line shown of the chat it was set for. Earlier ones are added as they are scrolled to.
    @State private var start = (chat: "", line: 0)
    @State private var position = ScrollPosition(edge: .bottom)
    /// How far the place being read is from the end, while earlier lines are added above it.
    @State private var kept: CGFloat?
    @Environment(\.accessibilityReduceMotion) private var still

    private static let page = 20

    /// A chat just opened starts a page from its end.
    private var first: Int {
        let last = max(0, chat.lines.count - Self.page)
        return start.chat == chat.openID ? min(start.line, last) : last
    }

    var body: some View {
        ScrollView {
            // A lazy stack opens on a blank screen when the last reply is much taller than it, so this
            // one is plain and holds only the lines near where the chat is being read.
            VStack(spacing: 26) {
                ForEach(chat.lines[first...]) { line in
                    let mood = mood(line)
                    ChatLineRow(line: line, mood: mood, isWaking: mood == .thinking && chat.status == .waking,
                                opens: line.files.filter(chat.canOpen), onFile: onFile, onRetry: { retry(line) })
                        // Only the line being written is drawn again as its words come.
                        .equatable()
                        // Only a message being sent is added with an animation, so a saved chat's
                        // lines are simply there.
                        .transition(Motion.rise(still))
                }
            }
            // With no lines the stack has no width of its own, and the greeting is laid out in it.
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 20)
            .padding(.vertical, 16)
        }
        .defaultScrollAnchor(.bottom, for: .initialOffset)
        .defaultScrollAnchor(.bottom, for: .sizeChanges)
        .scrollPosition($position)
        .scrollDismissesKeyboard(.interactively)
        .onChange(of: chat.openID, initial: true) {
            start = (chat.openID, first)
            position.scrollTo(edge: .bottom)
        }
        // Added at rest, since moving the place back would stop a scroll under way.
        .onScrollPhaseChange { _, phase, context in
            let space = context.geometry
            guard phase == .idle, first > 0, space.contentOffset.y < space.containerSize.height * 2 else { return }
            kept = space.contentSize.height - space.contentOffset.y - space.contentInsets.top
            start.line = max(0, first - Self.page)
        }
        .onScrollGeometryChange(for: CGFloat.self, of: \.contentSize.height) { _, height in
            guard let kept else { return }
            position.scrollTo(y: height - kept)
            self.kept = nil
        }
        .onChange(of: chat.lines.isEmpty, initial: true) { _, empty in
            withAnimation(Motion.spring(still)) { inChat = !empty }
        }
    }

    private func mood(_ line: ChatLine) -> ChatRing.Mood? {
        guard chat.isWriting, line.id == chat.lines.last?.id else { return nil }
        return chat.activity == .thinking ? .thinking : .writing
    }

    private func retry(_ line: ChatLine) {
        guard let at = chat.lines.firstIndex(where: { $0.id == line.id }),
              let asked = chat.lines[..<at].last(where: { $0.who == .you }) else { return }
        onRetry(asked.text)
    }
}

/// What an empty chat shows: the ring, with a greeting inside it. As a chat opens the ring draws in
/// toward the composer, where the small one takes over.
private struct ChatGreeting: View {
    let chat: ChatContext
    let dictation: DictationContext
    let isShown: Bool
    let onTap: () -> Void
    @ScaledMetric(relativeTo: .largeTitle) private var size = 34.0
    @Environment(\.accessibilityReduceMotion) private var still
    @Environment(\.dynamicTypeSize) private var typeSize

    private static let ring: CGFloat = 440

    var body: some View {
        GeometryReader { space in
            let fit = min(1, space.size.width / 402, space.size.height / 400)
            let leaving = !isShown && !still
            ZStack {
                ChatPresence(chat: chat, dictation: dictation, side: Self.ring, isShown: isShown)
                    .scaleEffect(leaving ? 0.1 : fit)
                    .offset(x: leaving ? 32 - space.size.width / 2 : 0, y: leaving ? space.size.height / 2 + 30 : 0)
                words
                    .opacity(isShown ? 1 : 0)
                    // Gone before the ring crosses it.
                    .animation(.easeOut(duration: isShown ? 0.3 : 0.1), value: isShown)
                    .frame(width: 292, height: 220)
                    .scaleEffect(fit)
            }
            .frame(width: space.size.width, height: space.size.height)
        }
        .opacity(isShown ? 1 : 0)
        .contentShape(.rect)
        .onTapGesture(perform: onTap)
        .allowsHitTesting(isShown)
        .accessibilityHidden(!isShown)
    }

    private var words: some View {
        VStack(spacing: 12) {
            Text(chat.isPrivate ? "Private Mode" : Self.hello(Date()))
                .font(.system(size: min(size, 44), weight: .medium))
                .tracking(-1)
                .lineLimit(typeSize.isAccessibilitySize ? 2 : 1)
                .minimumScaleFactor(0.8)
                .accessibilityAddTraits(.isHeader)
            if chat.isPrivate {
                Text(lockWords)
                    .font(.subheadline).lineSpacing(3).foregroundStyle(Theme.quiet).minimumScaleFactor(0.5)
                    .frame(width: 224)
            }
        }
        .multilineTextAlignment(.center)
        .contentTransition(.opacity)
    }

    private var lockWords: String {
        switch chat.lock {
        case .unknown: return "Sunday is out of reach."
        case .new: return "Choose a passphrase of 16 or more characters. Nothing else opens these chats, so if you forget it they are gone."
        case .locked, .open: return "Only your passphrase or your face opens these chats."
        }
    }

    private static func hello(_ now: Date) -> String {
        switch Calendar.current.component(.hour, from: now) {
        case 5..<12: return "Good\u{00a0}morning, sir."
        case 12..<18: return "Good\u{00a0}afternoon, sir."
        case 18...: return "Good\u{00a0}evening, sir."
        default: return "Good\u{00a0}night, sir."
        }
    }
}
