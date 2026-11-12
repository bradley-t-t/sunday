import SwiftUI

/// The widgets' faces, shared so the app's design check can show them too. They only show
/// what the Pi already had on file; nothing here reaches the truck. Drawn like the deck: the
/// small reactor, Orbitron labels, Rajdhani words and mono times.
enum WidgetFace: String, CaseIterable {
    case talkSmall, statusSmall, medium, circularTalk, circularStatus, rectangular, inline
}

struct WidgetFaceView: View {
    var face: WidgetFace
    var status: StatusSnapshot

    var body: some View {
        switch face {
        case .talkSmall: talkSmall
        case .statusSmall: statusSmall
        case .medium: medium
        case .circularTalk: circularTalk
        case .circularStatus: circularStatus
        case .rectangular: rectangular
        case .inline: inline
        }
    }

    static let clock: DateFormatter = { let f = DateFormatter(); f.dateFormat = "h:mm"; return f }()

    static func time(_ d: Date?) -> String { d.map { $0.formatted(date: .omitted, time: .shortened) } ?? "" }

    private func halo(_ size: CGFloat, _ c: Color = Palette.cyan) -> some View {
        Circle().fill(RadialGradient(colors: [c.opacity(0.2), c.opacity(0)], center: .center, startRadius: 0, endRadius: size / 2))
            .frame(width: size, height: size)
    }

    private var talkSmall: some View {
        VStack(spacing: 0) {
            ZStack {
                halo(110)
                Reactor(mood: .idle, mini: true, animated: false).frame(width: 78, height: 78)
            }
            .frame(height: 88)
            Spacer(minLength: 6)
            Text("SUNDAY").font(DeckFont.display(14, .bold)).tracking(14 * 0.24).foregroundStyle(Palette.text)
                .shadow(color: Palette.cyan.opacity(0.6), radius: 6)
            DeckLabel("Tap to talk", color: Palette.cyan, size: 7.5, spacing: 0.24).padding(.top, 6)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .overlay(DeckCorners(opacity: 0.5, length: 14, ticks: false).padding(-6))
    }

    private var statusSmall: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                DeckLabel("Sunday", color: Palette.faint, size: 8)
                Spacer()
                DeckDot(color: status.piOnline ? Palette.mint : Palette.red, size: 7)
            }
            Text(status.piOnline ? "ONLINE" : "OFFLINE").font(DeckFont.display(17, .bold)).tracking(1).foregroundStyle(Palette.text)
                .padding(.top, 6)
            Rectangle().fill(Palette.hair).frame(height: 1).padding(.vertical, 12)
            DeckLabel(status.lastAnswerAt.map { "Last answer · " + Self.time($0) } ?? "Last answer", color: Palette.faint, size: 7, spacing: 0.2)
            Text(status.lastAnswer ?? "Say “Sunday” and ask anything.").font(DeckFont.body(15)).foregroundStyle(Palette.text)
                .lineLimit(3).minimumScaleFactor(0.85).padding(.top, 4)
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var medium: some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 8) {
                    DeckDot(color: Palette.mint, size: 7)
                    DeckLabel("Last answer", color: Palette.mint, size: 8.5, spacing: 0.26, glow: true)
                    if let at = status.lastAnswerAt { Text(Self.time(at)).font(DeckFont.mono(10.5)).foregroundStyle(Palette.faint) }
                }
                Text(status.lastAnswer ?? "Say “Sunday” and ask anything.")
                    .font(DeckFont.body(18)).foregroundStyle(Palette.text).lineLimit(3)
                    .padding(.top, 8)
                Spacer(minLength: 0)
                HStack(spacing: 14) {
                    dot(status.piOnline ? Palette.mint : Palette.red, status.piOnline ? "Pi online" : "Pi offline")
                }
            }
            Spacer(minLength: 0)
            VStack(spacing: 6) {
                ZStack {
                    halo(110)
                    Reactor(mood: .idle, mini: true, animated: false).frame(width: 78, height: 78)
                }
                .frame(width: 90, height: 90)
                DeckLabel("Talk", color: Palette.cyan, size: 8.5, spacing: 0.26)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func dot(_ c: Color, _ s: String) -> some View {
        HStack(spacing: 6) {
            DeckDot(color: c, size: 6)
            Text(s).font(DeckFont.mono(10.5)).foregroundStyle(Palette.dim).lineLimit(1)
        }
    }

    private var circularTalk: some View {
        ZStack {
            Circle().fill(.white.opacity(0.16))
            Reactor(mood: .idle, mini: true, animated: false, tint: .white).padding(10)
        }
        .widgetAccentableIfAvailable()
    }

    private var circularStatus: some View {
        ZStack {
            Circle().fill(.white.opacity(0.16))
            Circle().stroke(.white.opacity(status.piOnline ? 0.85 : 0.3), lineWidth: 2).padding(1)
            Reactor(mood: .idle, mini: true, animated: false, tint: .white).padding(12)
        }
        .widgetAccentableIfAvailable()
    }

    private var rectangular: some View {
        VStack(alignment: .leading, spacing: 2) {
            DeckLabel("Sunday · " + (status.piOnline ? "online" : "offline"), color: .white, size: 7.5, spacing: 0.2)
            Text(status.lastAnswer ?? "Say “Sunday” and ask anything.").font(DeckFont.body(15, .bold)).lineLimit(2)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var inline: some View {
        Label(status.lastAnswerAt.map { "SUNDAY · " + Self.time($0) } ?? "SUNDAY", systemImage: "circle.circle")
    }
}

/// The Live Activity's face: the deck's head bar, the small reactor and what is happening.
struct LiveActivityFace: View {
    var mood: Mood
    var line: String

    var body: some View {
        HStack(spacing: 14) {
            ZStack {
                Circle().fill(RadialGradient(colors: [mood.reactor.opacity(0.18), mood.reactor.opacity(0)], center: .center, startRadius: 0, endRadius: 34))
                    .frame(width: 68, height: 68)
                Reactor(mood: mood, mini: true, animated: false).frame(width: 50, height: 50)
            }
            .frame(width: 52, height: 52)
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    DeckDot(color: mood.active ? mood.tone : Palette.cyan, size: 7)
                    DeckLabel(mood.active ? mood.label : "Sunday", color: mood.active ? mood.tone : Palette.cyan, size: 9.5, spacing: 0.3, glow: true)
                }
                Text(line).font(DeckFont.body(18)).foregroundStyle(Palette.text).lineLimit(1)
                DeckWave(tone: mood.active ? mood.tone : Palette.cyan, on: mood == .listening || mood == .speaking,
                         count: 28, height: 14, barWidth: 2, animated: false)
                    .frame(width: 150)
            }
            Spacer(minLength: 0)
        }
    }
}

extension View {
    @ViewBuilder func widgetAccentableIfAvailable() -> some View { self }
}
