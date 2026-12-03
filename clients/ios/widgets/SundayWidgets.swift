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
    /// A pale pane in light, a dark one in dark (Theme.widgetBackground). In the clear and
    /// tinted Home Screen looks the system takes it away and draws its own glass.
    func sundayBackground() -> some View {
        containerBackground(for: .widget) { Theme.widgetBackground }
    }

    /// No pane, for the Lock Screen.
    func clearBackground() -> some View {
        containerBackground(for: .widget) { Color.clear }
    }

    /// One of the expanded Dynamic Island's two buttons, a full-width half of the row.
    func islandCapsule(fill: Color, ink: Color) -> some View {
        font(.subheadline.weight(.semibold))
            .foregroundStyle(ink)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 9)
            .background(fill, in: .capsule)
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
            WidgetFaceView(face: .circularTalk, status: StatusSnapshot()).clearBackground()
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
        .description("Who needs you, what's running and the next routine, or the last answer.")
        .supportedFamilies([.systemSmall, .systemMedium, .accessoryCircular, .accessoryRectangular, .accessoryInline])
    }
}

struct StatusFace: View {
    @Environment(\.widgetFamily) private var family
    var status: StatusSnapshot
    var body: some View {
        switch family {
        case .systemMedium: WidgetFaceView(face: .medium, status: status).sundayBackground()
        case .accessoryCircular: WidgetFaceView(face: .circularStatus, status: status).clearBackground()
        case .accessoryRectangular: WidgetFaceView(face: .rectangular, status: status).clearBackground()
        case .accessoryInline: WidgetFaceView(face: .inline, status: status).clearBackground()
        default: WidgetFaceView(face: .statusSmall, status: status).sundayBackground()
        }
    }
}

// MARK: Control Center / Action button / Lock Screen control

struct SundayTalkControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: "com.trentontaylor.sunday.talk") {
            // A button has no valueLabel, so the second Text in the title is its subtitle.
            ControlWidgetButton(action: TalkToSundayIntent()) {
                Label {
                    Text("Sunday")
                    Text("Talk")
                } icon: {
                    Image(systemName: "mic.fill")
                }
            }
        }
        .displayName("Talk to Sunday")
        .description("Opens Sunday listening.")
    }
}

// MARK: Live Activity while the mic is open: the sun mark and the voice state's words

struct ListeningLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: ListeningAttributes.self) { context in
            LiveActivityFace(mood: context.state.mood, line: context.state.line, detail: context.state.detail)
                .padding(.horizontal, 16)
                .padding(.vertical, 14)
                .activitySystemActionForegroundColor(.primary)
                .widgetURL(listenURL)
        } dynamicIsland: { context in
            let mood = context.state.mood
            return DynamicIsland {
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 10) {
                        LiveActivityFace(mood: mood, line: "Sunday", detail: context.state.line, showsStop: false, discSize: 40, markSize: 18)
                        if !context.state.said.isEmpty {
                            Text("“\(context.state.said)”")
                                .font(.subheadline)
                                .lineLimit(2)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        HStack(spacing: 8) {
                            Button(intent: StopSundayIntent()) {
                                Label("Stop", systemImage: "stop.fill")
                                    .islandCapsule(fill: .white.opacity(0.18), ink: .white)
                            }
                            .buttonStyle(.plain)
                            Link(destination: listenURL) {
                                Label("Open Sunday", systemImage: "arrow.up.right")
                                    .islandCapsule(fill: .white, ink: .black)
                            }
                        }
                    }
                    .padding(.horizontal, 4)
                }
            } compactLeading: {
                Island.Leading()
            } compactTrailing: {
                Island.Trailing(mood: mood)
            } minimal: {
                Island.Leading()
            }
            .keylineTint(.white)
            .widgetURL(listenURL)
        }
    }
}
