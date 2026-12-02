import SwiftUI

// The app's Liquid Glass pieces: the monochrome backdrop every screen sits on, a scrolling page of
// glass panels, the panel itself (a section of rows with dividers), the row styles that go in it,
// and the small pieces several screens share.

/// Behind every screen: a soft white-to-gray wash in light, black-to-gray in dark, with gentle
/// pools of light and shade so the glass over it has something to bend. Pure grays, no hue.
struct Backdrop: View {
    @Environment(\.colorScheme) private var scheme

    private static let points: [SIMD2<Float>] = [
        [0, 0], [0.5, 0], [1, 0],
        [0, 0.45], [0.6, 0.5], [1, 0.4],
        [0, 1], [0.45, 1], [1, 1],
    ]

    private static let light: [UInt32] = [
        0xFFFFFF, 0xF2F2F2, 0xDEDEDE,
        0xEDEDED, 0xFAFAFA, 0xE4E4E4,
        0xD6D6D6, 0xEAEAEA, 0xF5F5F5,
    ]

    private static let dark: [UInt32] = [
        0x2B2B2B, 0x131313, 0x000000,
        0x0E0E0E, 0x1F1F1F, 0x070707,
        0x000000, 0x111111, 0x262626,
    ]

    var body: some View {
        MeshGradient(width: 3, height: 3, points: Self.points,
                     colors: (scheme == .dark ? Self.dark : Self.light).map { Color(hex: $0) })
            .ignoresSafeArea()
            .accessibilityHidden(true)
    }
}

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

/// A section: its title, its rows on one pane of glass with a divider between each, and the
/// words under it. With `panel` off the rows sit straight on the backdrop (the truck's buttons,
/// which are glass of their own).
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

/// A row's label and value: the label in the primary color, the value trailing in secondary.
struct RowLabeledContent: LabeledContentStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(alignment: .center, spacing: 12) {
            configuration.label
                .foregroundStyle(.primary)
            Spacer(minLength: 8)
            configuration.content
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.trailing)
        }
    }
}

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

extension View {
    /// A pane of glass behind this: a card by default, or a bubble with `Theme.bubbleRadius`.
    /// `interactive` makes it give under the finger.
    func glassPane(_ radius: CGFloat = Theme.cardRadius, interactive: Bool = false) -> some View {
        glassEffect(.regular.interactive(interactive), in: .rect(cornerRadius: radius, style: .continuous))
    }
}

/// The send button at the end of a message field: an arrow in an ink disc.
struct SendButton: View {
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: "arrow.up.circle.fill")
                .font(.system(size: 30))
                .symbolRenderingMode(.palette)
                .foregroundStyle(Theme.onAccent, Theme.accent)
        }
        .buttonStyle(.plain)
        .padding(.bottom, 7)
        .accessibilityLabel("Send")
    }
}

/// A row that waits on the Pi: a spinner and "Loading".
struct LoadingRow: View {
    var body: some View {
        HStack(spacing: 10) {
            ProgressView()
            Text("Loading").foregroundStyle(.secondary)
        }
    }
}
