import SwiftUI

@main
struct SundayApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @State private var model = SundayContext()
    @State private var chatting = false
    @State private var devicing = false
    @ObservedObject private var bridge = IntentBridge.shared
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            root
                .tint(Theme.accent)
                .onChange(of: bridge.pending) { _, _ in handle() }
                .onChange(of: phase) { _, now in
                    guard now == .active else { return }
                    Task { await model.reopenMic() }
                    handle()
                }
                .onOpenURL { url in
                    if url.host == "truck-test" {
                        // sunday://truck-test?slot=evening: the truck routine, deciding and
                        // notifying only, with nothing sent to the truck.
                        let slot = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?
                            .first { $0.name == "slot" }?.value.flatMap(RoutineSlot.init) ?? .morning
                        Task { await TruckRoutine.run(slot: slot, location: nil, test: true) }
                        return
                    }
                    if url.host == "chat" { chatting = true; return }
                    if url.host == "devices" { chatting = true; devicing = true; return }
                    if url.host == "listen" { bridge.pending = .listen }
                    handle()
                }
                .task {
                    await model.start()
                    handle()
                }
        }
    }

    @ViewBuilder private var root: some View {
        #if DEBUG
        if DemoLaunch.name == "widgets" { WidgetGalleryView() } else { ReactorView(model: model, chatting: $chatting, devicing: $devicing) }
        #else
        ReactorView(model: model, chatting: $chatting, devicing: $devicing)
        #endif
    }

    private func handle() {
        guard phase == .active, !model.demo else { return }
        if SharedStore.takeListenRequest(), bridge.pending == nil { bridge.pending = .listen }
        guard let pending = bridge.pending else { return }
        bridge.pending = nil
        chatting = false      // each of these is spoken, which is the Reactor's
        devicing = false
        switch pending {
        case .listen: Task { await model.start(); await model.listenNow() }
        case .wake: Task { await model.start(); await model.alwaysListen() }
        case .ask(let q): Task { await model.start(); model.ask(q) }
        case .followUp(let n, let tapped): Task { await model.start(); await model.say(followUp: n, tapped: tapped) }
        }
    }
}
