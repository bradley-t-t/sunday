import SwiftUI

/// The app's one screen. Press and hold anywhere to talk; a tap stops Sunday, or starts listening.
struct ReactorView: View {
    let model: SundayContext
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
            .onAppear {
                reactor.canvas.onPress = { model.press() }
                reactor.canvas.onLift = { model.lift($0) }
            }
            .task(id: phase == .background) {
                if phase != .background { await reactor.run(model) }
            }
            .task(id: phase == .background) {
                if phase != .background, !model.demo { await model.home.run() }
            }
    }
}
