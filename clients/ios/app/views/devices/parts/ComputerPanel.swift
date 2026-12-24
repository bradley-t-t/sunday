import SwiftUI

/// A computer's panel: how it is, its power, its volume, and opening something or putting a message
/// on its screen. Restart and Shut Down ask for a second press.
struct ComputerPanel: View {
    let context: DeviceContext
    let device: Device
    @State private var sure = ""
    @State private var target = ""
    @State private var message = ""
    @State private var level: Double?
    @State private var sentAt = Date.distantPast
    @State private var isSliding = false

    private static let actions: [(action: String, label: String, symbol: String)] = [
        ("wake", "Wake", "sunrise"), ("lock", "Lock", "lock"), ("screen_off", "Screen Off", "display"),
        ("sleep", "Sleep", "moon"), ("restart", "Restart", "arrow.clockwise"), ("shutdown", "Shut Down", "power"),
    ]
    private static let askTwice: Set = ["restart", "shutdown"]
    /// While the volume is dragged, it's sent at most this often.
    private static let slideEvery: TimeInterval = 0.25

    private var status: DeviceStatus? { context.statuses[device.id] }

    private var facts: [(String, String)] {
        guard let s = status, s.ok else { return [] }
        var out: [(String, String)] = []
        if let v = s.frontApp { out.append(("In Front", v)) }
        if let v = s.signedIn { out.append(("Signed In", v ? "Yes" : "No")) }
        if let v = s.locked { out.append(("Locked", v ? "Yes" : "No")) }
        if let v = s.uptime { out.append(("Up", v)) }
        return out
    }

