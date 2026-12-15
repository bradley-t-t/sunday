import SwiftUI

/// The app's first screen. Press and hold anywhere to talk; a tap stops Sunday, or starts listening.
/// The button in the corner opens the chat.
struct ReactorView: View {
    let model: SundayContext
    @Binding var chatting: Bool
    /// The Devices sheet, which opens over the chat.
    @Binding var devicing: Bool
    @State private var chat = ChatContext()
    @StateObject private var reactor = ReactorContext()
    @Environment(\.scenePhase) private var phase

    var body: some View {
        ReactorSurface(canvas: reactor.canvas)
            .background(Theme.ground)
            .ignoresSafeArea()
            .statusBarHidden()
            .persistentSystemOverlays(.hidden)
            .accessibilityElement()
            .accessibilityLabel("Sunday")
            .accessibilityValue(reactor.state.words)
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { model.press(); model.lift(.still) }
            .overlay(alignment: .bottomTrailing) {
                Button { chatting = true } label: {
                    Image(systemName: "bubble.left").font(.system(size: 18, weight: .medium)).frame(width: 48, height: 48)
                }
                .glassEffect(.regular.interactive(), in: .circle)
                .padding(24)
                .accessibilityLabel("Chat With Sunday")
            }
            .fullScreenCover(isPresented: $chatting) {
                ChatView(chat: chat, dictation: model.dictation, onTalk: { chatting = false }, devicesOpen: $devicing).tint(Theme.accent)
            }
            .onAppear {
                reactor.canvas.onPress = { model.press() }
                reactor.canvas.onLift = { model.lift($0) }
            }
            .task(id: phase == .background || chatting) {
                if phase != .background, !chatting { await reactor.run(model) }
            }
            .task(id: phase == .background) {
                if phase != .background, !model.demo { await model.home.run() }
            }
    }
}
