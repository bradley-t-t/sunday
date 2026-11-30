import SwiftUI
import UIKit

/// The conversation: his questions on the right in ink, Sunday's answers on the left on glass, and
/// the glass composer floating at the bottom with the mic. With Always listen on, saying "Sunday"
/// works from here too.
struct ChatView: View {
    @EnvironmentObject var model: SundayModel
    @State private var confirmClear = false

    var body: some View {
        NavigationStack {
            ChatBody(voice: model.voice)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .simultaneousGesture(TapGesture().onEnded {
                    UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
                })
                .background { Backdrop() }
                .navigationTitle("Sunday")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        let c = Connection(model.status)
                        Button {
                            Task { await model.refreshStatus() }
                        } label: {
                            HStack(spacing: 6) {
                                StatusDot(up: c.up)
                                Text(c.label).font(.subheadline.weight(.medium)).foregroundStyle(.primary)
                            }
                            .padding(.horizontal, 4)
                        }
                        .tint(.primary)
                        .accessibilityLabel("Sunday is \(c.label.lowercased())")
                        .accessibilityHint("Checks again")
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Button {
                            confirmClear = true
                        } label: {
                            Label("Clear chat", systemImage: "trash")
                        }
                        .disabled(model.history.isEmpty)
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Menu {
                            Button("Driving briefing", systemImage: "car") { model.briefing() }
                        } label: {
                            Label("More", systemImage: "ellipsis")
                        }
                    }
                }
                .safeAreaBar(edge: .bottom) {
                    Composer(voice: model.voice)
                }
                .confirmationDialog("Clear the chat?", isPresented: $confirmClear, titleVisibility: .visible) {
                    Button("Clear chat", role: .destructive) { model.clearHistory() }
                } message: {
                    Text("Every question and answer on this iPhone is removed.")
                }
        }
    }
}

/// The thread or, before the first question, the empty state. It watches the voice only for what
/// it heard, so the mic's level doesn't redraw the whole conversation.
private struct ChatBody: View {
    @EnvironmentObject var model: SundayModel
    @ObservedObject var voice: Voice

    var body: some View {
        let hearing = voice.phase == .hearing
        if model.history.isEmpty && !hearing {
            EmptyChat(waiting: voice.phase == .waiting).equatable()
        } else {
            ChatThread(heard: voice.heard, hearing: hearing).equatable()
        }
    }
}

// MARK: - The thread

private struct ChatThread: View, Equatable {
    @EnvironmentObject var model: SundayModel
    var heard: String
    var hearing: Bool

    static func == (a: Self, b: Self) -> Bool { a.heard == b.heard && a.hearing == b.hearing }

    private static let bottom = "bottom"

    /// Changes whenever something new lands, to keep the newest in view.
    private var threadKey: String {
        let last = model.history.last
        return "\(model.history.count)|\(last?.status.rawValue ?? "")|\(last?.said?.count ?? 0)|\(hearing)"
    }

    var body: some View {
        let history = model.history
        ScrollViewReader { proxy in
            ScrollView {
                // Lazy, so a long history (up to 200 exchanges) only builds the bubbles in view.
                LazyVStack(spacing: 0) {
                    ForEach(Array(history.enumerated()), id: \.element.id) { i, e in
                        VStack(spacing: 0) {
                            if i == 0 || !Calendar.current.isDate(e.when, inSameDayAs: history[i - 1].when) {
                                DaySeparator(date: e.when)
                            }
                            ExchangeRow(exchange: e, live: e.live && i == history.count - 1)
                        }
                    }
                    if hearing {
                        HeardBubble(text: heard)
                            .transition(.opacity)
                    }
                    Color.clear.frame(height: 1).id(Self.bottom)
                }
                .padding(.horizontal, 16)
                .padding(.top, 4)
                .padding(.bottom, 10)
            }
            .defaultScrollAnchor(.bottom)
            .scrollDismissesKeyboard(.interactively)
            .onChange(of: threadKey) { _, _ in
                withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo(Self.bottom, anchor: .bottom) }
            }
            .onChange(of: heard) { _, _ in
                if hearing { proxy.scrollTo(Self.bottom, anchor: .bottom) }
            }
        }
    }
}

private struct DaySeparator: View {
    var date: Date
    var body: some View {
        Text(date.dayName)
            .font(.caption.weight(.semibold))
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity)
            .padding(.top, 16)
            .padding(.bottom, 6)
            .accessibilityAddTraits(.isHeader)
    }
}

/// One question and its answer.
private struct ExchangeRow: View {
    @EnvironmentObject var model: SundayModel
    var exchange: Exchange
    var live: Bool

    /// A follow-up that came on its own, with no question on this phone to hang under.
    private var bare: Bool { exchange.followUp != nil && exchange.asked == "Follow-up" }

