import SwiftUI

@main
struct SundayApp: App {
    @StateObject private var model = SundayModel()
    @ObservedObject private var bridge = IntentBridge.shared
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(model)
                .preferredColorScheme(.dark)
                .onChange(of: bridge.pending) { _, _ in handle() }
                .onChange(of: phase) { _, now in if now == .active { handle() } }
        }
    }

    private func handle() {
        guard phase == .active, let pending = bridge.pending else { return }
        bridge.pending = nil
        switch pending {
        case .listen: Task { await model.listenHandsFree() }
        case .ask(let q): model.ask(q)
        }
    }
}
