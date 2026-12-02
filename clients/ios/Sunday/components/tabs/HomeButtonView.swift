import SwiftUI

/// The top-left button on every other tab's first screen: goes to the Home tab.
struct HomeButtonView: View {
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
