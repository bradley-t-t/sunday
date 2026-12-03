import SwiftUI

enum AppTab: Hashable {
    case home, chat, truck, routines
}

struct ContentView: View {
    @EnvironmentObject var model: SundayContext
    @EnvironmentObject var pi: PiContext

    var body: some View {
        TabView(selection: $model.tab) {
            Tab("Home", systemImage: "house", value: AppTab.home) {
                HomeView()
            }
            Tab("Chat", systemImage: "bubble.left.and.bubble.right", value: AppTab.chat) {
                ChatView()
            }
            Tab("Truck", systemImage: "truck.pickup.side", value: AppTab.truck) {
                TruckView()
            }
            Tab("Routines", systemImage: "repeat", value: AppTab.routines) {
                RoutinesView()
            }
            .badge(pi.routines?.all.filter { $0.result == "failed" }.count ?? 0)
        }
    }
}
