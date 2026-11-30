import SwiftUI
#if !SUNDAY_APP
import WidgetKit
#endif

/// The widgets' faces, shared so the app's design check can show them too. They only show what
/// the Pi already had on file; nothing here reaches the truck. System fonts, black and white
/// only: the sun mark and the mic in ink on a pale pane in light, white on a dark one in dark.
enum WidgetFace: String, CaseIterable {
    case talkSmall, statusSmall, medium, circularTalk, circularStatus, rectangular, inline
}

struct WidgetFaceView: View {
    var face: WidgetFace
    var status: StatusSnapshot
    #if !SUNDAY_APP
    @Environment(\.widgetRenderingMode) private var renderingMode
    #endif

    /// The Home Screen's clear and tinted looks draw everything in one color, so the mic's disc
    /// goes translucent there instead of solid ink, or the mic would vanish into it.
    private var oneColor: Bool {
        #if SUNDAY_APP
        false
        #else
        renderingMode != .fullColor
        #endif
    }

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

    static func time(_ d: Date?) -> String { d.map { $0.formatted(date: .omitted, time: .shortened) } ?? "" }

    private var answer: String { status.lastAnswer ?? "Say “Sunday” and ask anything." }
    private var onlineWord: String { status.piOnline ? "Online" : "Offline" }

    private var statusDot: some View {
        HStack(spacing: 4) {
            StatusDot(up: status.piOnline, size: 7)
            Text(onlineWord).font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
        }
    }

    private func micDisc(_ size: CGFloat) -> some View {
        ZStack {
            Circle().fill(oneColor ? Color.white.opacity(0.22) : Theme.accent)
            Image(systemName: "mic.fill")
                .font(.system(size: size * 0.42, weight: .semibold))
                .foregroundStyle(oneColor ? Color.white : Theme.onAccent)
        }
        .frame(width: size, height: size)
    }

    private var talkSmall: some View {
        VStack(alignment: .leading, spacing: 0) {
            micDisc(46)
            Spacer(minLength: 8)
            Text("Talk to Sunday")
                .font(.headline)
                .lineLimit(2)
                .minimumScaleFactor(0.85)
            Text("Tap to ask anything")
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .minimumScaleFactor(0.85)
                .padding(.top, 1)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }

    private var statusSmall: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Image(systemName: "sun.max.fill")
                    .font(.title3)
                    .foregroundStyle(Theme.accent)
                Spacer()
                statusDot
            }
            Spacer(minLength: 6)
            Text(status.lastAnswerAt.map { "Last answer · " + Self.time($0) } ?? "Sunday")
                .font(.caption2.weight(.medium))
                .foregroundStyle(.secondary)
                .lineLimit(1)
            Text(answer)
                .font(.subheadline.weight(.medium))
                .lineLimit(4)
                .minimumScaleFactor(0.9)
                .padding(.top, 2)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var medium: some View {
        HStack(alignment: .center, spacing: 14) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 6) {
                    Image(systemName: "sun.max.fill").foregroundStyle(Theme.accent)
                    Text("Sunday").font(.subheadline.weight(.semibold))
                    statusDot.padding(.leading, 4)
                }
                Spacer(minLength: 6)
                Text(status.lastAnswerAt.map { "Last answer · " + Self.time($0) } ?? "Last answer")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.secondary)
                Text(answer)
                    .font(.subheadline.weight(.medium))
                    .lineLimit(3)
                    .padding(.top, 2)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            VStack(spacing: 6) {
                micDisc(54)
                Text("Talk").font(.caption.weight(.semibold))
            }
        }
    }

    @ViewBuilder private var accessoryBackground: some View {
        #if SUNDAY_APP
        Circle().fill(.white.opacity(0.18))
        #else
        AccessoryWidgetBackground()
        #endif
    }

    private var circularTalk: some View {
        ZStack {
            accessoryBackground
            Image(systemName: "mic.fill").font(.system(size: 22, weight: .semibold))
        }
        .accessibilityLabel("Talk to Sunday")
    }

    private var circularStatus: some View {
        ZStack {
            accessoryBackground
            VStack(spacing: 1) {
                Image(systemName: "sun.max.fill").font(.system(size: 18, weight: .semibold))
                Text(status.piOnline ? "On" : "Off").font(.system(size: 11, weight: .semibold))
            }
        }
        .accessibilityLabel("Sunday is \(onlineWord.lowercased())")
    }

    private var rectangular: some View {
        VStack(alignment: .leading, spacing: 1) {
            Label("Sunday · \(onlineWord)", systemImage: "sun.max.fill")
                .font(.headline)
                .lineLimit(1)
            Text(answer)
                .font(.subheadline)
                .lineLimit(2)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var inline: some View {
        Label(status.lastAnswerAt.map { "Sunday · " + Self.time($0) } ?? "Sunday · \(onlineWord)", systemImage: "sun.max.fill")
    }
}

/// The Live Activity on the Lock Screen while the mic is open: the sun mark, what the voice is
/// doing in its words, and its mark.
struct LiveActivityFace: View {
    var mood: Mood
    var line: String

    var body: some View {
        HStack(spacing: 12) {
            SunDisc(size: 44)
            VStack(alignment: .leading, spacing: 1) {
                Text("Sunday")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                Text(line)
                    .font(.headline)
                    .foregroundStyle(mood.active ? mood.color : Color.primary)
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
            }
            Spacer(minLength: 8)
            VoiceMark(mood: mood == .off ? .idle : mood, level: 0.7, still: true, size: 20)
        }
    }
}

/// The sun mark, white on a black disc with a fine glass rim, the way the app icon draws it.
struct SunDisc: View {
    var size: CGFloat
    var body: some View {
        ZStack {
            Circle().fill(LinearGradient(colors: [Theme.iconTop, Theme.iconBottom], startPoint: .top, endPoint: .bottom))
            Circle().strokeBorder(LinearGradient(colors: [.white.opacity(0.5), .white.opacity(0.08)],
                                                 startPoint: .top, endPoint: .bottom), lineWidth: 1)
            Image(systemName: "sun.max.fill")
                .font(.system(size: size * 0.5, weight: .semibold))
                .foregroundStyle(.white)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The Dynamic Island's pieces, shared with the design check. The island is always black, so
/// the sun and the bars are white.
enum Island {
    struct Leading: View {
        var body: some View {
            Image(systemName: "sun.max.fill")
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(.white)
        }
    }

    struct Trailing: View {
        var mood: Mood
        var body: some View {
            switch mood {
            case .listening, .speaking: LevelBars(level: 0.7, color: .white, height: 14)
            case .thinking: Image(systemName: "ellipsis").font(.system(size: 14, weight: .bold)).foregroundStyle(.secondary)
            default: Image(systemName: "ear").font(.system(size: 14, weight: .semibold)).foregroundStyle(.secondary)
            }
        }
    }

    struct Expanded: View {
        var mood: Mood
        var line: String
        var body: some View {
            HStack(spacing: 12) {
                SunDisc(size: 40)
                VStack(alignment: .leading, spacing: 1) {
                    Text("Sunday").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                    Text(line)
                        .font(.headline)
                        .foregroundStyle(mood.active ? mood.color : Color.primary)
                        .lineLimit(1)
                        .minimumScaleFactor(0.85)
                }
                Spacer(minLength: 8)
                VoiceMark(mood: mood == .off ? .idle : mood, level: 0.7, still: true, size: 18)
            }
        }
    }
}
