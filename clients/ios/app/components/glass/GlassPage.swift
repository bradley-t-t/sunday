import SwiftUI

/// A screen of glass panels over the backdrop: Truck and the pages under them.
struct GlassPage<Content: View>: View {
    var content: Content

    init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                content
            }
            .padding(.horizontal, 16)
            .padding(.top, 8)
            .padding(.bottom, 28)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background { Backdrop() }
        .labeledContentStyle(RowLabeledContent())
    }
}
