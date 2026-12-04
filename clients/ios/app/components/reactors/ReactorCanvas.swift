import SwiftUI
import WebKit

/// The Reactor, drawn by the same ReactorParts.js the Mac and Windows use, in a web view that takes
/// no touches of its own. The whole surface is one button: `onPress` as a finger lands, `onLift` as
/// it leaves.
@MainActor
final class ReactorCanvas: UIView, WKNavigationDelegate {
    struct Drawing: Equatable {
        var state: ReactorState
        /// The voice it moves to, 0 to 1; nil when there's none to follow.
        var level: Double?
        /// Operations running, and steps of them done.
        var ops = 1
        var steps = 0
        /// Plays the state over and over, for the design check.
        var loops = false
    }

    /// How a finger left: where it landed, after moving across the screen, or taken over by iOS.
    enum Lift { case still, swiped, taken }

    var onPress: () -> Void = {}
    var onLift: (Lift) -> Void = { _ in }

    /// Stops the drawing while the app is in the background.
    var paused = false { didSet { if paused != oldValue { run("pause(\(paused))") } } }

    private let web: WKWebView
    private let haptic = UIImpactFeedbackGenerator(style: .light)
    private var loaded = false
    private var drawn: Drawing?
    private var finger: (touch: UITouch, at: CGPoint)?

    /// The system's own swipes start this close to the top or bottom, so a touch there isn't a press.
    private static let edge: CGFloat = 24
    /// A finger that moved further than this was swiping.
    private static let slop: CGFloat = 40

    init() {
        web = WKWebView(frame: .zero)
        super.init(frame: .zero)
        backgroundColor = UIColor(Theme.ground)
        web.isOpaque = false
        web.backgroundColor = .clear
        web.underPageBackgroundColor = UIColor(Theme.ground)
        web.isUserInteractionEnabled = false
        web.accessibilityElementsHidden = true
        web.scrollView.isScrollEnabled = false
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.navigationDelegate = self
        web.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        addSubview(web)
        load()
    }

    required init?(coder: NSCoder) { nil }

    private func load() {
        loaded = false
        drawn = nil
        guard let page = Bundle.main.url(forResource: "ReactorPage", withExtension: "html") else { return }
        web.loadFileURL(page, allowingReadAccessTo: page.deletingLastPathComponent())
    }

    func draw(_ next: Drawing) {
        // A level is sent every time, even unchanged: one that stops coming reads as no voice to follow.
        guard loaded, next.level != nil || next != drawn else { return }
        drawn = next
        let level = next.level.map { String(format: "%.3f", $0) } ?? "null"
        run("show(\"\(next.state.rawValue)\",\(level),\(next.ops),\(next.steps),\(next.loops))")
    }

    private func run(_ script: String) {
        guard loaded else { return }
        web.evaluateJavaScript(script, completionHandler: nil)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        loaded = true
        if paused { run("pause(true)") }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { load() }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard finger == nil, let touch = touches.first else { return }
        let at = touch.location(in: self)
        guard at.y > Self.edge, at.y < bounds.height - Self.edge else { return }
        finger = (touch, at)
        haptic.impactOccurred()
        onPress()
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard let finger, touches.contains(finger.touch) else { return }
        let at = finger.touch.location(in: self)
        lift(hypot(at.x - finger.at.x, at.y - finger.at.y) > Self.slop ? .swiped : .still)
    }

    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard let finger, touches.contains(finger.touch) else { return }
        lift(.taken)
    }

    private func lift(_ how: Lift) {
        finger = nil
        onLift(how)
    }
}

/// Puts the canvas on a SwiftUI screen.
struct ReactorSurface: UIViewRepresentable {
    let canvas: ReactorCanvas
    func makeUIView(context: Context) -> ReactorCanvas { canvas }
    func updateUIView(_ view: ReactorCanvas, context: Context) {}
}
