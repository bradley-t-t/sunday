import SwiftUI

/// A computer's panel: how it is, its power, its volume, and opening something or putting a message
/// on its screen. Restart and Shut Down ask for a second press.
struct ComputerPanelView: View {
    let context: DeviceContext
    let device: Device
    @State private var sure = ""
    @State private var target = ""
    @State private var message = ""
    @State private var level: Double?

    private static let actions: [(action: String, label: String, symbol: String)] = [
        ("wake", "Wake", "sunrise"), ("lock", "Lock", "lock"), ("screen_off", "Screen Off", "display"),
        ("sleep", "Sleep", "moon"), ("restart", "Restart", "arrow.clockwise"), ("shutdown", "Shut Down", "power"),
    ]
    private static let askTwice: Set = ["restart", "shutdown"]

    private var status: DeviceStatus? { context.statuses[device.id] }

    private var facts: [(String, String)] {
        guard let s = status, s.ok else { return [] }
        var out: [(String, String)] = []
        if let v = s.battery { out.append(("Battery", v)) }
        if let v = s.volume { out.append(("Volume", "\(v)\(s.muted == true ? ", muted" : "")")) }
        if let v = s.frontApp { out.append(("In Front", v)) }
        if let v = s.signedIn { out.append(("Signed In", v ? "Yes" : "No")) }
        if let v = s.locked { out.append(("Locked", v ? "Yes" : "No")) }
        if let v = s.uptime { out.append(("Up", v)) }
        return out
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 26) {
            Text(status?.say ?? "Asking it how it is")
                .font(.subheadline).foregroundStyle(Theme.quiet)
                .padding(.top, 8)

            if !facts.isEmpty {
                LazyVGrid(columns: [GridItem(.flexible(), alignment: .leading), GridItem(.flexible(), alignment: .leading)], spacing: 12) {
                    ForEach(facts, id: \.0) { fact in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(fact.0).font(.caption).foregroundStyle(Theme.quiet)
                            Text(fact.1).font(.subheadline.weight(.medium)).lineLimit(1)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                .padding(16)
                .overlay { RoundedRectangle(cornerRadius: 14).strokeBorder(Theme.hairline) }
            }

            section("Power") {
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: 3), spacing: 8) {
                    ForEach(Self.actions, id: \.action) { a in
                        let isAsking = sure == a.action
                        Button { power(a.action) } label: {
                            VStack(spacing: 6) {
                                Image(systemName: a.symbol).font(.system(size: 18))
                                Text(isAsking ? "Press Again" : a.label).font(.caption.weight(.medium))
                            }
                            .foregroundStyle(isAsking ? Theme.onAccent : Color.primary)
                            .frame(maxWidth: .infinity, minHeight: 72)
                            .background(isAsking ? Theme.trouble : Theme.well, in: .rect(cornerRadius: 14))
                        }
                        .buttonStyle(.remote)
                        .accessibilityLabel(isAsking ? "Press again to \(a.label.lowercased())" : a.label)
                    }
                }
            }

            section("Volume") {
                HStack(spacing: 12) {
                    RemoteButton(label: status?.muted == true ? "Unmute" : "Mute", symbol: status?.muted == true ? "speaker.slash" : "speaker.wave.2") {
                        context.run("set_volume", on: device.id, ["action": status?.muted == true ? "unmute" : "mute"])
                    }
                    RemoteButton(label: "Volume Down", symbol: "minus") { context.run("set_volume", on: device.id, ["action": "down", "amount": 6]) }
                    if let level {
                        Slider(value: Binding(get: { level }, set: { self.level = $0 }), in: 0...100) { editing in
                            if !editing { context.run("set_volume", on: device.id, ["action": "set", "amount": Int(level)]) }
                        }
                        .tint(.primary)
                        .accessibilityLabel("Volume")
                    } else {
                        Spacer()
                    }
                    RemoteButton(label: "Volume Up", symbol: "plus") { context.run("set_volume", on: device.id, ["action": "up", "amount": 6]) }
                }
            }

            section("Open") {
                field("An app or a web address", text: $target, button: "Open") {
                    context.run("open", on: device.id, ["target": target]); target = ""
                }
            }
            section("Message") {
                field("Put a message on its screen", text: $message, button: "Show") {
                    context.run("show_message", on: device.id, ["message": message]); message = ""
                }
            }
        }
        .frame(maxWidth: 460)
        .frame(maxWidth: .infinity)
        .onChange(of: status?.volume, initial: true) { level = status?.volume.map(Double.init) }
        .task(id: sure) {
            guard !sure.isEmpty else { return }
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { sure = "" }
        }
    }

    private func power(_ action: String) {
        if Self.askTwice.contains(action), sure != action {
            UINotificationFeedbackGenerator().notificationOccurred(.warning)
            sure = action
            return
        }
        sure = ""
        context.run("set_power", on: device.id, ["action": action])
    }

    private func section(_ title: String, @ViewBuilder content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.footnote.weight(.medium)).foregroundStyle(Theme.quiet).accessibilityAddTraits(.isHeader)
            content()
        }
    }

    private func field(_ prompt: String, text: Binding<String>, button: String, send: @escaping () -> Void) -> some View {
        HStack(spacing: 8) {
            TextField(prompt, text: text)
                .font(.subheadline)
                .textInputAutocapitalization(.never)
                .submitLabel(.go)
                .onSubmit { if !text.wrappedValue.trimmingCharacters(in: .whitespaces).isEmpty { send() } }
                .padding(.horizontal, 16)
                .frame(minHeight: 46)
                .overlay { Capsule().strokeBorder(Theme.hairline) }
            Button(button, action: send)
                .font(.subheadline.weight(.medium))
                .padding(.horizontal, 18).frame(minHeight: 46)
                .background(Theme.well, in: .capsule)
                .buttonStyle(.remote)
                .disabled(text.wrappedValue.trimmingCharacters(in: .whitespaces).isEmpty)
        }
    }
}
