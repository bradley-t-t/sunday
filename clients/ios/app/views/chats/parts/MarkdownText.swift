import SwiftUI

/// Enough markdown for a chat: headings, code blocks, lists, quotes, tables and paragraphs, with
/// bold, italics, links and code inside them.
struct MarkdownText: View {
    let text: String

    var body: some View {
        let blocks = MarkdownBlock.read(text)
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { at, block in
                // Equal blocks aren't drawn again, so only the one still being written costs anything.
                BlockView(block: block).equatable()
                    .padding(.top, at == 0 ? 0 : block.isItem && blocks[at - 1].isItem ? 7 : 13)
            }
        }
        .textSelection(.enabled)
        .tint(Theme.sunday)
    }
}

private enum MarkdownBlock: Equatable {
    case heading(level: Int, String)
    case code(language: String, String)
    case item(mark: String?, depth: Int, String)
    case quote(String)
    case table(head: [String], rows: [[String]])
    case rule
    case paragraph(String)

    var isItem: Bool {
        if case .item = self { return true }
        return false
    }

    static func read(_ text: String) -> [MarkdownBlock] {
        var blocks: [MarkdownBlock] = [], paragraph: [String] = [], code: (fence: Substring, language: String, lines: [String])?
        let lines = text.components(separatedBy: "\n")
        func endParagraph() {
            if !paragraph.isEmpty { blocks.append(.paragraph(paragraph.joined(separator: "\n"))) }
            paragraph = []
        }
        func endCode() {
            if let open = code { blocks.append(.code(language: open.language, open.lines.joined(separator: "\n"))) }
            code = nil
        }
        var at = 0
        while at < lines.count {
            let line = lines[at], bare = line.trimmingCharacters(in: .whitespaces)
            at += 1
            if let open = code {
                // A shorter fence inside is part of the code.
                if bare.count >= open.fence.count, bare.allSatisfy({ $0 == open.fence.first }) { endCode() } else { code?.lines.append(line) }
            } else if let m = bare.firstMatch(of: /^(`{3,}|~{3,})\s*([^`\s]*)[^`]*$/) {
                endParagraph()
                code = (m.1, String(m.2), [])
            } else if bare.isEmpty {
                endParagraph()
            } else if let m = bare.firstMatch(of: /^(#{1,6}) (.+)$/) {
                endParagraph()
                blocks.append(.heading(level: m.1.count, String(m.2)))
            } else if bare.firstMatch(of: /^(-{3,}|\*{3,}|_{3,})$/) != nil {
                endParagraph()
                blocks.append(.rule)
            } else if let m = line.firstMatch(of: /^(\s*)[-*+] (.+)$/) {
                endParagraph()
                blocks.append(.item(mark: nil, depth: depth(m.1), String(m.2)))
            } else if let m = line.firstMatch(of: /^(\s*)(\d+)[.)] (.+)$/) {
                endParagraph()
                blocks.append(.item(mark: "\(m.2).", depth: depth(m.1), String(m.3)))
            } else if let m = bare.firstMatch(of: /^> ?(.*)$/) {
                endParagraph()
                if case .quote(let said) = blocks.last, lines[max(0, at - 2)].trimmingCharacters(in: .whitespaces).hasPrefix(">") {
                    blocks[blocks.count - 1] = .quote(said + "\n" + m.1)
                } else { blocks.append(.quote(String(m.1))) }
            } else if bare.contains("|"), at < lines.count, case let head = cells(bare), case let under = cells(lines[at]),
                      under.count == head.count, under.allSatisfy({ $0.wholeMatch(of: /:?-+:?/) != nil }) {
                endParagraph()
                var rows: [[String]] = []
                at += 1
                while at < lines.count, lines[at].contains("|") {
                    let found = cells(lines[at])
                    rows.append(head.indices.map { $0 < found.count ? found[$0] : "" })
                    at += 1
                }
                blocks.append(.table(head: head, rows: rows))
            } else {
                paragraph.append(line)
            }
        }
        // A block still being written shows as it comes.
        endCode()
        endParagraph()
        return blocks
    }

    private static func depth(_ indent: Substring) -> Int {
        min(3, indent.reduce(0) { $0 + ($1 == "\t" ? 4 : 1) } / 2)
    }

    /// The cells of a row, with or without a bar at each end. A bar written `\|` is part of its cell.
    private static func cells(_ row: String) -> [String] {
        let row = row.trimmingCharacters(in: .whitespaces)
        var cells = [""], escaped = false
        for letter in row {
            if letter == "|", !escaped { cells.append("") } else {
                if letter == "|" { cells[cells.count - 1].removeLast() }
                cells[cells.count - 1].append(letter)
            }
            escaped = letter == "\\" && !escaped
        }
        if cells.count > 1, cells.last == "" { cells.removeLast() }
        if cells.count > 1, cells.first == "" { cells.removeFirst() }
        return cells.map { $0.trimmingCharacters(in: .whitespaces) }
    }
}

private struct BlockView: View, Equatable {
    let block: MarkdownBlock

    static func == (a: BlockView, b: BlockView) -> Bool { a.block == b.block }

    var body: some View {
        switch block {
        case .heading(let level, let words):
            Text(Self.inline(words))
                .font(level < 3 ? .title3.weight(.semibold) : .headline)
                .tracking(level < 3 ? -0.3 : 0)
                .padding(.top, level < 3 ? 8 : 4)
                .accessibilityAddTraits(.isHeader)
        case .code(let language, let code):
            CodeBlock(language: language, code: code)
        case .item(let mark, let depth, let words):
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(mark ?? "\u{2022}").foregroundStyle(Theme.quiet).monospacedDigit()
                    .frame(minWidth: mark == nil ? 8 : 18, alignment: .leading)
                Self.prose(words)
            }
            .font(.body)
            .padding(.leading, CGFloat(depth) * 18)
            .accessibilityElement(children: .combine)
        case .quote(let words):
            Self.prose(words)
                .foregroundStyle(Theme.quiet)
                .padding(.leading, 14)
                .overlay(alignment: .leading) { Capsule().fill(Theme.hairline).frame(width: 2) }
        case .table(let head, let rows):
            TableBlock(head: head, rows: rows)
        case .rule:
            Rectangle().fill(Theme.hairline).frame(height: 1).padding(.vertical, 4).accessibilityHidden(true)
        case .paragraph(let words):
            Self.prose(words)
        }
    }

    static func prose(_ words: String) -> some View {
        Text(inline(words)).font(.body).lineSpacing(5)
    }

    static func inline(_ text: String) -> AttributedString {
        guard var words = try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)) else {
            return AttributedString(text)
        }
        for run in words.runs {
            // A reply can repeat a page's or a mail's own words, so only a web address opens on a tap:
            // any other scheme can act in this app or another.
            if let link = run.link {
                if ["http", "https"].contains(link.scheme?.lowercased()) {
                    words[run.range].foregroundColor = Theme.sunday
                    words[run.range].underlineStyle = .single
                } else { words[run.range].link = nil }
            }
            if run.inlinePresentationIntent?.contains(.code) == true { words[run.range].backgroundColor = Theme.well }
        }
        return words
    }
}

/// A block of code under its language, with a button that copies it.
private struct CodeBlock: View {
    let language: String
    let code: String
    @State private var copies = 0
    @State private var copied = false
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(language.isEmpty ? "Code" : language).font(.caption.weight(.medium).monospaced()).foregroundStyle(Theme.quiet)
                Spacer()
                Button {
                    UIPasteboard.general.string = code
                    copies += 1
                } label: {
                    Image(systemName: copied ? "checkmark" : "square.on.square")
                        .font(.footnote.weight(.medium))
                        .foregroundStyle(copied ? Theme.accent : Theme.quiet)
                        .contentTransition(Motion.symbol(still))
                        .frame(minWidth: 44, minHeight: 44)
                        .contentShape(.rect)
                }
                .buttonStyle(.chat)
                .accessibilityLabel(copied ? "Copied" : "Copy Code")
            }
            .padding(.leading, 14)
            Rectangle().fill(Theme.hairline).frame(height: 1)
            ScrollView(.horizontal, showsIndicators: false) {
                Text(code).font(.footnote.monospaced()).lineSpacing(4).padding(14)
            }
        }
        .background(Theme.panel, in: .rect(cornerRadius: 14))
        .overlay { RoundedRectangle(cornerRadius: 14).strokeBorder(Theme.hairline) }
        .clipShape(.rect(cornerRadius: 14))
        .sensoryFeedback(.selection, trigger: copies)
        .task(id: copies) {
            guard copies > 0 else { return }
            withAnimation(Motion.spring(still)) { copied = true }
            try? await Task.sleep(for: .seconds(1.6))
            if !Task.isCancelled { withAnimation(Motion.spring(still)) { copied = false } }
        }
    }
}

private struct TableBlock: View {
    let head: [String]
    let rows: [[String]]

    var body: some View {
        ViewThatFits(in: .horizontal) {
            grid
            ScrollView(.horizontal, showsIndicators: false) { grid }
        }
        .overlay { RoundedRectangle(cornerRadius: 14).strokeBorder(Theme.hairline) }
        .clipShape(.rect(cornerRadius: 14))
    }

    private var grid: some View {
        Grid(alignment: .topLeading, horizontalSpacing: 0, verticalSpacing: 0) {
            GridRow {
                ForEach(Array(head.enumerated()), id: \.offset) { _, cell in
                    show(cell).fontWeight(.semibold)
                }
            }
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                Rectangle().fill(Theme.hairline).frame(height: 1).gridCellUnsizedAxes(.horizontal)
                GridRow {
                    ForEach(Array(row.enumerated()), id: \.offset) { _, cell in show(cell) }
                }
            }
        }
    }

    private func show(_ cell: String) -> some View {
        Text(BlockView.inline(cell)).font(.subheadline).lineSpacing(3)
            .frame(maxWidth: 220, alignment: .leading)
            .padding(.horizontal, 14).padding(.vertical, 10)
    }
}
