import SwiftUI

extension View {
    /// A button or link that is a whole row of a glass panel: full width, the row's height, a
    /// soft highlight while pressed, and a chevron for a link.
    func rowButton(chevron: Bool = false) -> some View {
        buttonStyle(RowButtonStyle(chevron: chevron))
            .containerValue(\.rowBleeds, true)
    }
}

struct RowButtonStyle: ButtonStyle {
    var chevron = false

    func makeBody(configuration: Configuration) -> some View {
        RowButtonBody(configuration: configuration, chevron: chevron)
    }
}

private struct RowButtonBody: View {
    @Environment(\.isEnabled) private var enabled
    let configuration: ButtonStyleConfiguration
    var chevron: Bool

    var body: some View {
        HStack(spacing: 10) {
            configuration.label
                .frame(maxWidth: .infinity, alignment: .leading)
            if chevron {
                Image(systemName: "chevron.right")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.tertiary)
            }
        }
        .foregroundStyle(enabled ? AnyShapeStyle(.primary) : AnyShapeStyle(.tertiary))
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .frame(minHeight: 48)
        .contentShape(.rect)
        .background(configuration.isPressed ? Color.primary.opacity(0.08) : .clear)
        .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
    }
}
