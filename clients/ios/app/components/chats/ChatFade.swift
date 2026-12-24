import SwiftUI

extension View {
    /// A bar over a list: the list fades into the bar's color instead of showing through its words.
    func fading(_ color: Color, from edge: VerticalEdge) -> some View {
        background {
            VStack(spacing: 0) {
                if edge == .top { color }
                // As long on a bar of any height, so it never reaches the words of a tall one.
                LinearGradient(colors: [color, color.opacity(0)],
                               startPoint: edge == .top ? .top : .bottom, endPoint: edge == .top ? .bottom : .top)
                    .frame(height: 20)
                if edge == .bottom { color }
            }
            .padding(edge == .top ? .bottom : .top, -14)
            .ignoresSafeArea()
            .allowsHitTesting(false)
        }
    }
}
