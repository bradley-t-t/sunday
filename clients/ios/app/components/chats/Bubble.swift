import SwiftUI

/// A chat bubble: the user's in ink (black in light, white in dark) with the text reversed out of it,
/// Sunday's on clear glass.
struct Bubble: View {
    var text: String
    var mine: Bool

    private var shape: some Shape { .rect(cornerRadius: Theme.bubbleRadius, style: .continuous) }

    var body: some View {
        Group {
            if mine { Text(text).font(.body) } else { MarkdownText(text: text) }
        }
            .foregroundStyle(mine ? Theme.onAccent : Color.primary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14)
            .padding(.vertical, 9)
            .glassEffect(mine ? .regular.tint(Theme.accent) : .regular, in: shape)
            .contentShape(.contextMenuPreview, shape)
    }
}

/// Sunday's words with Markdown drawn: headings, bullet and numbered lists, and bold, italic,
/// code and links inside a line.
struct MarkdownText: View {
    var text: String

    private enum Block { case heading(String, Int), item(String, String), para(String) }

    private var blocks: [Block] {
        text.split(separator: "\n", omittingEmptySubsequences: true).map { raw in
            let line = raw.trimmingCharacters(in: .whitespaces)
            if let m = line.firstMatch(of: /^(#{1,6})\s+(.*)$/) { return .heading(String(m.2), m.1.count) }
            if let m = line.firstMatch(of: /^[-*•]\s+(.*)$/) { return .item("•", String(m.1)) }
            if let m = line.firstMatch(of: /^(\d+)[.)]\s+(.*)$/) { return .item(String(m.1) + ".", String(m.2)) }
            return .para(line)
        }
    }

    private func inline(_ s: String) -> Text {
        let opts = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        if let a = try? AttributedString(markdown: s, options: opts) { return Text(a) }
        return Text(s)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, b in
                switch b {
                case .heading(let t, let level):
                    inline(t).font(level == 1 ? .title3.bold() : .headline)
                case .item(let mark, let t):
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(mark).font(.body)
                        inline(t).font(.body)
                    }
                case .para(let t):
                    inline(t).font(.body)
                }
            }
        }
        .textSelection(.enabled)
    }
}
