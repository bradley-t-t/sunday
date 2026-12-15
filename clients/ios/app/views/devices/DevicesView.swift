import SwiftUI

/// Every TV and computer in the house, and the one picked as a remote for its kind. Opened from the
/// chat's header, or by `sunday://devices`.
struct DevicesView: View {
    @State private var context = DeviceContext()
    @State private var path: [Device] = []
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        NavigationStack(path: $path) {
            List {
                if context.isAway {
                    Text("The Core is out of reach, so the devices can't be listed.")
                        .font(.subheadline).foregroundStyle(Theme.quiet)
                        .listRowBackground(Color.clear)
                }
                group("TVs", context.devices.filter(\.isTV))
                group("Computers", context.devices.filter { !$0.isTV })
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .background(Theme.panel)
            .refreshable { await context.load() }
            .navigationTitle("Devices")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
            .navigationDestination(for: Device.self) { device in
                DeviceRemoteView(context: context, device: device)
            }
        }
        .overlay(alignment: .bottom) { saidLine }
        .presentationDragIndicator(.visible)
        .task { await context.load() }
        .onChange(of: phase) { if phase == .active { Task { await context.load() } } }
    }

    @ViewBuilder private func group(_ title: String, _ devices: [Device]) -> some View {
        if !devices.isEmpty {
            Section(title) {
                ForEach(devices) { device in
                    NavigationLink(value: device) { row(device) }
                }
            }
        }
    }

    private func row(_ device: Device) -> some View {
        let status = context.statuses[device.id]
        return HStack(spacing: 12) {
            Image(systemName: device.isTV ? "tv" : device.kind == .mac ? "laptopcomputer" : "desktopcomputer")
                .font(.system(size: 17)).foregroundStyle(Theme.quiet).frame(width: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(device.name).font(.body.weight(.medium))
                Text(status?.line ?? "Asking").font(.footnote).foregroundStyle(Theme.quiet)
            }
            Spacer(minLength: 8)
            PowerDot(status: status)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }

    /// What Sunday said about the last press, for a few seconds.
    @ViewBuilder private var saidLine: some View {
        if let said = context.said {
            Text(said.text)
                .font(.subheadline)
                .foregroundStyle(said.ok ? Color.primary : Theme.trouble)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 16).padding(.vertical, 10)
                .glassEffect(.regular, in: .capsule)
                .padding(.horizontal, 24).padding(.bottom, 12)
                .transition(Motion.rise(still))
                .id(said.at)
                .task(id: said.at) {
                    try? await Task.sleep(for: .seconds(5))
                    withAnimation(Motion.spring(still)) { context.clearSaid(said.at) }
                }
                .accessibilityAddTraits(.updatesFrequently)
        }
    }
}

/// Filled when it's on, hollow when it's off or asleep, faint while it hasn't answered.
struct PowerDot: View {
    let status: DeviceStatus?

    var body: some View {
        Circle()
            .fill(status?.isOn == true ? Color.primary : .clear)
            .strokeBorder(status == nil || status?.ok == false ? Theme.hairline : Color.primary, lineWidth: 1.2)
            .frame(width: 9, height: 9)
            .accessibilityHidden(true)
    }
}

/// The remote for a device's kind.
struct DeviceRemoteView: View {
    let context: DeviceContext
    let device: Device

    var body: some View {
        ScrollView {
            Group {
                if device.isTV { TVRemoteView(context: context, device: device) }
                else { ComputerPanelView(context: context, device: device) }
            }
            .padding(.horizontal, 20)
            .padding(.bottom, 80)
        }
        .background(Theme.ground)
        .navigationTitle(device.name)
        .navigationBarTitleDisplayMode(.inline)
        .task(id: device.id) {
            // Asked again every 15 seconds while it's on screen.
            while !Task.isCancelled {
                await context.ask(device.id)
                try? await Task.sleep(for: .seconds(15))
            }
        }
    }
}
