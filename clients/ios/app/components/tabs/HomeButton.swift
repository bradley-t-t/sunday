import SwiftUI

/// The top-left button on every other tab's first screen: goes to the Home tab.
struct HomeButton: View {
    @EnvironmentObject var model: SundayContext

    var body: some View {
        Button {
            model.tab = .home
        } label: {
            Image(systemName: "house")
        }
        .accessibilityLabel("Home")
    }
}
