#if DEBUG
import SwiftUI

/// The design check: `-demo <state>` shows a screen with sample data, no mic and no network.
/// States: chat, chat-empty, chat-listening, chat-thinking, chat-speaking, chat-trouble, truck,
/// truck-running, truck-done, routine-runs, followup, routines, routine-detail and widgets.
/// `-bottom` starts the long screens scrolled to the end.
enum DemoLaunch {
    static var name: String?
    static var bottom = false
}

struct DemoRoot: View {
    var name: String

    var body: some View {
        if name == "widgets" {
            WidgetGallery()
        } else {
            ContentView()
        }
    }
}

extension View {
    /// Starts a long screen scrolled to the end when the demo was launched with `-bottom`.
    @ViewBuilder func demoBottom() -> some View {
        if DemoLaunch.bottom { defaultScrollAnchor(.bottom) } else { self }
    }
}

private extension Date {
    /// `days` from today at `hour`:`minute`.
    static func demo(_ days: Int, _ hour: Int, _ minute: Int) -> Date {
        let cal = Calendar.current
        return cal.date(bySettingHour: hour, minute: minute, second: 0, of: cal.date(byAdding: .day, value: days, to: Date())!)!
    }

    /// The start of the day `days` from today.
    static func demoDay(_ days: Int) -> Date {
        Calendar.current.startOfDay(for: Calendar.current.date(byAdding: .day, value: days, to: Date())!)
    }
}

// MARK: Sample data

extension SundayContext {
    /// Puts the sample data for `-demo <name>` in place: no mic, nothing sent anywhere.
    func setUpDemo(_ name: String, pi: PiContext) {
        demo = true
        status = .sample
        pi.demo = true
        pi.routine = .sample
        pi.routines = .sample
        let at = Date.demo
        var followUp = Exchange(asked: "Why does Garden Club keep timing out?", when: at(-1, 16, 12), status: .done,
                                said: "Found it: the Garden Club server's firewall drops ssh after the nightly backup starts. "
                                    + "I moved the backup to 2 AM, and ssh answers again.")
        followUp.followUp = 41
        var calendarFollowUp = Exchange(asked: "When's the James Scott follow-up?", when: at(0, 7, 58), status: .done,
                                        said: "It's tomorrow at 10 AM. I put it on your Work calendar with his number in the notes.")
        calendarFollowUp.followUp = 42
        history = [
            Exchange(asked: "Text Cody I’m running late", when: at(-1, 15, 40), status: .done, said: "Sent to Cody South."),
            followUp,
            calendarFollowUp,
            Exchange(asked: "What’s the weather tomorrow?", when: at(0, 12, 30), status: .done, note: "Stopped"),
            Exchange(asked: "Is the truck locked?", when: Date().addingTimeInterval(-600), status: .done,
                     said: "Locked at 7:40 PM, from your last command."),
        ]
        voice.demo(.waiting, heard: "")
        if name == "chat" || name.hasPrefix("chat-") { tab = .chat }
        switch name {
        case "chat-empty":
            history = []
        case "chat-listening":
            voice.demo(.hearing, heard: "What’s on my calendar tomorrow")
        case "chat-thinking":
            history.append(Exchange(asked: "What’s on my calendar tomorrow?", when: Date(), status: .waiting))
            voice.demo(.busy, heard: "")
            busy = true
        case "chat-speaking":
            history.append(Exchange(asked: "What’s on my calendar tomorrow?", when: Date(), status: .speaking,
                                    said: "Tomorrow you have a 10 AM call with Cody South, then the James Scott follow-up at 2. "
                                        + "Nothing after 4, and it should stay dry until evening."))
            voice.demo(.busy, heard: "")
            speaking = true
        case "chat-trouble":
            error = "The Core refused the key."
        case "truck", "truck-running", "routine-runs":
            tab = .truck
        case "truck-done":
            tab = .truck
            pi.truckResult = (true, "The truck is locked.")
        case "followup":
            tab = .chat
        case "routines", "routine-detail":
            tab = .routines
        default:
            break
        }
    }
}

extension TruckAction {
    /// What the Pi would answer, for a button pressed in the demo.
    var demoReply: String {
        switch self {
        case .start: return "The truck is running. It shuts off in 15 minutes unless you drive it."
        case .stop: return "The truck is off."
        case .lock: return "The truck is locked."
        case .unlock: return "The truck is unlocked."
        case .horn: return "Horn and lights sent."
        case .status: return "The truck is locked and off, with about 290 miles of range."
        }
    }
}

