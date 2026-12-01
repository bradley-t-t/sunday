import SwiftUI

/// The first tab: the truck at a glance, what runs next, and a way into the conversation.
struct HomeView: View {
    @EnvironmentObject var model: SundayModel
    @EnvironmentObject var pi: PiStore

    var body: some View {
        NavigationStack {
            GlassPage {
                truckSection
                nextSection
                askSection
            }
            .navigationTitle("Home")
            .refreshable {
                await model.refreshStatus()
                await pi.loadRoutine()
            }
            .task { await pi.loadRoutine() }
        }
    }

    private var truckSection: some View {
        let s = model.status
        let look = TruckLook(s.truckState)
        return GlassSection("Truck") {
            Button { model.tab = .truck } label: {
                HStack(spacing: 14) {
                    Image(systemName: look.symbol)
                        .font(.title3.weight(.semibold))
                        .foregroundStyle(Theme.onAccent)
                        .frame(width: 44, height: 44)
                        .background(Theme.accent, in: .circle)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(look.title).font(.title3.weight(.semibold))
                        Text(s.rangeMiles.map { "\($0) mi of range" } ?? "No report yet")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    Image(systemName: "chevron.right").foregroundStyle(.tertiary)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
    }

    private var nextSection: some View {
        let slots = (pi.routine?.slots ?? []).filter { $0.next != nil }.sorted { $0.next! < $1.next! }
        return GlassSection("Up next") {
            if slots.isEmpty {
                Text(pi.routineError ?? "Nothing scheduled.").foregroundStyle(.secondary)
            } else {
                ForEach(slots) { slot in
                    LabeledContent {
                        Text(slot.next!.nextName)
                    } label: {
                        Text(slot.title)
                    }
                }
            }
        }
    }

    private var askSection: some View {
        GlassSection(panel: false) {
            Button { model.tab = .chat } label: {
                Label("Talk to Sunday", systemImage: "bubble.left.and.bubble.right")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.glassProminent)
            .controlSize(.large)
        }
    }
}
