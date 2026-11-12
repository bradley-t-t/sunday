import SwiftUI

/// The widgets' faces, shared so the app's design check can show them too. They only show
/// what the Pi already had on file; nothing here reaches the truck.
enum WidgetFace: String, CaseIterable {
    case talkSmall, statusSmall, medium, circularTalk, circularTruck, rectangular, inline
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
        case .circularTruck: circularTruck
        case .rectangular: rectangular
        case .inline: inline
        }
    }

    static let clock: DateFormatter = { let f = DateFormatter(); f.dateFormat = "h:mm"; return f }()

    static func time(_ d: Date?) -> String { d.map { $0.formatted(date: .omitted, time: .shortened) } ?? "" }

    private var truckWord: String { status.truckState ?? "Unknown" }
    private var truckDetail: String {
        var bits: [String] = []
        if status.truckAt != nil { bits.append(Self.time(status.truckAt)) }
        if let r = status.rangeMiles { bits.append("\(r) mi") }
        return bits.isEmpty ? "no recent reading" : bits.joined(separator: " · ")
    }

    private var talkSmall: some View {
        VStack(alignment: .leading, spacing: 0) {
            ZStack {
                OrbBall(mood: .idle, size: 60)
                Image(systemName: "mic.fill").font(.system(size: 22, weight: .semibold)).foregroundStyle(Palette.ink)
            }
            Spacer()
            Text("Talk to").font(.system(size: 13, weight: .medium)).foregroundStyle(Palette.dim)
            Text("Sunday").font(.system(size: 22, weight: .bold)).tracking(-0.8).foregroundStyle(Palette.text)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var statusSmall: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text("SUNDAY").font(.system(size: 11, weight: .semibold)).tracking(0.7).foregroundStyle(Palette.faint)
                Spacer()
                Circle().fill(status.piOnline ? Palette.green : Palette.red).frame(width: 9, height: 9)
            }
            Text(status.piOnline ? "Online" : "Offline").font(.system(size: 22, weight: .bold)).foregroundStyle(Palette.text)
            Spacer()
            Text("TRUCK · LAST KNOWN").font(.system(size: 10, weight: .semibold)).tracking(0.5).foregroundStyle(Palette.faint)
            Text(truckWord).font(.system(size: 18, weight: .semibold)).foregroundStyle(Palette.text)
            Text(truckDetail).font(.system(size: 12)).foregroundStyle(Palette.dim).lineLimit(1)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var medium: some View {
        HStack(alignment: .top, spacing: 14) {
            VStack(alignment: .leading, spacing: 6) {
                Text("LAST ANSWER" + (status.lastAnswerAt.map { " · " + Self.time($0) } ?? ""))
                    .font(.system(size: 11, weight: .semibold)).tracking(0.7).foregroundStyle(Palette.faint)
                Text(status.lastAnswer ?? "Say “Sunday” and ask anything.")
                    .font(.system(size: 15, weight: .medium)).foregroundStyle(Palette.text).lineLimit(3)
                Spacer(minLength: 0)
                HStack(spacing: 14) {
                    dot(status.piOnline ? Palette.green : Palette.red, status.piOnline ? "Pi online" : "Pi offline")
                    dot(Palette.amber, "Truck " + truckWord.lowercased())
                }
            }
            Spacer(minLength: 0)
            VStack(spacing: 8) {
                ZStack {
                    OrbBall(mood: .idle, size: 64)
                    Image(systemName: "mic.fill").font(.system(size: 22, weight: .semibold)).foregroundStyle(Palette.ink)
                }
                Text("Talk").font(.system(size: 13, weight: .semibold)).foregroundStyle(Palette.text)
            }
            .padding(.top, 8)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func dot(_ c: Color, _ s: String) -> some View {
        HStack(spacing: 6) {
            Circle().fill(c).frame(width: 7, height: 7)
            Text(s).font(.system(size: 12, weight: .medium)).foregroundStyle(Palette.dim).lineLimit(1)
        }
    }

    private var circularTalk: some View {
        ZStack {
            Circle().fill(.white.opacity(0.16))
            Image(systemName: "waveform").font(.system(size: 22, weight: .semibold))
        }
        .widgetAccentableIfAvailable()
    }

    private var circularTruck: some View {
        ZStack {
            Circle().fill(.white.opacity(0.16))
            VStack(spacing: 1) {
                Image(systemName: truckSymbol).font(.system(size: 18, weight: .semibold))
                Text(status.truckAt.map { Self.clock.string(from: $0) } ?? "—")
                    .font(.system(size: 11, weight: .semibold))
            }
        }
    }

    private var truckSymbol: String {
        switch status.truckState {
        case "Locked": return "lock.fill"
        case "Unlocked": return "lock.open.fill"
        case "Running": return "engine.combustion.fill"
        case "Off": return "car.fill"
        default: return "questionmark"
        }
    }

    private var rectangular: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text("Sunday · " + (status.piOnline ? "online" : "offline")).font(.system(size: 14, weight: .semibold))
            Text("Truck " + truckWord.lowercased()).font(.system(size: 14))
            Text(status.truckAt.map { "as of " + Self.time($0) } ?? "no recent reading").font(.system(size: 12)).opacity(0.7)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var inline: some View {
        Label(status.lastAnswerAt.map { "Sunday · " + Self.time($0) } ?? "Sunday", systemImage: "sun.max.fill")
    }
}

extension View {
    @ViewBuilder func widgetAccentableIfAvailable() -> some View { self }
}