extension RoutineStatus {
    static var sample: RoutineStatus {
        let at = Date.demo, day = Date.demoDay
        return RoutineStatus(
            slots: [
                .init(slot: "morning", title: "Weekday mornings", detail: "6:25 AM, Monday to Friday, when the truck is parked at home",
                      next: at(3, 6, 25)),
                .init(slot: "evening", title: "Evenings", detail: "4:55 PM every day, when the truck is parked at work",
                      next: at(1, 16, 55)),
            ],
            runs: [
                .init(id: "r6", slot: "evening", day: day(0), test: false, outcome: "skipped", title: "Truck not started",
                      body: "The truck is parked at home, not at work.", finished: at(0, 16, 55)),
                .init(id: "r5", slot: "morning", day: day(0), test: false, outcome: "done", title: "Truck's running and unlocked",
                      body: "It started at 6:26 AM, then unlocked.", finished: at(0, 6, 27)),
                .init(id: "r4", slot: "morning", day: day(0), test: true, outcome: "test-go", title: "Truck routine test",
                      body: "Sunday would start the truck and unlock it. Nothing was sent to the truck.", finished: at(0, 6, 10)),
                .init(id: "r3", slot: "evening", day: day(-1), test: false, outcome: "unlock-unconfirmed", title: "Truck's running",
                      body: "It started at 5:01 PM. I asked it to unlock, but it hasn't confirmed.", finished: at(-1, 17, 2)),
                .init(id: "r2", slot: "morning", day: day(-1), test: false, outcome: "failed", title: "Truck didn't start",
                      body: "The Ram service didn't answer. I tried for about two minutes.", finished: at(-1, 6, 38)),
                .init(id: "r1", slot: "morning", day: day(-2), test: false, outcome: "done", title: "Truck's running and unlocked",
                      body: "It started at 6:25 AM, then unlocked.", finished: at(-2, 6, 26)),
            ],
            holidays: [
                .init(date: Loose.day("2026-11-26"), dateText: "2026-11-26", name: "Thanksgiving"),
                .init(date: Loose.day("2026-11-27"), dateText: "2026-11-27", name: "Day after Thanksgiving"),
                .init(date: Loose.day("2026-12-25"), dateText: "2026-12-25", name: "Christmas Day"),
            ])
    }
}

extension RoutineList {
    static var sample: RoutineList {
        let now = Date()
        var list = RoutineList(core: [
            .init(id: "core:email-management-check", name: "Email Management Check", about: "Runs the Outlook filter every hour and checks the other mail readers.",
                  schedule: "Every hour", next: now.addingTimeInterval(2700), last: now.addingTimeInterval(-900), result: "running"),
            .init(id: "core:rh-grow", name: "RH grow", about: "Grows the employer record overnight and lands it on develop.",
                  schedule: "Every day at 1 AM", next: now.addingTimeInterval(14 * 3600), last: now.addingTimeInterval(-20 * 3600),
                  result: "failed", summary: "The crawl stopped after 2 h with the board list half read."),
            .init(id: "core:speech-audit", name: "Speech audit", about: "Hourly check of Sunday's speech log for repeats and stale answers.",
                  schedule: "Every hour at :20", next: now.addingTimeInterval(400), last: now.addingTimeInterval(-3200), result: "ok"),
            .init(id: "core:sunday-design", name: "Design upkeep", about: "One careful improvement a day to Sunday's design system and its apps.",
                  schedule: "Every day at 4:30 AM", next: now.addingTimeInterval(7 * 3600), last: now.addingTimeInterval(-17 * 3600), result: "ok",
                  summary: "Tightened the Conversations list's row spacing on the Mac and matched it on the phone."),
        ], cloud: [
            .init(id: "cloud:map", name: "Material Locations Map Sync", about: "Keeps the map page and the sheet in step.",
                  schedule: "Every day at 5:23 AM", next: now.addingTimeInterval(9 * 3600), on: "cloud"),
            .init(id: "cloud:aujs", name: "AUJS Order Notes Cleanup", schedule: "Monday to Saturday at 5 PM", result: "paused",
                  on: "cloud"),
        ])
        list.core = list.core.map { var r = $0; r.editable = true; return r }
        return list
    }
}

// MARK: Widgets

