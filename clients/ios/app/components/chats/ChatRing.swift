import MetalKit
import SwiftUI
import UIKit.UIGestureRecognizerSubclass

/// A living ring of light: white ink at rest, violet while Sunday thinks, blue while it writes, and
/// cyan and moving to the voice while the owner dictates. Without Metal it is a plain drawn ring.
/// It holds still where it is disabled, and comes to rest when nothing has changed for a while.
struct ChatRing: View {
    enum Mood { case resting, thinking, writing, dictating }

    let mood: Mood
    /// The width of the square it is drawn in, in points. The ring is about three quarters of it.
    let side: CGFloat
    /// False stops the drawing while something else is on top.
    var isShown = true
    /// The voice right now, 0 to 1, read once a frame.
    var level: () -> Double = { 0 }

    @State private var kit: RingKit?
    @State private var failed = false
    @Environment(\.accessibilityReduceMotion) private var still
    @Environment(\.colorScheme) private var look
    @Environment(\.scenePhase) private var phase
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        ZStack {
            if let kit {
                RingSurface(kit: kit, mood: mood, side: side, level: level, dark: look == .dark, still: still,
                            paused: !isShown || !isEnabled || phase != .active)
                    .transition(.opacity)
            } else if failed {
                Circle().stroke(mood.color, lineWidth: max(1.5, side * 0.008)).padding(side * 0.13)
            }
        }
        .frame(width: side, height: side)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .task {
            let made = await RingKit.made.value
            withAnimation(.easeOut(duration: 0.35)) { kit = made; failed = made == nil }
        }
    }
}

extension ChatRing.Mood {
    var color: Color {
        switch self {
        case .resting: return Theme.accent
        case .thinking: return Theme.thinking
        case .writing: return Theme.sunday
        case .dictating: return Theme.owner
        }
    }
}

/// What every ring draws with, made once: the shader is compiled on the phone from the app's copy of it.
private final class RingKit: Sendable {
    let device: MTLDevice
    let queue: MTLCommandQueue
    let pipeline: MTLRenderPipelineState

    static let made = Task.detached(priority: .userInitiated) { () -> RingKit? in
        do { return try await RingKit() } catch { Log.failed("making the chat's ring", error); return nil }
    }

    private init() async throws {
        guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue(),
              let file = Bundle.main.url(forResource: "ChatRing", withExtension: "metal") else {
            throw CocoaError(.featureUnsupported)
        }
        let library = try await device.makeLibrary(source: String(contentsOf: file, encoding: .utf8), options: nil)
        let drawing = MTLRenderPipelineDescriptor()
        drawing.vertexFunction = library.makeFunction(name: "ringVertex")
        drawing.fragmentFunction = library.makeFunction(name: "ringFragment")
        drawing.colorAttachments[0].pixelFormat = .bgra8Unorm
        self.device = device
        self.queue = queue
        pipeline = try await device.makeRenderPipelineState(descriptor: drawing)
    }
}

/// The same fields in the same order as Uniforms in ChatRing.metal.
private struct RingUniforms {
    var size = SIMD2<Float>.zero
    var scale: Float = 1
    var turn: Float = 0
    var sway: Float = 0
    var level: Float = 0
    var thinking: Float = 0
    var writing: Float = 0
    var dictating: Float = 0
    var dark: Float = 0
}

private struct RingSurface: UIViewRepresentable {
    let kit: RingKit
    let mood: ChatRing.Mood
    let side: CGFloat
    let level: () -> Double
    let dark: Bool
    let still: Bool
    let paused: Bool

    func makeCoordinator() -> RingDrawing { RingDrawing(kit: kit, mood: mood) }

    /// Past 2 pixels a point a large ring looks the same and costs twice as much.
    private static let finest: CGFloat = 2, small: CGFloat = 80

    func makeUIView(context: Context) -> RingView {
        let view = RingView(frame: .zero, device: kit.device)
        // The view grows many times over while SwiftUI shrinks the ring, and a picture that size can't be made.
        view.autoResizeDrawable = false
        view.isOpaque = false
        view.backgroundColor = .clear
        view.clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
        view.colorPixelFormat = .bgra8Unorm
        view.delegate = context.coordinator
        view.touches.onTouch = { [weak view, drawing = context.coordinator] in
            guard let view else { return }
            drawing.wake(view)
        }
        return view
    }

    func updateUIView(_ view: RingView, context: Context) {
        let drawing = context.coordinator
        let was = (drawing.mood, drawing.uniforms.dark, drawing.uniforms.size, drawing.still, drawing.paused)
        drawing.mood = mood
        drawing.level = level
        drawing.still = still
        drawing.uniforms.dark = dark ? 1 : 0
        let full = context.environment.displayScale
        let scale = side > Self.small ? min(full, Self.finest) : full
        let pixels = CGSize(width: side * scale, height: side * scale)
        if view.drawableSize != pixels { view.drawableSize = pixels }
        drawing.uniforms.size = SIMD2(Float(pixels.width), Float(pixels.height))
        drawing.uniforms.scale = Float(scale)
        drawing.paused = paused
        if was != (mood, drawing.uniforms.dark, drawing.uniforms.size, still, paused) { drawing.wake(view) }
        drawing.pace(view)
    }
}

