import SwiftUI

/// With `panel` off the rows sit straight on the backdrop, for rows that are glass of their own
/// (the truck's buttons).
struct GlassSection<Content: View, Footer: View>: View {
    var title: String?
    var panel = true
    var content: Content
    var footer: Footer

    init(_ title: String? = nil, panel: Bool = true,
         @ViewBuilder content: () -> Content, @ViewBuilder footer: () -> Footer) {
        self.title = title
        self.panel = panel
        self.content = content()
        self.footer = footer()
    }

    private var shape: some Shape { .rect(cornerRadius: Theme.panelRadius, style: .continuous) }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let title {
                Text(title)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 18)
                    .accessibilityAddTraits(.isHeader)
            }
            if panel {
                VStack(alignment: .leading, spacing: 0) {
                    Group(subviews: content) { rows in
                        ForEach(rows) { row in
                            if row.id != rows.first?.id {
                                Divider().padding(.leading, 16)
                            }
                            if row.containerValues.rowBleeds {
                                row
                            } else {
                                row
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .padding(.horizontal, 16)
                                    .padding(.vertical, 12)
                            }
                        }
                    }
                }
                .labelStyle(RowLabelStyle())
                .clipShape(shape)
                .glassEffect(.regular, in: shape)
            } else {
                content
            }
            footer
                .font(.footnote)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 18)
        }
    }
}

extension GlassSection where Footer == EmptyView {
    init(_ title: String? = nil, panel: Bool = true, @ViewBuilder content: () -> Content) {
        self.init(title, panel: panel, content: content) { EmptyView() }
    }
}

extension ContainerValues {
    /// The row lays itself out to the panel's edges (a row button), so the panel adds no padding.
    @Entry var rowBleeds = false
}