/// Every widget face, the Live Activity and the Dynamic Island, drawn the way the system shows them.
struct WidgetGallery: View {
    private let status: StatusSnapshot = {
        var s = StatusSnapshot.sample
        s.needsYou = 2
        s.working = 3
        s.failingRoutines = 1
        s.rows = [
            WidgetRow(title: "Approve the tire order", side: "Needs you", kind: "needs"),
            WidgetRow(title: "Speech audit", side: "12m", kind: "working"),
            WidgetRow(title: "RH grow", side: "Failed", kind: "failed"),
            WidgetRow(title: "Morning start", side: "in 7m", kind: "next"),
        ]
        s.nextRoutine = "Speech audit in 7m"
        return s
    }()

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    header("Home Screen")
                    HStack(spacing: 16) {
                        home(.talkSmall, width: 170)
                        home(.statusSmall, width: 170)
                    }
                    home(.medium, width: 356)

                    header("Lock Screen")
                    VStack(alignment: .leading, spacing: 14) {
                        WidgetFaceView(face: .inline, status: status)
                            .font(.subheadline.weight(.medium))
                        HStack(spacing: 12) {
                            WidgetFaceView(face: .circularTalk, status: status).frame(width: 72, height: 72)
                            WidgetFaceView(face: .circularStatus, status: status).frame(width: 72, height: 72)
                            WidgetFaceView(face: .rectangular, status: status).frame(width: 170, height: 72)
                        }
                    }
                    .foregroundStyle(.white)
                    .padding(18)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(wallpaper, in: .rect(cornerRadius: 24, style: .continuous))

                    header("Live Activity")
                    VStack(spacing: 10) {
                        activity(.idle, "Listening for “Sunday”", "Say its name, or tap to talk")
                        activity(.speaking, Mood.speaking.label, "The truck is locked, with 290 miles of range.")
                    }
                    .padding(12)
                    .background(wallpaper, in: .rect(cornerRadius: 24, style: .continuous))

                    header("Dynamic Island")
                    VStack(spacing: 14) {
                        HStack {
                            Island.Leading()
                            Spacer()
                            Island.Trailing(mood: .listening)
                        }
                        .padding(.horizontal, 14)
                        .frame(width: 250, height: 37)
                        .background(.black, in: .capsule)
                        VStack(alignment: .leading, spacing: 10) {
                            LiveActivityFace(mood: .thinking, line: "Sunday", detail: Mood.thinking.label, discSize: 40, markSize: 18)
                            Text("“Is the truck locked, and how much range does it have?”")
                                .font(.subheadline)
                                .lineLimit(2)
                            HStack(spacing: 8) {
                                islandButton("Stop", "stop.fill", fill: .white.opacity(0.18), ink: .white)
                                islandButton("Open Sunday", "arrow.up.right", fill: .white, ink: .black)
                            }
                        }
                            .padding(.horizontal, 20)
                            .padding(.vertical, 18)
                            .frame(width: 340)
                            .background(.black, in: .rect(cornerRadius: 44, style: .continuous))
                    }
                    .environment(\.colorScheme, .dark)
                    .padding(.vertical, 18)
                    .frame(maxWidth: .infinity)
                    .background(wallpaper, in: .rect(cornerRadius: 24, style: .continuous))
                }
                .padding(16)
            }
            .background { Backdrop() }
            .demoBottom()
            .navigationTitle("Widgets")
        }
    }

    /// A plain black-and-gray Lock Screen wallpaper.
    private var wallpaper: LinearGradient {
        LinearGradient(colors: [Color(hex: 0x4A4A4A), Color(hex: 0x0D0D0D)], startPoint: .topLeading, endPoint: .bottomTrailing)
    }

    private func header(_ text: String) -> some View {
        Text(text)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(.secondary)
            .padding(.top, 10)
            .padding(.leading, 4)
    }

    private func home(_ face: WidgetFace, width: CGFloat) -> some View {
        WidgetFaceView(face: face, status: status)
            .padding(16)
            .frame(width: width, height: 170)
            .background(Theme.widgetBackground, in: .rect(cornerRadius: 24, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: 24, style: .continuous)
                    .strokeBorder(Color.primary.opacity(0.08), lineWidth: 0.5)
            }
    }

    /// The expanded island's buttons, drawn only: the demo has no Live Activity to stop.
    private func islandButton(_ title: String, _ symbol: String, fill: Color, ink: Color) -> some View {
        Label(title, systemImage: symbol)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(ink)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 9)
            .background(fill, in: .capsule)
    }

    private func activity(_ mood: Mood, _ line: String, _ detail: String) -> some View {
        LiveActivityFace(mood: mood, line: line, detail: detail)
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
            .glassPane()
    }
}
#endif