private final class RingView: MTKView {
    let touches = TouchWatcher()

    override func willMove(toWindow new: UIWindow?) {
        super.willMove(toWindow: new)
        window?.removeGestureRecognizer(touches)
        new?.addGestureRecognizer(touches)
    }
}

/// Says when a finger comes down anywhere in the window, and leaves the touch to whatever is under it.
private final class TouchWatcher: UIGestureRecognizer {
    var onTouch = {}

    init() {
        super.init(target: nil, action: nil)
        cancelsTouchesInView = false
        delaysTouchesEnded = false
    }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent) {
        onTouch()
        state = .failed
    }
}

@MainActor
private final class RingDrawing: NSObject, MTKViewDelegate {
    /// A value that springs to where it is sent.
    private struct Spring {
        var at: Float
        var speed: Float = 0
        var settled = true

        mutating func move(to end: Float, _ time: Float) {
            speed += ((end - at) * 70 - speed * 15) * time
            at += speed * time
            settled = abs(end - at) < 0.002 && abs(speed) < 0.01
            if settled { at = end; speed = 0 }
        }
    }

    var mood: ChatRing.Mood
    var level: () -> Double = { 0 }
    var still = false
    var paused = false
    var uniforms = RingUniforms()

    /// Seconds at rest before it starts to slow, and seconds it takes to stop and to get going again.
    private static let rest: Float = 15, stopping: Float = 3, starting: Float = 0.6

    private let kit: RingKit
    private var thinking: Spring
    private var writing: Spring
    private var dictating: Spring
    private var last: CFTimeInterval?
    /// Seconds since anything changed.
    private var quiet: Float = 0
    /// How fast its clocks run, 0 to 1.
    private var flow: Float = 1

    init(kit: RingKit, mood: ChatRing.Mood) {
        self.kit = kit
        self.mood = mood
        thinking = Spring(at: mood == .thinking ? 1 : 0)
        writing = Spring(at: mood == .writing ? 1 : 0)
        dictating = Spring(at: mood == .dictating ? 1 : 0)
    }

    private var moving: Bool { mood != .resting || !(thinking.settled && writing.settled && dictating.settled) }

    func wake(_ view: MTKView) {
        quiet = 0
        view.isPaused = paused
    }

    /// Frames a second: all of them while something moves, a few for the slow breath at rest, and
    /// none once it has stopped.
    func pace(_ view: MTKView) {
        view.isPaused = paused || (quiet >= Self.rest && flow == 0)
        let frames = still ? 12 : moving ? 60 : 24
        if view.preferredFramesPerSecond != frames { view.preferredFramesPerSecond = frames }
    }

    func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {}

    func draw(in view: MTKView) {
        let now = CACurrentMediaTime()
        // After a pause it goes on from where it stood.
        let time = Float(min(now - (last ?? now), 0.1))
        last = now
        step(time)
        pace(view)

        guard let pass = view.currentRenderPassDescriptor, let drawable = view.currentDrawable,
              let buffer = kit.queue.makeCommandBuffer(), let encoder = buffer.makeRenderCommandEncoder(descriptor: pass) else { return }
        encoder.setRenderPipelineState(kit.pipeline)
        encoder.setFragmentBytes(&uniforms, length: MemoryLayout<RingUniforms>.stride, index: 0)
        encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
        encoder.endEncoding()
        buffer.present(drawable)
        buffer.commit()
    }

    private func step(_ time: Float) {
        // Two halves, so the springs hold at the slow frame rates.
        for _ in 0..<2 {
            thinking.move(to: mood == .thinking ? 1 : 0, time / 2)
            writing.move(to: mood == .writing ? 1 : 0, time / 2)
            dictating.move(to: mood == .dictating ? 1 : 0, time / 2)
        }
        uniforms.thinking = min(1, max(0, thinking.at))
        uniforms.writing = min(1, max(0, writing.at))
        uniforms.dictating = min(1, max(0, dictating.at))

        let heard = mood == .dictating ? Float(level()) : 0
        uniforms.level += (heard * (still ? 0.25 : 1) - uniforms.level) * min(1, time * (heard > uniforms.level ? 22 : 9))

        quiet = moving ? 0 : quiet + time
        flow = quiet < Self.rest ? min(1, flow + time / Self.starting) : max(0, flow - time / Self.stopping)
        let slow = (still ? 0.08 : 1) * flow * flow * (3 - 2 * flow)
        let run = 0.35 + 2.9 * uniforms.thinking + 1.1 * uniforms.writing + 0.6 * uniforms.dictating
        // Both clocks wrap where the shader's waves have all come around, so they never lose precision.
        uniforms.turn = (uniforms.turn + time * slow * run).truncatingRemainder(dividingBy: 2 * .pi)
        uniforms.sway = (uniforms.sway + time * slow * (0.9 + uniforms.thinking + 0.6 * uniforms.writing + uniforms.dictating))
            .truncatingRemainder(dividingBy: 2000 * .pi)
    }
}
