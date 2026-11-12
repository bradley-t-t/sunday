import ActivityKit
import AppIntents
import SwiftUI
import WidgetKit

@main
struct SundayWidgetBundle: WidgetBundle {
    var body: some Widget {
        SundayTalkWidget()
        SundayStatusWidget()
        SundayTalkControl()
        ListeningLiveActivity()
    }
}

// MARK: Timeline: the Pi's read-only /car/status, every 15 minutes

struct StatusEntry: TimelineEntry {
    var date: Date
    var status: StatusSnapshot
}

struct StatusProvider: TimelineProvider {
    func placeholder(in context: Context) -> StatusEntry { StatusEntry(date: Date(), status: .sample) }

    func getSnapshot(in context: Context, completion: @escaping (StatusEntry) -> Void) {
        if context.isPreview { return completion(placeholder(in: context)) }
        completion(StatusEntry(date: Date(), status: SharedStore.snapshot ?? .sample))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<StatusEntry>) -> Void) {
        Task {
            let status = await StatusFetch.fetch(timeout: 8)
            let entry = StatusEntry(date: Date(), status: status)
            completion(Timeline(entries: [entry], policy: .after(Date().addingTimeInterval(15 * 60))))
        }
    }
}

private let listenURL = URL(string: "sunday://listen")!

private extension View {
    func sundayBackground() -> some View {
        containerBackground(for: .widget) {
            ZStack {
                Palette.field
                EllipticalGradient(colors: [Color(hex: 0x0F5275, opacity: 0.38), Color(hex: 0x062234, opacity: 0)],
                                   center: UnitPoint(x: 0.5, y: 0.3), startRadiusFraction: 0, endRadiusFraction: 0.7)
            }
        }
    }
}

// MARK: Talk to Sunday (home small, lock-screen circle)

struct SundayTalkWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "SundayTalk", provider: StatusProvider()) { _ in
            TalkFace().widgetURL(listenURL)
        }
        .configurationDisplayName("Talk to Sunday")
        .description("Opens Sunday listening.")
        .supportedFamilies([.systemSmall, .accessoryCircular])
    }
}

struct TalkFace: View {
    @Environment(\.widgetFamily) private var family
    var body: some View {
        switch family {
        case .accessoryCircular:
            WidgetFaceView(face: .circularTalk, status: StatusSnapshot())
                .containerBackground(for: .widget) { Color.clear }
        default:
            WidgetFaceView(face: .talkSmall, status: StatusSnapshot()).sundayBackground()
        }
    }
}

// MARK: Status (home small/medium, lock-screen circle/rectangle/inline)

struct SundayStatusWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "SundayStatus", provider: StatusProvider()) { entry in
            StatusFace(status: entry.status).widgetURL(listenURL)
        }
        .configurationDisplayName("Sunday Status")
        .description("Whether Sunday is up, the truck's last-known state and the last answer. Read only; it never contacts the truck.")
        .supportedFamilies([.systemSmall, .systemMedium, .accessoryCircular, .accessoryRectangular, .accessoryInline])
    }
}

struct StatusFace: View {
    @Environment(\.widgetFamily) private var family
    var status: StatusSnapshot
    var body: some View {
        switch family {
        case .systemMedium: WidgetFaceView(face: .medium, status: status).sundayBackground()
        case .accessoryCircular: WidgetFaceView(face: .circularTruck, status: status).containerBackground(for: .widget) { Color.clear }
        case .accessoryRectangular: WidgetFaceView(face: .rectangular, status: status).containerBackground(for: .widget) { Color.clear }
        case .accessoryInline: WidgetFaceView(face: .inline, status: status).containerBackground(for: .widget) { Color.clear }
        default: WidgetFaceView(face: .statusSmall, status: status).sundayBackground()
        }
    }
}

// MARK: Control Center / Action button / Lock Screen control

struct SundayTalkControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: "com.trentontaylor.sunday.talk") {
            ControlWidgetButton(action: TalkToSundayIntent()) {
                Label("Talk to Sunday", systemImage: "waveform")
            }
        }
        .displayName("Talk to Sunday")
        .description("Opens Sunday listening.")
    }
}

// MARK: Live Activity while the mic is open: the deck's head bar

struct ListeningLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: ListeningAttributes.self) { context in
            LiveActivityFace(mood: context.state.mood, line: context.state.line)
                .padding(.horizontal, 18).padding(.vertical, 16)
                .activityBackgroundTint(Palette.field.opacity(0.92))
                .activitySystemActionForegroundColor(Palette.cyan)
                .widgetURL(listenURL)
        } dynamicIsland: { context in
            let mood = context.state.mood
            let tone = mood.active ? mood.tone : Palette.cyan
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Reactor(mood: mood, mini: true, animated: false).frame(width: 46, height: 46).padding(.leading, 4)
                }
                DynamicIslandExpandedRegion(.center) {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 8) {
                            DeckDot(color: tone, size: 7)
                            DeckLabel(mood.active ? mood.label : "Sunday", color: tone, size: 9.5, spacing: 0.3, glow: true)
                        }
                        Text(context.state.line).font(DeckFont.body(17)).foregroundStyle(Palette.text).lineLimit(2)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    DeckWave(tone: tone, on: mood == .listening || mood == .speaking, count: 36, height: 14, barWidth: 2, animated: false)
                        .padding(.horizontal, 8)
                }
            } compactLeading: {
                Reactor(mood: mood, mini: true, animated: false).frame(width: 22, height: 22)
            } compactTrailing: {
                DeckWave(tone: tone, on: mood == .listening || mood == .speaking, count: 8, height: 16, barWidth: 2.2, animated: false)
                    .frame(width: 36)
            } minimal: {
                Reactor(mood: mood, mini: true, animated: false).frame(width: 22, height: 22)
            }
            .keylineTint(tone)
            .widgetURL(listenURL)
        }
    }
}
