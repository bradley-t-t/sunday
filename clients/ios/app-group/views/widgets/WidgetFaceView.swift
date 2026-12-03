import AppIntents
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

    /// The Home Screen's clear and tinted looks draw everything in one color, so the sun's disc
    /// goes translucent there instead of solid ink, or the sun would vanish into it.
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

    private var answer: String { status.lastAnswer ?? "Say “Sunday” and ask anything." }
    private var onlineWord: String { status.piOnline ? "Online" : "Offline" }

    /// The sun disc, translucent in the one-color looks (see oneColor).
    @ViewBuilder private func sunDisc(_ size: CGFloat) -> some View {
        if oneColor {
            ZStack {
                Circle().fill(Color.white.opacity(0.22))
                Image(systemName: "sun.max.fill")
                    .font(.system(size: size * 0.5, weight: .semibold))
                    .foregroundStyle(Color.white)
            }
            .frame(width: size, height: size)
            .accessibilityHidden(true)
        } else {
            SunDisc(size: size)
        }
    }

    private var talkSmall: some View {
        VStack(alignment: .leading, spacing: 0) {
            sunDisc(46)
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

    private var readyWord: String { status.piOnline ? Mood.idle.label : "Offline" }

    /// "Ready" or "Offline" in an outlined capsule, so it reads in every look.
    private var readyPill: some View {
        Text(readyWord)
            .font(.caption2.weight(.semibold))
            .padding(.horizontal, 7)
            .padding(.vertical, 2)
            .overlay { Capsule().strokeBorder(Color.primary.opacity(0.35), lineWidth: 1) }
    }

    private var hasCounts: Bool { status.needsYou + status.working + status.failingRoutines > 0 }

    private var countsLine: String {
        let failing = status.failingRoutines
        return "\(status.working) in progress, \(failing) \(failing == 1 ? "routine" : "routines") failing"
    }

    private var statusSmall: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                sunDisc(32)
                Spacer()
                readyPill
            }
            Spacer(minLength: 6)
            if hasCounts {
                Text("\(status.needsYou) need you")
                    .font(.headline)
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
                Text(countsLine)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
                    .minimumScaleFactor(0.85)
                    .padding(.top, 1)
            } else {
                Text(status.lastAnswerAt.map { "Last answer · " + $0.shortTime } ?? "Sunday")
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                Text(answer)
                    .font(.subheadline.weight(.medium))
                    .lineLimit(4)
                    .minimumScaleFactor(0.9)
                    .padding(.top, 2)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    /// A black-and-white mark for each kind of row, in place of the mockup's colored dots.
    private func rowMark(_ kind: String) -> some View {
        let name: String
        switch kind {
        case "needs": name = "exclamationmark.circle.fill"
        case "working": name = "circle.dotted.circle"
        case "failed": name = "xmark.circle"
        default: name = "clock"
        }
        return Image(systemName: name)
            .font(.caption.weight(.semibold))
            .frame(width: 14)
    }

    private var medium: some View {
        HStack(alignment: .top, spacing: 14) {
            VStack(alignment: .leading, spacing: 0) {
                sunDisc(40)
                Spacer(minLength: 6)
                Text("Sunday").font(.subheadline.weight(.semibold))
                Text(readyWord)
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.secondary)
            }
            .frame(maxHeight: .infinity, alignment: .topLeading)
            VStack(alignment: .leading, spacing: 0) {
                if status.rows.isEmpty {
                    Text(status.lastAnswerAt.map { "Last answer · " + $0.shortTime } ?? "Last answer")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(.secondary)
                    Text(answer)
                        .font(.subheadline.weight(.medium))
                        .lineLimit(3)
                        .padding(.top, 2)
                } else {
                    ForEach(Array(status.rows.prefix(4).enumerated()), id: \.offset) { _, row in
                        HStack(spacing: 6) {
                            rowMark(row.kind)
                            Text(row.title)
                                .font(.caption.weight(.medium))
                                .lineLimit(1)
                            Spacer(minLength: 4)
                            Text(row.side)
                                .font(.caption2.weight(row.kind == "failed" ? .bold : .regular))
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                        }
                        .frame(maxHeight: .infinity)
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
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

    @ViewBuilder private var circularStatus: some View {
        if status.needsYou > 0 {
            ZStack {
                accessoryBackground
                VStack(spacing: 0) {
                    Text("\(status.needsYou)").font(.system(size: 20, weight: .bold))
                    Text("need you").font(.system(size: 9, weight: .semibold))
                }
            }
            .accessibilityLabel("\(status.needsYou) need you")
        } else {
            ZStack {
                accessoryBackground
                VStack(spacing: 1) {
                    Image(systemName: "sun.max.fill").font(.system(size: 18, weight: .semibold))
                    Text(status.piOnline ? "On" : "Off").font(.system(size: 11, weight: .semibold))
                }
            }
            .accessibilityLabel("Sunday is \(onlineWord.lowercased())")
        }
    }

    @ViewBuilder private var rectangular: some View {
        if status.needsYou == 0 && status.nextRoutine.isEmpty {
            VStack(alignment: .leading, spacing: 1) {
                Label("Sunday · \(onlineWord)", systemImage: "sun.max.fill")
                    .font(.headline)
                    .lineLimit(1)
                Text(answer)
                    .font(.subheadline)
                    .lineLimit(2)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            VStack(alignment: .leading, spacing: 1) {
                Label("Sunday", systemImage: "sun.max.fill")
                    .font(.headline)
                    .lineLimit(1)
                Text("\(status.needsYou) need you")
                    .font(.subheadline.weight(.semibold))
                    .lineLimit(1)
                if !status.nextRoutine.isEmpty {
                    Text("Next: \(status.nextRoutine)")
                        .font(.subheadline)
                        .lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var inline: some View {
        Label(status.lastAnswerAt.map { "Sunday · " + $0.shortTime } ?? "Sunday · \(onlineWord)", systemImage: "sun.max.fill")
    }
}

/// The Live Activity while the mic is open, on the Lock Screen and in the expanded Dynamic
/// Island: the sun mark, what the voice is doing in its words with a detail under it, and its
/// mark, or a Stop button while it speaks.
struct LiveActivityFace: View {
    var mood: Mood
    var line: String
    var detail: String = ""
    /// Off in the expanded Dynamic Island, which has its own Stop button in the row below.
    var showsStop: Bool = true
    var discSize: CGFloat = 44
    var markSize: CGFloat = 20

    var body: some View {
        HStack(spacing: 12) {
            SunDisc(size: discSize)
            VStack(alignment: .leading, spacing: 1) {
                Text(line)
                    .font(.headline)
                    .foregroundStyle(mood.active ? mood.color : Color.primary)
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
                if !detail.isEmpty {
                    Text(detail)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }
            Spacer(minLength: 8)
            if mood == .speaking && showsStop {
                Button(intent: StopSundayIntent()) {
                    Text("Stop")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(Theme.onAccent)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 7)
                        .background(Theme.accent, in: .capsule)
                }
                .buttonStyle(.plain)
            } else {
                VoiceMark(mood: mood, size: markSize)
            }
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

/// The compact Dynamic Island's pieces, shared with the design check. The island is always
/// black, so the sun and the bars are white.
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
}
