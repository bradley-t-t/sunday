import { BufferGeometry, Camera, Float32BufferAttribute, GLSL3, Mesh, RawShaderMaterial, Scene, Vector2, Vector3, Vector4, WebGLRenderer } from "three";
import { FRAGMENT, PAST, VERTEX } from "./LightRingShader";
import type { Activity } from "@/models/chats/Chat";

// Turning speeds are radians a second.
const POSES: Record<Activity, { strong: number; chase: number; out: number; in: number; turn: number; light: number }> = {
  resting: { strong: 0.9, chase: 0, out: 0, in: 0, turn: 0.1, light: 0.16 },
  thinking: { strong: 1.05, chase: 1, out: 0, in: 0, turn: 0.85, light: 2.5 },
  writing: { strong: 1, chase: 0, out: 1, in: 0, turn: 0.28, light: 0.5 },
  dictating: { strong: 0.95, chase: 0, out: 0, in: 1, turn: 0.18, light: 0.3 },
};

const TURN = Math.PI * 2;
const STIFF = 7;
const REST_MS = 50;
const STILL_MS = 100;
const SMALL_MS = 33;
const SMALL_SIDE = 96;
const QUIET_MS = 15000;
const PAST_PER_SECOND = 24;

const inkOf = (canvas: HTMLElement) => (getComputedStyle(canvas).color.match(/[\d.]+/g) ?? []).slice(0, 3).map((part) => (+part / 255) ** 2.2);

// Critically damped, solved exactly, so a long frame can't overshoot and a new target keeps the speed.
class Spring {
  speed = 0;
  constructor(public value: number, private stiff = STIFF) {}
  step(target: number, seconds: number) {
    const gap = this.value - target;
    const push = (this.speed + this.stiff * gap) * seconds;
    const left = Math.exp(-this.stiff * seconds);
    this.speed = (this.speed - this.stiff * push) * left;
    this.value = target + (gap + push) * left;
    return Math.abs(this.value - target) > 0.002 || Math.abs(this.speed) > 0.01;
  }
}

// An answer has no loudness of its own: phrases that rise and fall stand in for it.
const cadence = (t: number) => {
  const phrase = Math.min(1, Math.max(0.2, 0.75 + Math.sin(t * 1.7) + 0.5 * Math.sin(t * 2.9 + 1)));
  return phrase * (0.5 + 0.28 * Math.sin(t * 9.1) + 0.2 * Math.sin(t * 14.3 + 2));
};

/**
 * Draws the ring on a canvas until dispose(), in the canvas's own CSS color. Call wake() when anything
 * read() answers has changed, the level aside. Returns null when there is no working WebGL2, and calls onShown
 * with false when the context goes away and true when it returns.
 */
