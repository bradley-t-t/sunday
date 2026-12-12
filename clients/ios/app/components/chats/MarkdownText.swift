import SwiftUI

/// Enough markdown for a chat: headings, code blocks, lists and paragraphs, with bold, italics,
/// links and code inside them.
struct MarkdownText: View {
    private enum Block: Hashable {
        case heading(String), code(String), item(mark: String, String), paragraph(String)
    }

    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(Self.blocks(text).enumerated()), id: \.offset) { _, block in
                switch block {
                case .heading(let words):
                    Text(Self.inline(words)).font(.headline).padding(.top, 4)
                case .code(let code):
                    ScrollView(.horizontal, showsIndicators: false) {
                        Text(code).font(.system(.footnote, design: .monospaced)).padding(12)
                    }
                    .background(Theme.well, in: .rect(cornerRadius: 12))
                case .item(let mark, let words):
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(mark).foregroundStyle(.secondary).monospacedDigit()
                        Text(Self.inline(words))
                    }
                case .paragraph(let words):
                    Text(Self.inline(words))
                }
            }
        }
        .textSelection(.enabled)
    }

    private static func inline(_ text: String) -> AttributedString {
        (try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)))
            ?? AttributedString(text)
    }

    private static func blocks(_ text: String) -> [Block] {
        var blocks: [Block] = [], paragraph: [String] = [], code: [String]?
        func endParagraph() {
            if !paragraph.isEmpty { blocks.append(.paragraph(paragraph.joined(separator: "\n"))) }
            paragraph = []
        }
        for line in text.components(separatedBy: "\n") {
            let bare = line.trimmingCharacters(in: .whitespaces)
            if bare.hasPrefix("```") {
                if let lines = code { blocks.append(.code(lines.joined(separator: "\n"))); code = nil } else { endParagraph(); code = [] }
            } else if code != nil {
                code?.append(line)
            } else if bare.isEmpty {
                endParagraph()
            } else if let m = bare.firstMatch(of: /^#{1,6} (.+)$/) {
                endParagraph()
                blocks.append(.heading(String(m.1)))
            } else if let m = bare.firstMatch(of: /^[-*] (.+)$/) {
                endParagraph()
                blocks.append(.item(mark: "•", String(m.1)))
            } else if let m = bare.firstMatch(of: /^(\d+)[.)] (.+)$/) {
                endParagraph()
                blocks.append(.item(mark: "\(m.1).", String(m.2)))
            } else {
                paragraph.append(line)
            }
        }
        // A block still being written shows as it comes.
        if let lines = code { blocks.append(.code(lines.joined(separator: "\n"))) }
        endParagraph()
        return blocks
    }
}
