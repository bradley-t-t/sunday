import SwiftUI

@main
struct SundayApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var model = SundayModel()
    @StateObject private var pi = PiStore()
    @ObservedObject private var bridge = IntentBridge.shared
    @Environment(\.scenePhase) private var phase

    init() {
        #if DEBUG
        if let i = CommandLine.arguments.firstIndex(of: "-demo"), i + 1 < CommandLine.arguments.count {
            DemoLaunch.name = CommandLine.arguments[i + 1]
            DemoLaunch.bottom = CommandLine.arguments.contains("-bottom")
        }
        #endif
    }

    var body: some Scene {
        WindowGroup {
            root
                .environmentObject(model)
                .environmentObject(pi)
                .tint(Theme.accent)
                .onChange(of: bridge.pending) { _, _ in handle() }
                .onChange(of: phase) { _, now in if now == .active { model.caughtUp(); handle() } }
                .onOpenURL { url in
                    if url.host == "truck-test" {
                        // sunday://truck-test?slot=evening: the truck routine, deciding and
                        // notifying only, with nothing sent to the truck.
                        let slot = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?
                            .first { $0.name == "slot" }?.value.flatMap(RoutineSlot.init) ?? .morning
                        Task { await TruckRoutine.run(slot: slot, location: nil, test: true) }
                        return
                    }
                    if url.host == "listen" { bridge.pending = .listen }
                    handle()
                }
                .task {
                    let shown = model
                    AppDelegate.onOpen = { asked, said in shown.showFollowUp(asked: asked, said: said) }
                    await model.start()
                    handle()
                }
        }
    }

    @ViewBuilder private var root: some View {
        #if DEBUG
        if let name = DemoLaunch.name {
            DemoRoot(name: name).onAppear { model.setUpDemo(name, pi: pi) }
        } else {
            ContentView()
        }
        #else
        ContentView()
        #endif
    }

    private func handle() {
        guard phase == .active, !model.demo else { return }
        if SharedStore.takeListenRequest(), bridge.pending == nil { bridge.pending = .listen }
        guard let pending = bridge.pending else { return }
        bridge.pending = nil
        switch pending {
        case .listen: model.tab = .chat; Task { await model.start(); await model.listenNow() }
        case .wake: Task { await model.start(); if !Settings.alwaysListen { await model.setAlwaysListen(true) } }
        case .ask(let q): model.tab = .chat; Task { await model.start(); model.ask(q) }
        }
    }
}

enum DemoLaunch {
    static var name: String?
    /// `-bottom` with `-demo`: long screens start scrolled to the end, for the design check.
    static var bottom = false
}