export function drawRing(canvas: HTMLCanvasElement, read: () => { activity: Activity; level: number; size: "large" | "small" }, onShown: (isShown: boolean) => void) {
  // Asked for here, because Three logs an error when it finds none itself.
  const context = canvas.getContext("webgl2", { antialias: false, depth: false, stencil: false, powerPreference: "low-power" });
  // Three throws on a context that is already lost.
  if (!context || context.isContextLost()) return null;
  // Without a graphics card the processor draws, so the ring asks less of it.
  const card = context.getExtension("WEBGL_debug_renderer_info");
  const isSlow = !!card && /swiftshader|llvmpipe|basic render/i.test(context.getParameter(card.UNMASKED_RENDERER_WEBGL));
  const renderer = new WebGLRenderer({ canvas, context });
  const white = matchMedia("(prefers-color-scheme: light)");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const past = new Float32Array(PAST);

  const start = read(), first = POSES[start.activity];
  let ink = inkOf(canvas), wasWhite = white.matches;
  const tint = ink.map((c) => new Spring(c));
  const ground = new Spring(white.matches ? 1 : 0);
  const pose = { strong: new Spring(0, 4), chase: new Spring(first.chase), out: new Spring(first.out), in: new Spring(first.in), turn: new Spring(first.turn, 4), light: new Spring(first.light, 4) };
  const fine = new Spring(start.size === "large" ? 1 : 0, 12);
  const awake = new Spring(1, 3);
  const voice = new Spring(0, 22);
  const lean = [new Spring(0, 5), new Spring(0, 5)];
  const pointer = [0, 0];
  const phase = [0.4, 2.1, 0, 2.2];
  let travel = 0, slip = 0, breath = 0, talked = 0;

  const uniforms = {
    uCanvas: { value: new Vector2(1, 1) }, uFine: { value: 0 }, uInk: { value: new Vector3() }, uWhite: { value: 0 },
    uStrong: { value: 0 }, uChase: { value: 0 }, uOut: { value: 0 }, uIn: { value: 0 }, uLevel: { value: 0 }, uBreath: { value: 0 },
    uLean: { value: new Vector2() }, uPhase: { value: new Vector4() }, uTravel: { value: 0 }, uSlip: { value: 0 }, uPast: { value: past },
  };
  // One triangle that covers the canvas.
  const geometry = new BufferGeometry().setAttribute("position", new Float32BufferAttribute([-1, -1, 0, 3, -1, 0, -1, 3, 0], 3));
  const material = new RawShaderMaterial({ glslVersion: GLSL3, vertexShader: VERTEX, fragmentShader: FRAGMENT, uniforms, depthTest: false, depthWrite: false });
  const mesh = new Mesh(geometry, material);
  mesh.frustumCulled = false;
  const scene = new Scene().add(mesh);
  const camera = new Camera();

  let last = 0, timer = 0, request = 0, seen = true, lost = false, side = 0, sharp = 0, touched = performance.now();

  const advance = (seconds: number, isQuiet: boolean) => {
    const { activity, level, size } = read();
    if (white.matches !== wasWhite) {
      wasWhite = white.matches;
      ink = inkOf(canvas);
    }
    const isLarge = size === "large", to = POSES[activity];
    awake.step(isQuiet ? 0 : 1, seconds);
    const pace = (still.matches ? 0.06 : 1) * awake.value;
    let moving = ground.step(white.matches ? 1 : 0, seconds);
    tint.forEach((c, i) => { moving = c.step(ink[i], seconds) || moving; });
    for (const key of ["strong", "chase", "out", "in", "turn", "light"] as const) moving = pose[key].step(to[key], seconds) || moving;
    moving = fine.step(isLarge ? 1 : 0, seconds) || moving;
    lean.forEach((l, i) => { moving = l.step(still.matches || !isLarge ? 0 : pointer[i], seconds) || moving; });

    talked += seconds * pace;
    const heard = activity === "dictating" ? Math.min(1, Math.max(0, level || 0)) : activity === "writing" ? cadence(talked) : 0;
    const before = Math.max(0, voice.value);
    moving = voice.step(still.matches ? heard * 0.25 : heard, seconds) || moving;
    const loud = Math.max(0, voice.value);
    const turn = pose.turn.value * seconds * pace;
    phase[0] = (phase[0] - turn * 1.6) % TURN;
    phase[1] = (phase[1] - turn * 1.1) % TURN;
    phase[2] = (phase[2] + (0.14 + pose.turn.value * 0.5 + loud * 1.2) * seconds * pace) % TURN;
    phase[3] = (phase[3] + pose.light.value * seconds * pace) % TURN;
    breath = (breath + 1.15 * seconds * pace) % TURN;
    travel = (travel + 2.6 * seconds * pace) % 1;
    // A slow frame holds several moments. Evened out between its ends, they leave no steps in the glow.
    const moments = seconds * PAST_PER_SECOND * pace;
    for (slip += moments; slip >= 1; slip -= 1) { past.copyWithin(1, 0); past[0] = loud + (before - loud) * Math.min(1, (slip - 1) / moments); }

    uniforms.uInk.value.set(tint[0].value, tint[1].value, tint[2].value).clampScalar(0, 1);
    uniforms.uFine.value = Math.min(1, Math.max(0, fine.value));
    uniforms.uWhite.value = ground.value;
    uniforms.uStrong.value = pose.strong.value;
    uniforms.uChase.value = pose.chase.value;
    uniforms.uOut.value = pose.out.value;
    uniforms.uIn.value = pose.in.value;
    uniforms.uLevel.value = loud;
    uniforms.uBreath.value = Math.sin(breath);
    uniforms.uLean.value.set(lean[0].value, lean[1].value);
    uniforms.uPhase.value.set(phase[0], phase[1], phase[2], phase[3]);
    uniforms.uTravel.value = travel;
    uniforms.uSlip.value = 1 - slip;
    return moving || activity !== "resting";
  };

  // Resizing clears the canvas, so it only happens right before a draw. A ring that is shrinking keeps
  // its sharpness until it has become the small one.
  const fit = () => {
    const room = Math.min(canvas.clientWidth, canvas.clientHeight);
    if (!room || (room === side && devicePixelRatio === sharp) || (room < side && fine.value > 0.02 && read().size === "small")) return;
    side = room;
    if (sharp !== devicePixelRatio) {
      sharp = devicePixelRatio;
      // Wakes a ring that has stopped when its window moves to a screen with another ratio.
      matchMedia(`(resolution: ${sharp}dppx)`).addEventListener("change", wake, { signal, once: true });
    }
    renderer.setPixelRatio(Math.min(side <= SMALL_SIDE ? 2 : isSlow ? 1 : 1.5, sharp));
    renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
    renderer.getDrawingBufferSize(uniforms.uCanvas.value);
  };

  const frame = (now: number) => {
    request = 0;
    if (document.hidden || !seen || lost) { last = 0; return; }
    const isQuiet = read().activity === "resting" && now - touched > QUIET_MS;
    const moving = advance(last ? Math.min(0.1, (now - last) / 1000) : 0.016, isQuiet);
    last = now;
    fit();
    renderer.render(scene, camera);
    // Left alone at rest, the ring eases to a stop and stays on screen undrawn until something wakes it.
    if (isQuiet && awake.value < 0.01) { last = 0; return; }
    const gap = still.matches || (isSlow && side > SMALL_SIDE) ? STILL_MS : !moving ? REST_MS : side > SMALL_SIDE ? 0 : SMALL_MS;
    // The timer ends half a frame early, so the request lands on the frame that was meant.
    if (gap) timer = window.setTimeout(() => { request = requestAnimationFrame(frame); }, gap - 8);
    else request = requestAnimationFrame(frame);
  };
  const hurry = () => {
    touched = performance.now();
    if (request) return;
    clearTimeout(timer);
    request = requestAnimationFrame(frame);
  };
  const wake = () => {
    ink = inkOf(canvas);
    hurry();
  };

  const resize = new ResizeObserver(wake);
  resize.observe(canvas);
  const sight = new IntersectionObserver((entries) => { seen = entries[entries.length - 1].isIntersecting; if (seen) wake(); });
  sight.observe(canvas);

  const listeners = new AbortController();
  const { signal } = listeners;
  addEventListener("pointermove", (e) => {
    if (still.matches || read().size === "small") return;
    pointer[0] = (e.clientX / innerWidth) * 2 - 1;
    pointer[1] = 1 - (e.clientY / innerHeight) * 2;
    hurry();
  }, { signal, passive: true });
  document.addEventListener("visibilitychange", wake, { signal });
  // Reading matches on every frame can swallow a query's change event, so this one is never read.
  matchMedia("(prefers-color-scheme: light)").addEventListener("change", wake, { signal });
  canvas.addEventListener("webglcontextlost", () => { lost = true; onShown(false); }, { signal });
  canvas.addEventListener("webglcontextrestored", () => { lost = false; onShown(true); wake(); }, { signal });

  return {
    wake,
    dispose() {
      listeners.abort();
      resize.disconnect();
      sight.disconnect();
      clearTimeout(timer);
      cancelAnimationFrame(request);
      geometry.dispose();
      material.dispose();
      renderer.dispose();
      context.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}
