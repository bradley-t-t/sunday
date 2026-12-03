#if DEBUG
import SwiftUI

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
