#if DEBUG
import SwiftUI

/// The design check: `-demo <state>` shows a screen with sample data, no mic and no network.
/// States: chat, chat-empty, chat-listening, chat-thinking, chat-speaking, chat-trouble, truck,
/// truck-running, truck-done, routine-runs, activity, followup, settings and widgets
/// (SundayModel.setUpDemo puts the data in place).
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

    /// The same for a List, which only moves by row: scrolls `proxy` to the row `id`.
    func demoBottom(_ proxy: ScrollViewProxy, to id: String) -> some View {
        task {
            guard DemoLaunch.bottom else { return }
            try? await Task.sleep(for: .milliseconds(700))
            proxy.scrollTo(id, anchor: .bottom)
        }
    }
}

/// Every widget face, the Live Activity and the Dynamic Island, drawn the way the system shows them.
struct WidgetGallery: View {
    private let status = StatusSnapshot.sample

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
                        activity(.idle, "Listening for “Sunday”")
                        activity(.speaking, Mood.speaking.label)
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
                        Island.Expanded(mood: .thinking, line: Mood.thinking.label)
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
            .background(Color(.systemGroupedBackground))
            .demoBottom()
            .navigationTitle("Widgets")
        }
    }

    private var wallpaper: LinearGradient {
        LinearGradient(colors: [Color(hex: 0x4B5B7E), Color(hex: 0x1F2738)], startPoint: .topLeading, endPoint: .bottomTrailing)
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
            .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: 24, style: .continuous))
    }

    private func activity(_ mood: Mood, _ line: String) -> some View {
        LiveActivityFace(mood: mood, line: line)
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
            .background(.regularMaterial, in: .rect(cornerRadius: 22, style: .continuous))
    }
}
#endif
