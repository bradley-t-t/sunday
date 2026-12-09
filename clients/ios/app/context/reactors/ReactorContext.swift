import Foundation

/// Keeps the Reactor on what is going on: 30 times a second it settles which state that is and
/// hands the canvas the voice to move to.
@MainActor
final class ReactorContext: ObservableObject {
    @Published private(set) var state = ReactorState.ready
    let canvas = ReactorCanvas()
    private var level = 0.0

    func run(_ model: SundayContext) async {
        canvas.paused = false
        defer { canvas.paused = true }
        while !Task.isCancelled {
            tick(model)
            try? await Task.sleep(for: .milliseconds(33))
        }
    }

    private func tick(_ model: SundayContext) {
        #if DEBUG
        if let shown = DemoLaunch.state {
            canvas.draw(.init(state: shown, ops: 2, steps: 4, loops: true))
            return
        }
        #endif
        let next = model.reactor(Date())
        if next != state { state = next }
        var drawing = ReactorCanvas.Drawing(state: next, ops: model.operations, steps: model.steps)
        if let heard = model.level(next) {
            level += (heard - level) * (heard > level ? 0.6 : 0.35)
            drawing.level = level
        } else {
            level = 0
        }
        canvas.draw(drawing)
    }
}
