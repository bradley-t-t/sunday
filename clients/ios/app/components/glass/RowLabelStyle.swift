import SwiftUI

/// A row's icon and title, the icons lined up in one column.
struct RowLabelStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            configuration.icon
                .frame(width: 24)
            configuration.title
        }
    }
}
