import SwiftUI

/// A TV's remote: power, the d-pad, playback, volume and channel, the buttons its kind has, typing,
/// and its apps and inputs. The remote is the whole screen, sized to the iPhone it's on, with the apps
/// and typing in a bar under it.
struct TVRemoteView: View {
    let context: DeviceContext
    let device: Device
    @State private var isPickingApp = false
    @State private var writing: Writing?
    @State private var text = ""
    @FocusState private var isTyping: Bool
    @Environment(\.accessibilityReduceMotion) private var still

    /// What the bottom bar's field is for.
    private enum Writing { case type, message }

    private typealias Extra = (key: String, label: String, symbol: String)
    /// The buttons a kind of TV has beyond the ones every TV has: beside Home, and beside the rockers.
    private var top: Extra? {
        switch device.kind {
        case .roku: return ("info", "Options", "ellipsis")
        case .webos: return ("menu", "Settings", "gearshape")
        default: return nil
        }
    }
    private var extras: [Extra] {
        switch device.kind {
        case .roku: return [("search", "Search", "magnifyingglass"), ("replay", "Instant Replay", "gobackward")]
        case .webos: return [("inputs", "Inputs", "rectangle.portrait.and.arrow.right"), ("guide", "Guide", "list.bullet.rectangle"),
                             ("captions", "Captions", "captions.bubble")]
        default: return []
        }
    }

    private var status: DeviceStatus? { context.statuses[device.id] }

    var body: some View {
        GeometryReader { geo in
            let w = geo.size.width, h = geo.size.height
            upright(width: min(w - 40, 380), height: h)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        // The keyboard lifts only the bar, over the bottom of the remote, rather than squeezing it.
        .ignoresSafeArea(.keyboard, edges: .bottom)
        .safeAreaInset(edge: .bottom) { bar.padding(.horizontal, 20).background(Theme.ground) }
        .sheet(isPresented: $isPickingApp) {
            NavigationStack {
                ScrollView { appGrid.padding(20) }
                    .navigationTitle("Apps and Inputs")
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { isPickingApp = false } } }
            }
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
        .task(id: device.id) { if context.apps[device.id] == nil { await context.loadApps(device.id) } }
    }

    private func press(_ key: String) { context.press(key, on: device.id) }

    private func key(_ name: String, _ label: String, _ symbol: String, size: CGFloat, repeats: Bool = false) -> some View {
        RoundKey(label: label, symbol: symbol, size: size, hasFailed: context.hasFailed(name), repeats: repeats) { press(name) }
    }

    private func power(size: CGFloat) -> some View {
        let isOn = status?.isOn == true
        return RoundKey(label: isOn ? "Turn Off" : "Turn On", symbol: "power", size: size, isLit: isOn,
                        hasFailed: context.hasFailed("on") || context.hasFailed("off")) {
            context.run("set_power", on: device.id, ["action": isOn ? "off" : "on"])
        }
    }

    // MARK: Layouts

    /// The remote held upright: every key in one column, sized to the height it has.
    private func upright(width: CGFloat, height: CGFloat) -> some View {
        let k = min(60, max(42, min(width * 0.17, height * 0.085)))
        let gap = min(24, max(10, height * 0.024))
        let pad = min(width - 8, max(160, height - k * 5.6 - gap * 5), 300)
        return VStack(spacing: gap) {
            HStack {
                power(size: k)
                Spacer()
                if extras.count > 2 { key(extras[2].key, extras[2].label, extras[2].symbol, size: k); Spacer() }
                key("mute", "Mute", "speaker.slash", size: k)
            }
            HStack {
                key("back", "Back", "arrow.uturn.backward", size: k)
                Spacer()
                key("home", "Home", "house", size: k)
                Spacer()
                if let top { key(top.key, top.label, top.symbol, size: k) } else { Color.clear.frame(width: k, height: k) }
            }
            DPad(size: pad, press: press)
            playback(size: k)
            HStack(alignment: .center) {
                rocker("Volume", "Vol", up: "volumeup", down: "volumedown", size: k)
                Spacer()
                VStack(spacing: gap * 0.8) {
                    ForEach(extras.prefix(2), id: \.key) { key($0.key, $0.label, $0.symbol, size: k) }
                }
                Spacer()
                rocker("Channel", "Ch", up: "channelup", down: "channeldown", size: k)
            }
        }
        .frame(width: width)
    }

    private func playback(size k: CGFloat) -> some View {
        HStack {
            key("rewind", "Rewind", "backward.fill", size: k, repeats: true)
            Spacer()
            // A Roku's play key plays and pauses; the LG has one of each.
            if device.kind == .roku {
                key("play", "Play or Pause", "playpause.fill", size: k)
            } else {
                key("play", "Play", "play.fill", size: k)
                Spacer()
                key("pause", "Pause", "pause.fill", size: k)
            }
            Spacer()
            key("fastforward", "Fast Forward", "forward.fill", size: k, repeats: true)
        }
    }

