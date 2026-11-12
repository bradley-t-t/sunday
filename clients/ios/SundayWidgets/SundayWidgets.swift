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
            LinearGradient(colors: [Color(hex: 0x1A1C27), Color(hex: 0x0E1016)], startPoint: .top, endPoint: .bottom)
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

// MARK: Live Activity while the mic is open

struct ListeningLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: ListeningAttributes.self) { context in
            HStack(spacing: 14) {
                OrbBall(mood: context.state.mood, size: 34, glow: false)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Sunday").font(.system(size: 15, weight: .semibold)).foregroundStyle(Palette.text)
                    Text(context.state.line).font(.system(size: 13)).foregroundStyle(Palette.dim)
                }
                Spacer()
                Image(systemName: "mic.fill").foregroundStyle(Palette.amber)
            }
            .padding(16)
            .activityBackgroundTint(Palette.bg)
            .widgetURL(listenURL)
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) { OrbBall(mood: context.state.mood, size: 30, glow: false) }
                DynamicIslandExpandedRegion(.center) { Text(context.state.line).font(.system(size: 15, weight: .medium)) }
                DynamicIslandExpandedRegion(.trailing) { Image(systemName: "mic.fill").foregroundStyle(Palette.amber) }
            } compactLeading: {
                OrbBall(mood: context.state.mood, size: 18, glow: false)
            } compactTrailing: {
                Image(systemName: context.state.mood == .speaking ? "waveform" : "ear").foregroundStyle(context.state.mood.mid)
            } minimal: {
                OrbBall(mood: context.state.mood, size: 18, glow: false)
            }
            .widgetURL(listenURL)
        }
    }
}
