#if DEBUG
import SwiftUI

/// The design check: `-demo <state>` shows a screen from the Figma file with sample data,
/// no mic and no network.
struct DemoRoot: View {
    var name: String
    @EnvironmentObject var model: SundayModel
    @State private var typing = false
    @State private var settings = false
    @State private var history = false

    var body: some View {
        switch name {
        case "settings": SettingsView()
        case "history": HistorySheet()
        case "widgets": WidgetGallery()
        default:
            MainScreen(voice: model.voice, typing: $typing, showSettings: $settings, showHistory: $history)
                .onAppear { if name == "type" { typing = true } }
        }
    }
}

struct WidgetGallery: View {
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Text("Widgets").font(.system(size: 28, weight: .bold)).foregroundStyle(Palette.text)
                HStack(spacing: 16) {
                    tile(.talkSmall, 158, 158)
                    tile(.statusSmall, 158, 158)
                }
                tile(.medium, 338, 158)
                Text("Lock Screen").font(.system(size: 20, weight: .semibold)).foregroundStyle(Palette.text).padding(.top, 8)
                HStack(spacing: 14) {
                    WidgetFaceView(face: .circularTalk, status: .sample).frame(width: 72, height: 72)
                    WidgetFaceView(face: .circularTruck, status: .sample).frame(width: 72, height: 72)
                    WidgetFaceView(face: .rectangular, status: .sample).padding(10).frame(width: 170, height: 72)
                        .background(.white.opacity(0.16), in: RoundedRectangle(cornerRadius: 18))
                }
                .foregroundStyle(.white)
                WidgetFaceView(face: .inline, status: .sample).foregroundStyle(.white)
            }
            .padding(24)
        }
        .background(LinearGradient(colors: [Color(hex: 0x1B2340), Palette.bg], startPoint: .top, endPoint: .bottom).ignoresSafeArea())
    }

    private func tile(_ f: WidgetFace, _ w: CGFloat, _ h: CGFloat) -> some View {
        WidgetFaceView(face: f, status: .sample)
            .padding(16)
            .frame(width: w, height: h)
            .background(LinearGradient(colors: [Color(hex: 0x1A1C27), Color(hex: 0x0E1016)], startPoint: .top, endPoint: .bottom),
                        in: RoundedRectangle(cornerRadius: 26, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 26, style: .continuous).stroke(Palette.line, lineWidth: 1))
    }
}
#endif