    private var state: String {
        guard let s = status else { return "Asking" }
        if !s.ok { return "Not answering" }
        if !s.isOn { return "Asleep" }
        return s.locked == true ? "Locked" : "Awake"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            card
            controls
        }
        .onChange(of: status?.volume, initial: true) { if !isSliding { level = status?.volume.map(Double.init) } }
        .task(id: sure) {
            guard !sure.isEmpty else { return }
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { sure = "" }
        }
    }

    private var card: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 14) {
                Image(systemName: device.kind == .mac ? "laptopcomputer" : "desktopcomputer")
                    .font(.system(size: 22, weight: .regular))
                    .foregroundStyle(status?.isOn == true ? Theme.onAccent : Theme.quiet)
                    .frame(width: 54, height: 54)
                    .background(status?.isOn == true ? Theme.accent : Theme.well, in: .rect(cornerRadius: 16))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(state).font(.body.weight(.semibold))
                    Text(status?.say ?? "Asking it how it is").font(.footnote).foregroundStyle(Theme.quiet).lineLimit(2)
                }
            }
            if let charge = status?.batteryLevel {
                HStack(spacing: 10) {
                    Image(systemName: status?.charging == true ? "battery.100.bolt" : "battery.50")
                        .font(.footnote).foregroundStyle(Theme.quiet).accessibilityHidden(true)
                    GeometryReader { geo in
                        Capsule().fill(Theme.well)
                            .overlay(alignment: .leading) {
                                // Under a fifth and not charging, the battery needs you: yellow.
                                Capsule().fill(charge <= 20 && status?.charging != true ? Theme.core(.needsYou) ?? .primary : .primary)
                                    .frame(width: geo.size.width * CGFloat(charge) / 100)
                            }
                    }
                    .frame(height: 6)
                    Text("\(charge)%").font(.subheadline.weight(.medium)).monospacedDigit()
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Battery \(charge)%\(status?.charging == true ? ", charging" : "")")
            }
            if !facts.isEmpty {
                Divider().overlay(Theme.hairline)
                LazyVGrid(columns: [GridItem(.flexible(), alignment: .leading), GridItem(.flexible(), alignment: .leading)], spacing: 12) {
                    ForEach(facts, id: \.0) { fact in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(fact.0).font(.caption).foregroundStyle(Theme.quiet)
                            Text(fact.1).font(.subheadline.weight(.medium)).lineLimit(1)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
            }
        }
        .padding(18)
        .background(Theme.panel, in: .rect(cornerRadius: 24))
        .overlay { RoundedRectangle(cornerRadius: 24).strokeBorder(Theme.hairline) }
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 24) {
            section("Power", aside: sure.isEmpty ? nil : "Press again to \(sure == "restart" ? "restart" : "shut down")") {
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: 3), spacing: 8) {
                    ForEach(Self.actions, id: \.action) { a in
                        let isAsking = sure == a.action, hasFailed = context.hasFailed(a.action)
                        RemoteKey(label: isAsking ? "Press again to \(a.label.lowercased())" : a.label, action: { power(a.action) }) { isPressed in
                            VStack(spacing: 6) {
                                Image(systemName: a.symbol).font(.system(size: 18))
                                Text(isAsking ? "Press Again" : a.label).font(.caption.weight(.medium)).lineLimit(1)
                            }
                            .foregroundStyle(isAsking || hasFailed ? Theme.onAccent : Color.primary)
                            .frame(maxWidth: .infinity, minHeight: 70)
                            .background(isAsking || hasFailed ? Theme.trouble : isPressed ? Theme.hairline : Theme.well, in: .rect(cornerRadius: 16))
                        }
                    }
                }
            }

            section("Volume", aside: level.map { status?.muted == true ? "Muted" : "\(Int($0))" }) {
                HStack(spacing: 6) {
                    RoundKey(label: status?.muted == true ? "Unmute" : "Mute", symbol: status?.muted == true ? "speaker.slash.fill" : "speaker.wave.2.fill",
                             size: 40, isLit: status?.muted == true) {
                        context.run("set_volume", on: device.id, ["action": status?.muted == true ? "unmute" : "mute"])
                    }
                    if let level {
                        Slider(value: Binding(get: { level }, set: { slide($0) }), in: 0...100) { editing in
                            isSliding = editing
                            if !editing { send(Int(self.level ?? level)) }
                        }
                        .tint(Theme.accent)
                        .padding(.horizontal, 6)
                        .accessibilityLabel("Volume")
                    } else {
                        Text("Level unknown").font(.footnote).foregroundStyle(Theme.quiet).frame(maxWidth: .infinity)
                    }
                    RoundKey(label: "Volume Down", symbol: "minus", size: 40, repeats: true) { context.run("set_volume", on: device.id, ["action": "down", "amount": 6]) }
                    RoundKey(label: "Volume Up", symbol: "plus", size: 40, repeats: true) { context.run("set_volume", on: device.id, ["action": "up", "amount": 6]) }
                }
                .padding(6)
                .background(Theme.well, in: .capsule)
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
    }

    private func slide(_ to: Double) {
        level = to
        if Date.now.timeIntervalSince(sentAt) >= Self.slideEvery { send(Int(to)) }
    }

    private func send(_ amount: Int) {
        sentAt = .now
        context.run("set_volume", on: device.id, ["action": "set", "amount": amount])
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

    private func section(_ title: String, aside: String? = nil, @ViewBuilder content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(title).font(.footnote.weight(.medium)).foregroundStyle(Theme.quiet).accessibilityAddTraits(.isHeader)
                Spacer()
                if let aside {
                    Text(aside).font(.footnote.weight(.medium))
                        .foregroundStyle(sure.isEmpty ? Color.primary : Theme.trouble).monospacedDigit()
                }
            }
            content()
        }
    }

    private func field(_ prompt: String, text: Binding<String>, button: String, send: @escaping () -> Void) -> some View {
        let isEmpty = text.wrappedValue.trimmingCharacters(in: .whitespaces).isEmpty
        return HStack(spacing: 8) {
            TextField(prompt, text: text)
                .font(.subheadline)
                .textInputAutocapitalization(.never)
                .submitLabel(.go)
                .onSubmit { if !isEmpty { send() } }
                .padding(.horizontal, 16)
                .frame(minHeight: 46)
                .overlay { Capsule().strokeBorder(Theme.hairline) }
            Button(button, action: send)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(Theme.onAccent)
                .padding(.horizontal, 18).frame(minHeight: 46)
                .background(Theme.accent, in: .capsule)
                .opacity(isEmpty ? 0.3 : 1)
                .buttonStyle(.remote)
                .disabled(isEmpty)
        }
    }
}