    /// Two keys stacked in one long pill, the way a remote's volume and channel keys are. Held, they repeat.
    private func rocker(_ label: String, _ short: String, up: String, down: String, size k: CGFloat) -> some View {
        VStack(spacing: 0) {
            rockerKey("\(label) Up", "plus", up, k)
            Text(short.uppercased()).font(.system(size: 10, weight: .semibold)).tracking(0.8)
                .foregroundStyle(Theme.quiet).accessibilityHidden(true)
            rockerKey("\(label) Down", "minus", down, k)
        }
        .background(Theme.well, in: .capsule)
    }

    private func rockerKey(_ label: String, _ symbol: String, _ name: String, _ k: CGFloat) -> some View {
        RemoteKey(label: label, repeats: true, action: { press(name) }) { isPressed in
            Image(systemName: symbol).font(.system(size: k * 0.32, weight: .semibold))
                .foregroundStyle(context.hasFailed(name) ? Theme.trouble : Color.primary)
                .frame(width: k, height: k * 1.12)
                .background(isPressed ? Theme.hairline : .clear, in: .capsule)
        }
    }

    // MARK: Apps and typing

    /// The bar under the remote on an iPhone: the apps, and a field for typing on the TV.
    @ViewBuilder private var bar: some View {
        Group {
            if let writing {
                HStack(spacing: 8) {
                    field(writing)
                    Button { withAnimation(Motion.spring(still)) { self.writing = nil }; isTyping = false } label: {
                        Image(systemName: "xmark").font(.system(size: 14, weight: .semibold))
                            .frame(width: 46, height: 46).background(Theme.well, in: .circle)
                    }
                    .buttonStyle(.remote)
                    .accessibilityLabel("Close")
                }
                .transition(.opacity)
            } else {
                HStack(spacing: 8) {
                    barButton(device.kind == .webos ? "Apps" : "Apps and Inputs", "square.grid.2x2") { isPickingApp = true }
                    barButton("Type", "keyboard") { open(.type) }
                    if device.kind == .webos { barButton("Message", "text.bubble") { open(.message) } }
                }
                .transition(.opacity)
            }
        }
        .frame(height: 52)
        .padding(.bottom, 8)
    }

    private func open(_ what: Writing) {
        withAnimation(Motion.spring(still)) { writing = what }
        isTyping = true
    }

