#if DEBUG
import SwiftUI

/// The design check: `-demo <state>` shows a screen from the Figma file (page "v4 — Voice first,
/// overlay look") with sample data, no mic and no network.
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
                .onAppear { if name == "type" || name == "typelong" { typing = true } }
        }
    }
}

struct WidgetGallery: View {
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                DeckLabel("Home Screen", color: Palette.cyan, size: 10.5, spacing: 0.2)
                HStack(spacing: 16) {
                    tile(.talkSmall, 160, 160)
                    tile(.statusSmall, 160, 160)
                }
                tile(.medium, 338, 160)
                DeckLabel("Lock Screen", color: Palette.cyan, size: 10.5, spacing: 0.2).padding(.top, 8)
                HStack(spacing: 12) {
                    WidgetFaceView(face: .circularTalk, status: .sample).frame(width: 72, height: 72)
                    WidgetFaceView(face: .circularStatus, status: .sample).frame(width: 72, height: 72)
                    WidgetFaceView(face: .rectangular, status: .sample).padding(10).frame(width: 162, height: 72)
                        .background(.white.opacity(0.16), in: RoundedRectangle(cornerRadius: 16))
                }
                .foregroundStyle(.white)
                WidgetFaceView(face: .inline, status: .sample).foregroundStyle(.white).font(DeckFont.body(16))
                DeckLabel("Live Activity", color: Palette.cyan, size: 10.5, spacing: 0.2).padding(.top, 8)
                LiveActivityFace(mood: .listening, line: "Listening…")
                    .padding(.horizontal, 18).padding(.vertical, 16)
                    .background(Palette.field.opacity(0.92), in: RoundedRectangle(cornerRadius: 26, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 26, style: .continuous).strokeBorder(DeckGlass.rim, lineWidth: 1))
                HStack(spacing: 12) {
                    Reactor(mood: .speaking, mini: true, animated: false).frame(width: 22, height: 22)
                    Spacer()
                    DeckWave(tone: Palette.mint, on: true, count: 8, height: 16, barWidth: 2.2, animated: false).frame(width: 36)
                }
                .padding(.horizontal, 10).frame(width: 250, height: 37)
                .background(.black, in: Capsule())
            }
            .padding(24)
        }
        .background(DeckField(center: UnitPoint(x: 0.3, y: 0.15)))
    }

    private func tile(_ f: WidgetFace, _ w: CGFloat, _ h: CGFloat) -> some View {
        WidgetFaceView(face: f, status: .sample)
            .padding(16)
            .frame(width: w, height: h)
            .background {
                ZStack {
                    Palette.field
                    EllipticalGradient(colors: [Color(hex: 0x0F5275, opacity: 0.38), Color(hex: 0x062234, opacity: 0)],
                                       center: UnitPoint(x: 0.5, y: 0.3), startRadiusFraction: 0, endRadiusFraction: 0.7)
                }
                .clipShape(RoundedRectangle(cornerRadius: 24, style: .continuous))
            }
            .overlay(RoundedRectangle(cornerRadius: 24, style: .continuous).strokeBorder(DeckGlass.rim, lineWidth: 1))
    }
}
#endif