    var body: some View {
        let e = exchange
        VStack(alignment: .leading, spacing: 4) {
            if !bare {
                HStack(spacing: 0) {
                    Spacer(minLength: 52)
                    Bubble(text: e.asked, mine: true)
                        .contextMenu { menu(copy: e.asked, isAnswer: false) }
                }
            }
            if let said = e.said {
                HStack(spacing: 0) {
                    Bubble(text: said, mine: false)
                        .contextMenu { menu(copy: said, isAnswer: true) }
                    Spacer(minLength: 52)
                }
            } else if live && e.status == .waiting {
                HStack(spacing: 0) {
                    TypingBubble()
                    Spacer(minLength: 0)
                }
            }
            caption
        }
        .padding(.vertical, 5)
        .animation(.easeOut(duration: 0.2), value: e.said)
    }

    @ViewBuilder private var caption: some View {
        let e = exchange
        if live && e.status == .speaking {
            Label("Speaking", systemImage: "speaker.wave.2.fill")
                .font(.caption.weight(.medium))
                .foregroundStyle(Theme.accent)
                .padding(.leading, 12)
        } else if !live {
            // "Follow-up · 7:58 AM", or the note in place of an answer: "Stopped · 12:30 PM".
            let time = e.when.formatted(date: .omitted, time: .shortened)
            let words = [e.followUp != nil ? "Follow-up" : nil, e.note, time].compactMap { $0 }.joined(separator: " · ")
            Group {
                if e.followUp != nil {
                    Text("\(Image(systemName: "arrow.turn.down.right")) \(words)")
                } else {
                    Text(words)
                }
            }
            .font(.caption)
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.leading, 12)
        }
    }

    @ViewBuilder private func menu(copy text: String, isAnswer: Bool) -> some View {
        let e = exchange
        Button("Copy", systemImage: "doc.on.doc") { UIPasteboard.general.string = text }
        if isAnswer, !live, model.canReplay(e.id) || e.followUp != nil {
            Button("Play again", systemImage: "play") { Task { await model.play(e) } }
        }
        if !bare, !live {
            Button("Ask again", systemImage: "arrow.clockwise") { model.submit(e.asked) }
        }
    }
}

/// A chat bubble: his in ink (black in light, white in dark) with the text reversed out of it,
/// Sunday's on clear glass.
struct Bubble: View {
    var text: String
    var mine: Bool

    private var shape: some Shape { .rect(cornerRadius: Theme.bubbleRadius, style: .continuous) }

    var body: some View {
        Text(text)
            .font(.body)
            .foregroundStyle(mine ? Theme.onAccent : Color.primary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14)
            .padding(.vertical, 9)
            .glassEffect(mine ? .regular.tint(Theme.accent) : .regular, in: shape)
            .contentShape(.contextMenuPreview, shape)
    }
}

/// What the mic is taking down, as his next bubble.
private struct HeardBubble: View {
    var text: String
    var body: some View {
        HStack(spacing: 0) {
            Spacer(minLength: 52)
            Text(text.isEmpty ? "Listening…" : text)
                .font(.body)
                .foregroundStyle(text.isEmpty ? Color.secondary : Color.primary)
                .padding(.horizontal, 14)
                .padding(.vertical, 9)
                .glassEffect(.regular, in: .rect(cornerRadius: Theme.bubbleRadius, style: .continuous))
                .overlay {
                    RoundedRectangle(cornerRadius: Theme.bubbleRadius, style: .continuous)
                        .strokeBorder(Theme.accent.opacity(0.35), style: StrokeStyle(lineWidth: 1, dash: [4, 3]))
                }
                .contentTransition(.opacity)
        }
        .padding(.vertical, 5)
    }
}

/// Three dots while Sunday works on an answer.
private struct TypingBubble: View {
    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30)) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            HStack(spacing: 5) {
                ForEach(0..<3, id: \.self) { i in
                    Circle()
                        .fill(Color.secondary)
                        .frame(width: 8, height: 8)
                        .opacity(0.3 + 0.7 * (0.5 + 0.5 * sin(t * 4.5 - Double(i) * 0.9)))
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
            .glassEffect(.regular, in: .rect(cornerRadius: Theme.bubbleRadius, style: .continuous))
        }
        .accessibilityElement()
        .accessibilityLabel("Sunday is working on it")
    }
}

// MARK: - Empty state

private struct EmptyChat: View, Equatable {
    @EnvironmentObject var model: SundayModel
    var waiting: Bool

    static func == (a: Self, b: Self) -> Bool { a.waiting == b.waiting }

    static let suggestions = [
        "Is the truck locked?",
        "What's on my calendar today?",
        "Give me my driving briefing",
        "What did you find?",
    ]

