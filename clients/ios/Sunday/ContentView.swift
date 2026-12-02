import SwiftUI

enum AppTab: Hashable {
    case home, chat, truck, routines
}

/// The app: four tabs. Home is the first, a live feed of what Sunday is thinking and working on;
/// Chat is the conversation and the way to talk; Truck has the truck's status, its buttons and the
/// routine; Routines is everything that runs on a clock, as one list.
struct ContentView: View {
    @EnvironmentObject var model: SundayModel
    @EnvironmentObject var pi: PiStore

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

/// The top-left button on every other tab's first screen: goes to the Home tab.
struct HomeButton: View {
    @EnvironmentObject var model: SundayModel

    var body: some View {
        Button {
            model.tab = .home
        } label: {
            Image(systemName: "house")
        }
        .accessibilityLabel("Home")
    }
}
