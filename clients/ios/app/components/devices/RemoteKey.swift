import SwiftUI

/// One button on a remote. It acts the moment a finger lands rather than when it lifts, the way a
/// remote's buttons do, and one that repeats keeps pressing while it's held. VoiceOver and a keyboard
/// press it the usual way.
struct RemoteKey<Face: View>: View {
    let label: String
    var repeats = false
    let action: () -> Void
    @ViewBuilder let face: (_ isPressed: Bool) -> Face
    @State private var latch = Latch()

    /// A held key starts repeating after this long, then repeats this often.
    private static var holdTime: Duration { .milliseconds(380) }
    private static var repeatTime: Duration { .milliseconds(130) }

    /// Whether the press already acted on touch-down, so the button's own action on lift doesn't
    /// act twice. A class, so setting it doesn't redraw.
    final class Latch { var fired = false; var repeating: Task<Void, Never>? }

    var body: some View {
        Button {
            if latch.fired { latch.fired = false } else { action() }
        } label: {
            EmptyView()
        }
        .buttonStyle(RemoteKeyStyle(face: face) { isDown in
            if isDown {
                latch.fired = true
                action()
                guard repeats else { return }
                latch.repeating = Task { @MainActor in
                    try? await Task.sleep(for: Self.holdTime)
                    while !Task.isCancelled {
                        action()
                        try? await Task.sleep(for: Self.repeatTime)
                    }
                }
            } else {
                latch.repeating?.cancel()
                latch.repeating = nil
            }
        })
        .accessibilityLabel(label)
    }
}

/// A remote key's look: it sinks a little while pressed, and tells the key when it goes down and up.
private struct RemoteKeyStyle<Face: View>: ButtonStyle {
    let face: (Bool) -> Face
    let changed: (Bool) -> Void

    func makeBody(configuration: Configuration) -> some View {
        face(configuration.isPressed)
            .contentShape(.rect)
            .scaleEffect(configuration.isPressed ? 0.93 : 1)
            .animation(.easeOut(duration: configuration.isPressed ? 0.06 : 0.16), value: configuration.isPressed)
            .onChange(of: configuration.isPressed) { _, isDown in changed(isDown) }
    }
}

/// The round key most of a remote is made of. Lit is the ink filled in, for a TV that's on; a key
/// whose press failed flashes trouble red.
struct RoundKey: View {
    let label: String
    let symbol: String
    var size: CGFloat = 56
    var isLit = false
    var hasFailed = false
    var repeats = false
    let action: () -> Void

    var body: some View {
        RemoteKey(label: label, repeats: repeats, action: action) { isPressed in
            Image(systemName: symbol)
                .font(.system(size: size * 0.32, weight: .medium))
                .foregroundStyle(isLit || hasFailed ? Theme.onAccent : Color.primary)
                .frame(width: size, height: size)
                .background(hasFailed ? Theme.trouble : isLit ? Theme.accent : isPressed ? Theme.hairline : Theme.well, in: .circle)
                .animation(.easeOut(duration: 0.3), value: hasFailed)
        }
    }
}

/// A press that only dims, for a text button such as Send or a tile.
struct RemoteButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.96 : 1)
            .opacity(configuration.isPressed ? 0.65 : 1)
            .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
    }
}

extension ButtonStyle where Self == RemoteButtonStyle {
    static var remote: RemoteButtonStyle { RemoteButtonStyle() }
}
