import QuickLook
import SwiftUI

/// How Sunday is, the files the open chat wrote and the steps it took.
struct ChatDetailsView: View {
    let chat: ChatContext
    @State private var shown: URL?
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                HStack(spacing: 8) {
                    Circle().fill(statusColor).frame(width: 7, height: 7).accessibilityHidden(true)
                    Text(chat.status.words).font(.subheadline)
                }
                .accessibilityElement(children: .combine)
                section("Files", isEmpty: chat.files.isEmpty) {
                    VStack(spacing: 0) { ForEach(chat.files, id: \.self) { file($0, isLast: $0 == chat.files.last) } }
                        .overlay { RoundedRectangle(cornerRadius: 14).strokeBorder(Theme.hairline) }
                }
                section("Steps", isEmpty: chat.steps.isEmpty) { ChatStepList(steps: chat.steps, end: end).padding(.leading, 6) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 20)
            .padding(.top, 8)
            .padding(.bottom, 24)
        }
        .safeAreaBar(edge: .top, spacing: 0) { header }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Theme.panel)
        .quickLookPreview($shown)
        .overlay {
            // The sheet lies over the chat's own cover.
            if chat.isPrivate, phase != .active { Theme.ground.ignoresSafeArea() }
        }
        .onChange(of: phase) { if chat.isPrivate, phase != .active { shown = nil } }
    }

    private var header: some View {
        HStack {
            Text("Details").font(.title2.weight(.semibold)).tracking(-0.5).accessibilityAddTraits(.isHeader)
            Spacer()
            Button { dismiss() } label: {
                Image(systemName: "xmark").font(.system(size: 15, weight: .semibold)).foregroundStyle(Theme.quiet)
                    .frame(width: 44, height: 44).contentShape(.rect)
            }
            .buttonStyle(.chat)
            .accessibilityLabel("Done")
        }
        .padding(.leading, 20)
        .padding(.trailing, 8)
        .padding(.top, 18)
        .padding(.bottom, 4)
        .fading(Theme.panel, from: .top)
    }

    private var statusColor: Color {
        switch chat.status {
        case .ready: return Theme.finished
        case .waking: return Theme.quiet
        case .unreachable: return Theme.trouble
        }
    }

    /// How the reply that took the last step stands. One after it may have taken none.
    private var end: ChatStepEnd {
        let line = chat.lines.last { !$0.steps.isEmpty }
        if chat.isWriting, line?.id == chat.lines.last?.id { return .working }
        return line?.trouble == nil ? .finished : .failed
    }

    private func section(_ name: String, isEmpty: Bool, @ViewBuilder _ content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(name).font(.caption.weight(.medium)).foregroundStyle(Theme.quiet).accessibilityAddTraits(.isHeader)
            if isEmpty { Text("None yet").font(.subheadline).foregroundStyle(Theme.quiet) } else { content() }
        }
    }

    private func file(_ path: String, isLast: Bool) -> some View {
        let opens = chat.canOpen(path) && !chat.isWriting
        return Button { Task { shown = await chat.file(path) } } label: {
            HStack(spacing: 12) {
                Image(systemName: "doc").foregroundStyle(Theme.quiet)
                VStack(alignment: .leading, spacing: 3) {
                    Text((path as NSString).lastPathComponent).font(.subheadline.weight(.medium))
                        .foregroundStyle(opens ? Theme.accent : Theme.quiet)
                    Text((path as NSString).deletingLastPathComponent).font(.caption).foregroundStyle(Theme.quiet)
                        .lineLimit(1).truncationMode(.head)
                }
                Spacer(minLength: 0)
                if opens { Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(Theme.quiet) }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 11)
            .contentShape(.rect)
        }
        .buttonStyle(.chat)
        .disabled(!opens)
        .accessibilityHint(chat.canOpen(path) ? "" : "It is on another computer.")
        .overlay(alignment: .bottom) { if !isLast { line } }
    }

    private var line: some View { Rectangle().fill(Theme.hairline).frame(height: 1).padding(.leading, 14) }
}
