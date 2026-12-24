import SwiftUI

/// Where the message field is once the private chats are open: their passphrase, typed twice when it is being
/// chosen, or Face ID once this phone has been given it.
struct PrivateLock: View {
    let chat: ChatContext
    @State private var passphrase = ""
    @State private var again = ""
    @State private var trouble: String?
    @State private var isBusy = false
    @State private var hasFace = ChatFaceKey.isKept
    @FocusState private var field: Field?
    @Environment(\.scenePhase) private var phase
    @Environment(\.accessibilityReduceMotion) private var still

    private enum Field { case first, second }
    private var isNew: Bool { chat.lock == .new }

    var body: some View {
        VStack(spacing: 10) {
            if let trouble {
                Text(trouble).font(.footnote).foregroundStyle(Theme.trouble).multilineTextAlignment(.center)
                    .padding(.horizontal, 16)
                    .transition(Motion.rise(still))
            }
            HStack(alignment: .bottom, spacing: 0) {
                VStack(spacing: 0) {
                    entry(isNew ? "New Passphrase" : "Passphrase", $passphrase, .first)
                    if isNew {
                        Rectangle().fill(Theme.hairline).frame(height: 1)
                        entry("Passphrase Again", $again, .second)
                    }
                }
                if hasFace, !isNew {
                    button("Open With Face ID", "faceid") { Task { await showFace() } }.foregroundStyle(Theme.quiet)
                }
                button(isNew ? "Set Passphrase" : "Unlock", "arrow.right", action: submit)
                    .foregroundStyle(Theme.onAccent)
                    .background { Circle().fill(Theme.accent).padding(3) }
                    .opacity(passphrase.isEmpty ? 0.4 : 1)
            }
            .padding(.leading, 16)
            .padding(.trailing, 4)
            .padding(.vertical, 4)
            .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 24))
            .overlay { RoundedRectangle(cornerRadius: 24).strokeBorder(Theme.hairline) }
            .shadow(color: .black.opacity(0.08), radius: 18, y: 6)
            .disabled(isBusy || chat.lock == .unknown)
        }
        .padding(.horizontal, 12)
        .padding(.bottom, 8)
        .animation(Motion.spring(still), value: trouble)
        .onChange(of: passphrase) { if !passphrase.isEmpty { trouble = nil } }
        // The Face ID card only makes the app inactive, so turning it down doesn't bring it straight back.
        .task(id: phase == .background || chat.lock != .locked) {
            hasFace = ChatFaceKey.isKept
            if phase != .background, chat.lock == .locked, hasFace { await showFace() }
        }
    }

    private func entry(_ name: String, _ words: Binding<String>, _ which: Field) -> some View {
        SecureField(text: words, prompt: Text(name).foregroundStyle(Theme.quiet)) { Text(name) }
            .font(.body)
            .textContentType(.oneTimeCode)      // keeps iOS from offering to save it as a password
            .submitLabel(isNew && which == .first ? .next : .go)
            .focused($field, equals: which)
            .onSubmit { if isNew, which == .first { field = .second } else { submit() } }
            .frame(minHeight: 44)
    }

    private func button(_ name: String, _ symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Group {
                if isBusy, symbol == "arrow.right" { ProgressView().tint(Theme.onAccent) }
                else { Image(systemName: symbol).font(.system(size: 16, weight: .semibold)) }
            }
            .frame(width: 44, height: 44)
            .contentShape(.circle)
        }
        .buttonStyle(.chat)
        .accessibilityLabel(name)
    }

    private func showFace() async {
        if !(await chat.unlockWithFace()) { hasFace = ChatFaceKey.isKept }
    }

    private func submit() {
        guard !isBusy, !passphrase.isEmpty else { return }
        if isNew {
            if passphrase.trimmingCharacters(in: .whitespacesAndNewlines).count < ChatVault.shortest {
                return trouble = "Use at least \(ChatVault.shortest) characters. Four or five unrelated words work well."
            }
            if again.isEmpty { return field = .second }
            if again != passphrase { return trouble = "The two don't match." }
        }
        isBusy = true
        Task {
            trouble = await chat.unlock(passphrase)
            isBusy = false
            if trouble == nil || !isNew { passphrase = ""; again = "" }
        }
    }
}
