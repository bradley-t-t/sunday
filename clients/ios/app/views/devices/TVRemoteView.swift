import SwiftUI

/// A TV's remote: power, the d-pad, playback, volume and channel, the buttons its kind has, typing,
/// and its apps and inputs.
struct TVRemoteView: View {
    let context: DeviceContext
    let device: Device
    @State private var text = ""
    @State private var message = ""
    @FocusState private var typing: Bool

    private typealias Extra = (key: String, label: String, symbol: String)
    /// The buttons a kind of TV has beyond the ones every TV has.
    private var extras: [Extra] {
        switch device.kind {
        case .roku: return [("search", "Search", "magnifyingglass"), ("replay", "Instant Replay", "gobackward"), ("info", "Options", "asterisk")]
        case .webos: return [("inputs", "Inputs", "rectangle.portrait.and.arrow.right"), ("menu", "Settings", "gearshape"),
                             ("guide", "Guide", "list.bullet.rectangle"), ("captions", "Captions", "captions.bubble")]
        default: return []
        }
    }

    private var status: DeviceStatus? { context.statuses[device.id] }

    var body: some View {
        VStack(spacing: 26) {
            HStack(alignment: .center, spacing: 16) {
                Text(status?.say ?? "Asking it how it is")
                    .font(.subheadline).foregroundStyle(Theme.quiet)
                    .frame(maxWidth: .infinity, alignment: .leading)
                RemoteButton(label: status?.isOn == true ? "Turn Off" : "Turn On", symbol: "power", isLit: status?.isOn == true) {
                    context.run("set_power", on: device.id, ["action": status?.isOn == true ? "off" : "on"])
                }
            }
            .padding(.top, 8)

            HStack(spacing: 18) {
                key("back", "Back", "arrow.uturn.backward")
                key("home", "Home", "house")
                key("mute", "Mute", "speaker.slash")
            }

            pad

            HStack(spacing: 18) {
                key("rewind", "Rewind", "backward.fill")
                // A Roku's play key plays and pauses; the LG has one of each.
                key("play", device.kind == .roku ? "Play or Pause" : "Play", device.kind == .roku ? "playpause.fill" : "play.fill")
                if device.kind != .roku { key("pause", "Pause", "pause.fill") }
                key("fastforward", "Fast Forward", "forward.fill")
            }

            HStack(spacing: 28) {
                rocker("Volume", up: "volumeup", down: "volumedown")
                rocker("Channel", up: "channelup", down: "channeldown")
            }

            if !extras.isEmpty {
                HStack(spacing: 18) { ForEach(extras, id: \.key) { key($0.key, $0.label, $0.symbol) } }
            }

            field("Type on the TV", text: $text, button: "Send") {
                context.run("type_text", on: device.id, ["text": text]); text = ""
            }
            if device.kind == .webos {
                field("Put a message on the TV", text: $message, button: "Show") {
                    context.run("show_message", on: device.id, ["message": message]); message = ""
                }
            }

            apps
        }
        .frame(maxWidth: 420)
        .frame(maxWidth: .infinity)
        .task(id: device.id) { if context.apps[device.id] == nil { await context.loadApps(device.id) } }
    }

    private func key(_ name: String, _ label: String, _ symbol: String) -> some View {
        RemoteButton(label: label, symbol: symbol) { context.press(name, on: device.id) }
    }

    private var pad: some View {
        ZStack {
            Circle().fill(Theme.well)
            VStack {
                padKey("up", "Up", "chevron.up")
                Spacer()
                padKey("down", "Down", "chevron.down")
            }
            HStack {
                padKey("left", "Left", "chevron.left")
                Spacer()
                padKey("right", "Right", "chevron.right")
            }
            Button { context.press("select", on: device.id) } label: {
                Text("OK").font(.headline)
                    .frame(width: 92, height: 92)
                    .background(Theme.ground, in: .circle)
                    .overlay { Circle().strokeBorder(Theme.hairline) }
            }
            .buttonStyle(.remote)
            .accessibilityLabel("OK")
        }
        .frame(width: 240, height: 240)
    }

    private func padKey(_ name: String, _ label: String, _ symbol: String) -> some View {
        Button { context.press(name, on: device.id) } label: {
            Image(systemName: symbol).font(.system(size: 20, weight: .semibold))
                .frame(width: 74, height: 74).contentShape(.rect)
        }
        .buttonStyle(.remote)
        .accessibilityLabel(label)
    }

    private func rocker(_ label: String, up: String, down: String) -> some View {
        VStack(spacing: 0) {
            padKey(up, "\(label) Up", "plus")
            Text(label).font(.caption).foregroundStyle(Theme.quiet).accessibilityHidden(true)
            padKey(down, "\(label) Down", "minus")
        }
        .frame(width: 74)
        .background(Theme.well, in: .capsule)
    }

    private func field(_ prompt: String, text: Binding<String>, button: String, send: @escaping () -> Void) -> some View {
        HStack(spacing: 8) {
            TextField(prompt, text: text)
                .font(.subheadline)
                .focused($typing)
                .submitLabel(.send)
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

    @ViewBuilder private var apps: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Apps and Inputs").font(.footnote.weight(.medium)).foregroundStyle(Theme.quiet)
            switch context.apps[device.id] {
            case nil:
                Text("Asking the TV").font(.subheadline).foregroundStyle(Theme.quiet)
            case .failure(let why):
                Text(why.say).font(.subheadline).foregroundStyle(Theme.quiet)
            case .success(let listed):
                FlowLayout(spacing: 8) {
                    ForEach(listed.filter(\.isInput) + listed.filter { !$0.isInput }) { app in
                        Button { context.run("open", on: device.id, ["target": app.name]) } label: {
                            Text(app.name).font(.subheadline).lineLimit(1)
                                .padding(.horizontal, 14).padding(.vertical, 8)
                                .overlay { Capsule().strokeBorder(status?.app == app.name ? Color.primary : Theme.hairline) }
                        }
                        .buttonStyle(.remote)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// One round button on a remote. Lit is the ink filled in, for a TV that's on.
struct RemoteButton: View {
    let label: String
    let symbol: String
    var isLit = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 18, weight: .medium))
                .foregroundStyle(isLit ? Theme.onAccent : Color.primary)
                .frame(width: 56, height: 56)
                .background(isLit ? Theme.accent : Theme.well, in: .circle)
        }
        .buttonStyle(.remote)
        .accessibilityLabel(label)
    }
}

/// A remote's press: it sinks a little and dims.
struct RemoteButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.94 : 1)
            .opacity(configuration.isPressed ? 0.6 : 1)
            .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
    }
}

extension ButtonStyle where Self == RemoteButtonStyle {
    static var remote: RemoteButtonStyle { RemoteButtonStyle() }
}

/// Chips that wrap onto as many lines as they need.
struct FlowLayout: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, line: CGFloat = 0, widest: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > 0, x + size.width > width { x = 0; y += line + spacing; line = 0 }
            x += size.width + spacing
            line = max(line, size.height)
            widest = max(widest, x - spacing)
        }
        return CGSize(width: min(widest, width), height: y + line)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, line: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > bounds.minX, x + size.width > bounds.maxX { x = bounds.minX; y += line + spacing; line = 0 }
            view.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            line = max(line, size.height)
        }
    }
}
