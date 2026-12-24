import SwiftUI

/// Where a message is written or dictated. It never reads the chat's lines, which change on every word.
struct ChatComposer: View {
    let chat: ChatContext
    let dictation: DictationContext
    @Binding var text: String
    var typing: FocusState<Bool>.Binding
    /// A chat is open, so the ring is small and here.
    let inChat: Bool
    let onTalk: () -> Void

    /// What was in the field before the dictated words.
    @State private var before = ""
    /// The last button ended it, and is waiting for the last words.
    @State private var isEnding = false
    @State private var sends = 0
    @State private var stops = 0
    @Environment(\.accessibilityReduceMotion) private var still
    @Environment(\.openURL) private var openURL
    @ScaledMetric(relativeTo: .subheadline) private var symbolSize = 16.0

    var body: some View {
        VStack(spacing: 10) {
            if let refusal = dictation.refusal { refused(refusal).transition(Motion.rise(still)) }
            bar
        }
        .padding(.horizontal, 12)
        .padding(.bottom, 8)
        .animation(Motion.spring(still), value: dictation.phase)
        .animation(Motion.spring(still), value: inChat)
        .animation(Motion.spring(still), value: use)
        .onChange(of: dictation.words) {
            if dictation.phase == .listening || dictation.phase == .closing { text = joined(dictation.words) }
        }
        .onChange(of: dictation.phase) {
            // A call or leaving the app ended it: its words are still there to take.
            if dictation.phase == .off, !isEnding, !dictation.words.isEmpty { take() }
        }
        .sensoryFeedback(.impact(weight: .light), trigger: sends)
        .sensoryFeedback(.impact(flexibility: .rigid), trigger: stops)
        .sensoryFeedback(trigger: dictation.phase) { was, now in
            now == .listening ? .start : was == .listening ? .stop : nil
        }
    }

    private var bar: some View {
        HStack(alignment: .bottom, spacing: 0) {
            if inChat {
                ChatPresence(chat: chat, dictation: dictation, side: 42)
                    .padding(.bottom, 1)
                    .transition(still ? .opacity : .scale(scale: 0.4).combined(with: .opacity))
            }
            field
            if !dictation.isOn {
                button("Dictate", "mic", action: dictate)
                    .foregroundStyle(Theme.quiet)
                    .transition(still ? .opacity : .scale(scale: 0.6).combined(with: .opacity))
            }
            button(use.name, use.symbol, action: act)
                .foregroundStyle(Theme.onAccent)
                .background { Circle().fill(use == .endDictation ? Theme.owner : Theme.accent).padding(3) }
                .disabled(dictation.phase == .opening || dictation.phase == .closing)
        }
        .padding(.leading, inChat ? 5 : 16)
        .padding(.trailing, 4)
        .padding(.vertical, 4)
        .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 24))
        .overlay { RoundedRectangle(cornerRadius: 24).strokeBorder(dictation.isOn ? Theme.owner.opacity(0.6) : Theme.hairline) }
        .shadow(color: .black.opacity(0.08), radius: 18, y: 6)
    }

    private var field: some View {
        TextField(text: $text, prompt: Text(dictation.isOn ? "Listening" : "Message Sunday").foregroundStyle(Theme.quiet), axis: .vertical) {
            Text("Message Sunday")
        }
        .font(.body)
        .lineLimit(1...6)
        .focused(typing)
        .opacity(dictation.isOn && !text.isEmpty ? 0 : 1)
        .disabled(dictation.isOn)
        .overlay {
            // A field that isn't being typed in doesn't follow its last line, and dictation adds to the end.
            if dictation.isOn {
                ScrollView { Text(text).font(.body).frame(maxWidth: .infinity, alignment: .leading) }
                    .defaultScrollAnchor(.bottom)
                    .scrollIndicators(.hidden)
                    .contentShape(.rect)
                    .onTapGesture { endDictation(thenType: true) }
            }
        }
        .padding(.vertical, 12)
        .padding(.leading, inChat ? 5 : 0)
    }

    private func button(_ name: String, _ symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: min(symbolSize, 22), weight: .semibold))
                .contentTransition(Motion.symbol(still))
                .frame(width: 44, height: 44)
                .contentShape(.circle)
        }
        .buttonStyle(.chat)
        .accessibilityLabel(name)
    }

    private func refused(_ why: DictationContext.Refusal) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text(why.words).font(.subheadline).lineSpacing(4)
                Spacer(minLength: 0)
                Button { dictation.cancel() } label: {
                    Image(systemName: "xmark").font(.footnote.weight(.semibold)).foregroundStyle(Theme.quiet)
                        .frame(width: 44, height: 44).contentShape(.rect)
                }
                .buttonStyle(.chat)
                .padding(-10)
                .accessibilityLabel("Close")
            }
            if why.isInSettings {
                Button {
                    dictation.cancel()
                    if let settings = URL(string: UIApplication.openSettingsURLString) { openURL(settings) }
                } label: {
                    Text("Open Settings").font(.footnote.weight(.semibold)).underline().frame(minHeight: 44).contentShape(.rect)
                }
                .buttonStyle(.chat)
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 14)
        .padding(.bottom, why.isInSettings ? 0 : 14)
        .glassEffect(.regular, in: .rect(cornerRadius: 14))
        .overlay { RoundedRectangle(cornerRadius: 14).strokeBorder(Theme.hairline) }
    }

    /// What the last button does now.
    private enum Use {
        case endDictation, stop, talk, send

        var name: String {
            switch self {
            case .endDictation: return "End Dictation"
            case .stop: return "Stop"
            case .talk: return "Talk to Sunday"
            case .send: return "Send"
            }
        }

        var symbol: String {
            switch self {
            case .endDictation: return "checkmark"
            case .stop: return "stop.fill"
            case .talk: return "waveform"
            case .send: return "arrow.up"
            }
        }
    }

    private var use: Use {
        if dictation.isOn { return .endDictation }
        if chat.isWriting { return .stop }
        return text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? .talk : .send
    }

    private func act() {
        switch use {
        case .endDictation: endDictation()
        case .stop:
            stops += 1
            chat.stop()
        case .talk: onTalk()
        case .send:
            sends += 1
            withAnimation(Motion.spring(still)) { chat.send(text) }
            text = ""
        }
    }

    private func dictate() {
        typing.wrappedValue = false
        before = text.trimmingCharacters(in: .whitespacesAndNewlines)
        Task { await dictation.start() }
    }

    /// The words stay in the field to edit. Nothing is sent.
    private func endDictation(thenType: Bool = false) {
        if dictation.phase == .listening { take(thenType: thenType) }
    }

    private func take(thenType: Bool = false) {
        isEnding = true
        Task {
            let words = await dictation.finish()
            // None are left when it was cancelled meanwhile, and the field has what was heard.
            if !words.isEmpty { text = joined(words) }
            isEnding = false
            if thenType { typing.wrappedValue = true }
        }
    }

    private func joined(_ words: String) -> String {
        [before, words].filter { !$0.isEmpty }.joined(separator: " ")
    }
}