    private func barButton(_ title: String, _ symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, systemImage: symbol)
                .font(.subheadline.weight(.medium))
                .lineLimit(1)
                .frame(maxWidth: .infinity, minHeight: 46)
                .background(Theme.well, in: .capsule)
        }
        .buttonStyle(.remote)
    }

    private func field(_ what: Writing) -> some View {
        let prompt = what == .type ? "Type on the TV" : "Put a message on the TV"
        let isEmpty = text.trimmingCharacters(in: .whitespaces).isEmpty
        let send = {
            guard !isEmpty else { return }
            if what == .type { context.run("type_text", on: device.id, ["text": text]) }
            else { context.run("show_message", on: device.id, ["message": text]) }
            text = ""
        }
        return HStack(spacing: 8) {
            TextField(prompt, text: $text)
                .font(.subheadline)
                .focused($isTyping)
                .submitLabel(.send)
                .onSubmit(send)
                .padding(.horizontal, 16)
                .frame(minHeight: 46)
                .overlay { Capsule().strokeBorder(Theme.hairline) }
            Button(what == .type ? "Send" : "Show", action: send)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(Theme.onAccent)
                .padding(.horizontal, 18).frame(minHeight: 46)
                .background(Theme.accent, in: .capsule)
                .opacity(isEmpty ? 0.3 : 1)
                .buttonStyle(.remote)
                .disabled(isEmpty)
        }
    }

    /// The TV's apps and inputs as tiles, the inputs first, with the one it's on outlined.
    @ViewBuilder private var appGrid: some View {
        let columns = [GridItem(.adaptive(minimum: 140), spacing: 8)]
        VStack(alignment: .leading, spacing: 10) {
            switch context.apps[device.id] {
            case nil:
                LazyVGrid(columns: columns, spacing: 8) {
                    ForEach(0..<6, id: \.self) { _ in RoundedRectangle(cornerRadius: 14).fill(Theme.well).frame(height: 58) }
                }
                .accessibilityLabel("Asking the TV")
            case .failure(let why):
                Text(why.say).font(.subheadline).foregroundStyle(Theme.quiet)
            case .success(let listed):
                LazyVGrid(columns: columns, spacing: 8) {
                    ForEach(listed.filter(\.isInput) + listed.filter { !$0.isInput }) { app in
                        let isCurrent = status?.app == app.name
                        Button {
                            context.run("open", on: device.id, ["target": app.name])
                            isPickingApp = false
                        } label: {
                            VStack(alignment: .leading, spacing: 1) {
                                Text(app.name).font(.subheadline.weight(.medium)).lineLimit(1)
                                Text(isCurrent ? "On now" : app.isInput ? "Input" : "App").font(.caption).foregroundStyle(Theme.quiet)
                            }
                            .frame(maxWidth: .infinity, minHeight: 58, alignment: .leading)
                            .padding(.horizontal, 14)
                            .background(isCurrent ? Theme.well : .clear, in: .rect(cornerRadius: 14))
                            .overlay { RoundedRectangle(cornerRadius: 14).strokeBorder(isCurrent ? Color.primary : Theme.hairline) }
                        }
                        .buttonStyle(.remote)
                        .accessibilityAddTraits(isCurrent ? .isSelected : [])
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The ring of arrows round OK, worked like a remote's touch surface: a finger landing on an arrow
/// presses it at once and keeps pressing while held; one landing on OK presses OK when it lifts, or
/// an arrow each time it swipes far enough that way.
private struct DPad: View {
    let size: CGFloat
    let press: (String) -> Void
    @State private var lit = ""
    @State private var touch: Touch?
    @State private var repeating: Task<Void, Never>?

    private enum Touch { case arrow, center, swiping(from: CGPoint) }

    private static let sides: [(key: String, label: String, symbol: String, at: CGPoint)] = [
        ("up", "Up", "chevron.up", CGPoint(x: 0, y: -1)), ("right", "Right", "chevron.right", CGPoint(x: 1, y: 0)),
        ("down", "Down", "chevron.down", CGPoint(x: 0, y: 1)), ("left", "Left", "chevron.left", CGPoint(x: -1, y: 0)),
    ]
    /// How far a finger travels from OK before it counts as a swipe, and between swipes after that.
    private static let swipe: CGFloat = 28, again: CGFloat = 64

    var body: some View {
        ZStack {
            Circle().fill(Theme.well)
            ForEach(Self.sides, id: \.key) { side in
                Circle()
                    .fill(RadialGradient(colors: [Color.primary.opacity(0.16), .clear], center: .center, startRadius: 0, endRadius: size * 0.3))
                    .frame(width: size * 0.6, height: size * 0.6)
                    .offset(x: side.at.x * size * 0.3, y: side.at.y * size * 0.3)
                    .opacity(lit == side.key ? 1 : 0)
                Image(systemName: side.symbol)
                    .font(.system(size: size * 0.08, weight: .semibold))
                    .foregroundStyle(lit == side.key ? Color.primary : Theme.quiet)
                    .offset(x: side.at.x * size * 0.37, y: side.at.y * size * 0.37)
            }
            Text("OK")
                .font(.system(size: max(15, size * 0.065), weight: .semibold))
                .frame(width: size * 0.4, height: size * 0.4)
                .background(lit == "select" ? Theme.well : Theme.ground, in: .circle)
                .overlay { Circle().strokeBorder(Theme.hairline) }
                .shadow(color: .black.opacity(0.12), radius: 10, y: 4)
                .scaleEffect(lit == "select" ? 0.94 : 1)
        }
        .frame(width: size, height: size)
        .clipShape(.circle)
        .contentShape(.circle)
        .animation(.easeOut(duration: 0.12), value: lit)
        .gesture(DragGesture(minimumDistance: 0, coordinateSpace: .local).onChanged(moved).onEnded(lifted))
        .accessibilityRepresentation {
            HStack {
                ForEach(Self.sides, id: \.key) { side in Button(side.label) { press(side.key) } }
                Button("OK") { press("select") }
            }
        }
    }

    private func direction(_ v: CGPoint) -> String {
        abs(v.x) > abs(v.y) ? (v.x > 0 ? "right" : "left") : (v.y > 0 ? "down" : "up")
    }

    private func moved(_ value: DragGesture.Value) {
        switch touch {
        case nil:
            let from = CGPoint(x: value.startLocation.x - size / 2, y: value.startLocation.y - size / 2)
            guard hypot(from.x, from.y) > size * 0.2 else { touch = .center; lit = "select"; return }
            let key = direction(from)
            touch = .arrow
            lit = key
            press(key)
            repeating = Task { @MainActor in
                try? await Task.sleep(for: .milliseconds(380))
                while !Task.isCancelled {
                    press(key)
                    try? await Task.sleep(for: .milliseconds(130))
                }
            }
        case .center:
            if hypot(value.translation.width, value.translation.height) > Self.swipe {
                swiped(CGPoint(x: value.translation.width, y: value.translation.height), at: value.location)
            }
        case .swiping(let from):
            let moved = CGPoint(x: value.location.x - from.x, y: value.location.y - from.y)
            if hypot(moved.x, moved.y) > Self.again { swiped(moved, at: value.location) }
        case .arrow:
            break
        }
    }

    private func swiped(_ by: CGPoint, at: CGPoint) {
        let key = direction(by)
        touch = .swiping(from: at)
        lit = key
        press(key)
    }

    private func lifted(_ value: DragGesture.Value) {
        if case .center = touch { press("select") }
        repeating?.cancel()
        repeating = nil
        touch = nil
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(140))
            if touch == nil { lit = "" }
        }
    }
}
