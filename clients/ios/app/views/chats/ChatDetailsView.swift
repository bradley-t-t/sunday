import QuickLook
import SwiftUI

/// How Sunday is, the files the open chat wrote and the steps it took.
struct ChatDetailsView: View {
    let chat: ChatContext
    @State private var shown: URL?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Section {
                    LabeledContent("Status") {
                        HStack(spacing: 7) {
                            Circle().fill(chat.status == .ready ? Theme.sunday : .secondary).frame(width: 8, height: 8)
                            Text(chat.status.words)
                        }
                    }
                    LabeledContent("Working on", value: "The Core")
                    LabeledContent("Chat", value: chat.isPrivate ? "Private" : "Saved")
                }
                Section("Files") {
                    if chat.files.isEmpty { Text("None yet").foregroundStyle(.secondary) }
                    ForEach(chat.files, id: \.self) { file in
                        // The Core keeps no record of a private chat, so it can't hand over that chat's files.
                        Button { Task { shown = await chat.file(file) } } label: { name(file) }
                            .disabled(chat.isPrivate || chat.isWriting)
                    }
                }
                Section("Steps") {
                    if chat.steps.isEmpty { Text("None yet").foregroundStyle(.secondary) } else { ChatSteps(steps: chat.steps) }
                }
            }
            .navigationTitle("Details")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("Done", systemImage: "checkmark") { dismiss() } }
            }
            .quickLookPreview($shown)
        }
        .presentationDetents([.medium, .large])
    }

    private func name(_ file: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text((file as NSString).lastPathComponent)
            Text((file as NSString).deletingLastPathComponent).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.head)
        }
    }
}
