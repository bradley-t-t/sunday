#if DEBUG
import SwiftUI

/// Every widget face, the Live Activity and the Dynamic Island, drawn the way the system shows them.
struct WidgetGalleryView: View {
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

    private let activities: [ReactorState] = [.ready, .you, .thinking, .talking, .needsYou, .micOff]

    var body: some View {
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
                        WidgetFaceView(face: .circularStatus, status: .sample).frame(width: 72, height: 72)
                        WidgetFaceView(face: .rectangular, status: status).frame(width: 170, height: 72)
                    }
                }
                .foregroundStyle(.white)
                .padding(18)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(wallpaper, in: .rect(cornerRadius: 24, style: .continuous))

                header("Live Activity")
                VStack(spacing: 8) {
                    ForEach(activities, id: \.self) { state in
                        LiveActivityFace(state: state, line: LiveActivityFace.line(state), detail: "Say its name, or tap to talk")
                            .padding(.horizontal, 16)
                            .padding(.vertical, 10)
                            .background(.regularMaterial, in: .rect(cornerRadius: 22, style: .continuous))
                    }
                }

                header("Dynamic Island")
                VStack(spacing: 10) {
                    ForEach(activities, id: \.self) { state in
                        HStack {
                            Island.Leading(state: state)
                            Spacer()
                            Island.Trailing(state: state)
                        }
                        .padding(.horizontal, 14)
                        .frame(width: 250, height: 37)
                        .background(.black, in: .capsule)
                    }
                }
                .environment(\.colorScheme, .dark)
                .padding(.vertical, 18)
                .frame(maxWidth: .infinity)
                .background(wallpaper, in: .rect(cornerRadius: 24, style: .continuous))
            }
            .padding(16)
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
}
#endif