    var body: some View {
        GeometryReader { g in
            ScrollView {
                VStack(spacing: 0) {
                    Image(systemName: "sun.max.fill")
                        .font(.system(size: 46, weight: .semibold))
                        .foregroundStyle(Theme.accent)
                        .frame(width: 104, height: 104)
                        .glassEffect(.regular, in: .circle)
                        .padding(.bottom, 22)
                        .accessibilityHidden(true)
                    Text("Ask Sunday anything")
                        .font(.title2.weight(.semibold))
                        .multilineTextAlignment(.center)
                    Text(waiting ? "Say “Sunday”, tap the mic, or type a question." : "Tap the mic or type a question.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                        .padding(.top, 6)
                    GlassEffectContainer(spacing: 10) {
                        VStack(spacing: 10) {
                            ForEach(Self.suggestions, id: \.self) { s in
                                Button(s) { model.submit(s) }
                                    .buttonStyle(.glass)
                                    .buttonBorderShape(.capsule)
                                    .controlSize(.large)
                                    .foregroundStyle(.primary)
                            }
                        }
                    }
                    .padding(.top, 28)
                }
                .padding(.horizontal, 32)
                .padding(.vertical, 24)
                .frame(maxWidth: .infinity, minHeight: g.size.height)
            }
            .scrollBounceBehavior(.basedOnSize)
            .scrollDismissesKeyboard(.interactively)
        }
    }
}

// MARK: - Composer

/// The bottom of the chat: the voice strip while something is happening, the "Ask Sunday" field
/// and the mic button. Tap the mic to talk, tap again to stop.
private struct Composer: View {
    @EnvironmentObject var model: SundayModel
    @ObservedObject var voice: Voice
    @State private var typed = ""
    @FocusState private var focused: Bool

    private var hearing: Bool { voice.phase == .hearing }
    private var hasText: Bool { !typed.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    var body: some View {
        let mood = model.mood
        let trouble = model.trouble
        VStack(spacing: 8) {
            if let trouble {
                TroubleStrip(text: trouble) { model.dismissTrouble() }
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            GlassEffectContainer(spacing: 10) {
                HStack(alignment: .bottom, spacing: 10) {
                    field
                    mic
                }
            }
            if !mood.active && trouble == nil {
                caption(mood)
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 6)
        .padding(.bottom, 6)
        .animation(.easeOut(duration: 0.2), value: mood)
        .animation(.easeOut(duration: 0.2), value: trouble)
        .animation(.easeOut(duration: 0.15), value: hasText)
        .animation(.easeOut(duration: 0.15), value: focused)
    }

    private var field: some View {
        HStack(alignment: .bottom, spacing: 6) {
            TextField("Ask Sunday", text: $typed, axis: .vertical)
                .lineLimit(1...5)
                .focused($focused)
                .submitLabel(.send)
                .onSubmit(send)
                .onChange(of: typed) { _, now in
                    // The vertical field takes Return as a newline; treat it as Send.
                    if now.hasSuffix("\n") { typed = String(now.dropLast()); send() }
                }
                .padding(.vertical, 11)
            if focused {
                Button {
                    focused = false
                } label: {
                    Image(systemName: "keyboard.chevron.compact.down")
                        .font(.system(size: 18))
                        .foregroundStyle(.secondary)
                        .frame(width: 30, height: 30)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.bottom, 8)
                .transition(.opacity)
                .accessibilityLabel("Hide keyboard")
            }
            if hasText {
                Button(action: send) {
                    Image(systemName: "arrow.up.circle.fill")
                        .font(.system(size: 30))
                        .symbolRenderingMode(.palette)
                        .foregroundStyle(Theme.onAccent, Theme.accent)
                }
                .buttonStyle(.plain)
                .padding(.bottom, 7)
                .transition(.scale(scale: 0.6).combined(with: .opacity))
                .accessibilityLabel("Send")
            }
        }
        .padding(.leading, 16)
        .padding(.trailing, hasText ? 7 : 16)
        .frame(minHeight: 44)
        .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 22, style: .continuous))
    }

    private var mic: some View {
        Button {
            focused = false
            Task { await model.tapMic() }
        } label: {
            Image(systemName: "mic.fill")
                .font(.system(size: 18, weight: .semibold))
                .foregroundStyle(hearing ? Theme.onAccent : Theme.accent)
                .frame(width: 44, height: 44)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .glassEffect(hearing ? .regular.tint(Theme.accent).interactive() : .regular.interactive(), in: .circle)
        .accessibilityLabel(hearing ? "Stop listening" : model.mood.active ? "Stop" : "Talk")
    }

    @ViewBuilder private func caption(_ mood: Mood) -> some View {
        Group {
            if voice.phase == .waiting {
                Label("Listening for “Sunday”", systemImage: "ear")
            } else if mood == .off {
                Label(Mood.off.label, systemImage: "mic.slash")
            } else {
                Label {
                    Text(Mood.idle.label)
                } icon: {
                    Circle().fill(Color.secondary).frame(width: 6, height: 6)
                }
            }
        }
        .font(.caption)
        .foregroundStyle(.secondary)
        .transition(.opacity)
    }

    private func send() {
        let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        typed = ""
        guard !text.isEmpty else { return }
        model.submit(text)
    }
}

/// Why the last thing didn't work, in bold ink behind a warning triangle on a glass capsule, until
/// it's dismissed or something works.
private struct TroubleStrip: View {
    var text: String
    var dismiss: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(Theme.accent)
            Text(text)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(Theme.accent)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 4)
            Button(action: dismiss) {
                Image(systemName: "xmark")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .frame(width: 28, height: 28)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Dismiss")
        }
        .padding(.leading, 16)
        .padding(.trailing, 8)
        .padding(.vertical, 10)
        .glassEffect(.regular, in: .rect(cornerRadius: 22, style: .continuous))
    }
}
