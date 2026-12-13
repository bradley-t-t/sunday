// The light ring's drawing, as GLSL for WebGL2. Lengths are in half canvases: 1 is the canvas edge.
// The output is premultiplied, so the ring sits on any ground.

// How many moments of the voice the shader sees. The newest is first.
export const PAST = 32;

export const VERTEX = `
in vec3 position;
void main() { gl_Position = vec4(position, 1.0); }
`;

export const FRAGMENT = `
precision highp float;
out vec4 color;

uniform vec2 uCanvas;
uniform float uFine;     // 1 for the large ring, 0 for the small one
uniform vec3 uInk;       // the state's color, linear
uniform float uWhite;    // 0 on black, 1 on white
uniform float uStrong;
uniform float uChase;    // light gathers into two heads that run around
uniform float uOut;
uniform float uIn;
uniform float uLevel;
uniform float uBreath;
uniform vec2 uLean;      // where the pointer is, -1 to 1
uniform vec4 uPhase;     // turning: weave, counterweave, swell, light. Each wraps at a full turn.
uniform float uTravel;   // how far the motes have come, wraps at 1
uniform float uSlip;     // how far the past has moved toward its next moment
uniform float uPast[${PAST}];

const float TAU = 6.28318530718;

float hash(float n) {
  uint bits = uint(n) * 747796405u + 2891336453u;
  bits = ((bits >> ((bits >> 28u) + 4u)) ^ bits) * 277803737u;
  return float((bits >> 22u) ^ bits) / 4294967295.0;
}

float past(float age) {
  float at = clamp(age, 0.0, 1.0) * float(${PAST - 2}) + uSlip;
  int i = int(at);
  return mix(uPast[i], uPast[min(i + 1, ${PAST - 1})], fract(at));
}

// Blurred for the small ring, where a moment is narrower than a pixel and would show as a hard edge.
float moment(float age) {
  if (uFine > 0.5) return past(age);
  return (past(age - 0.35) + past(age - 0.21) + past(age - 0.07) + past(age + 0.07) + past(age + 0.21) + past(age + 0.35)) / 6.0;
}

// One family of threads wound around the ring's tube. Every thread is the one before it, rotated,
// so the loop needs no trigonometry. Returns sharp light, soft light.
vec2 weave(float off, float r, float angle, float turns, float phase, float tube, float lean, float pixel, int count, float seed) {
  float a = angle * turns + phase;
  vec2 at = vec2(cos(a), sin(a));
  float stride = TAU / float(count);
  mat2 next = mat2(cos(stride), sin(stride), -sin(stride), cos(stride));
  float glintAt = angle * 2.0 - phase * 2.0 + seed;
  vec2 glint = vec2(cos(glintAt), sin(glintAt));
  vec2 sum = vec2(0.0);
  for (int i = 0; i < count; i++) {
    float own = tube * (0.62 + 0.38 * hash(float(i) + seed));
    float depth = at.y;
    float slope = own * turns * at.y / r;
    float d = abs(off - own * at.x - depth * lean) / sqrt(1.0 + slope * slope);
    float near = 0.5 + 0.5 * depth;
    float width = pixel * mix(1.7, 0.75, near) * mix(1.35, 1.0, uFine);
    float shine = 0.35 + 0.65 * pow(0.5 + 0.5 * dot(glint, at), 2.0);
    float light = mix(0.16, 1.0, near * near) * shine;
    sum.x += light * exp(-d * d / (width * width));
    sum.y += light * 0.011 / (d + 0.011) * exp(-d * 14.0);
    at = next * at;
  }
  return sum;
}

// Motes on lanes that run through the center. They light up as a moment of the voice passes them.
float motes(float r, float angle, float way, float pixel) {
  float lanes = 132.0;
  float lane = angle / TAU * lanes;
  float n = mod(floor(lane), lanes);
  // Steps of the golden ratio keep neighbors apart, so no two lanes run abreast.
  float own = n * 0.618034 + 0.25 * hash(n + 3.0);
  float step = 0.24;
  float along = r / step - way * uTravel + own;
  float far = (fract(along) - 0.5) * step;
  float side = (fract(lane) - 0.5 + 0.5 * (hash(n + 67.0) - 0.5)) / lanes * TAU * r;
  float near = hash(n + 41.0);
  float width = pixel * (0.75 + 0.6 * near);
  float streak = width * (1.3 + 2.6 * near);
  return exp(-side * side / (width * width) - far * far / (streak * streak)) * (0.12 + 0.88 * near * near);
}

void main() {
  float pixel = 2.0 / min(uCanvas.x, uCanvas.y);
  vec2 p = (gl_FragCoord.xy - 0.5 * uCanvas) * pixel;
  p += uLean * dot(p, uLean) * 0.07;
  float r = length(p);
  if (r > 1.0) { color = vec4(0.0); return; }
  float angle = atan(p.y, p.x);
  vec2 way = p / max(r, 1e-4);
  float loud = uLevel * (uIn + 0.35 * uOut);

  float ring = mix(0.68, 0.62, uFine) * (1.0 + 0.012 * uBreath - 0.035 * uIn * uLevel + 0.02 * uOut * uLevel);
  float swell = 0.5 + 0.27 * sin(angle * 2.0 + uPhase.z) + 0.23 * sin(angle * 3.0 - uPhase.z * 2.0 + 1.3);
  float voice = 0.5 + 0.5 * sin(angle * 5.0 + uPhase.z * 3.0) * sin(angle * 8.0 - uPhase.z * 4.0);
  float tube = mix(0.17, 0.088, uFine) * (0.28 + 0.72 * swell + loud * mix(0.45, 1.0, uFine) * (0.35 + 1.1 * voice) + 0.1 * uBreath);
  float off = r - ring;
  float lean = dot(way, uLean) * 0.028;

  // A broad light drifts around at rest; while thinking it narrows to a head with a tail, and its opposite.
  float behind = mod(uPhase.w - angle, TAU);
  float head = exp(-behind * 1.25) * smoothstep(0.0, 0.5, TAU - behind) + 1.0 - smoothstep(0.0, 0.5, TAU - behind);
  float other = mod(behind + 0.5 * TAU, TAU);
  float twin = exp(-other * 1.7) * smoothstep(0.0, 0.5, TAU - other) + 1.0 - smoothstep(0.0, 0.5, TAU - other);
  float broad = 0.5 + 0.5 * cos(angle - uPhase.w);
  float lit = mix(0.42 + 0.75 * broad * broad, mix(0.18, 0.34, uWhite) + 2.1 * head + 0.6 * twin, uChase);
  lit *= uStrong * (1.0 + 0.08 * uBreath + 0.6 * loud);

  // Cubed on black, where a plain fade still ends in a visible rim.
  float edge = pow(1.0 - smoothstep(0.7, 0.99, r), mix(3.0, 1.0, uWhite));

  vec2 threads = vec2(0.0);
  float limit = tube * 1.3 + 0.1;
  if (abs(off) < limit) {
    int count = uFine > 0.5 ? 18 : 4;
    threads = weave(off, r, angle, 3.0, uPhase.x, tube, lean, pixel, count, 5.0);
    // A few loose threads stray from the weave.
    if (uFine > 0.5) threads += 0.55 * weave(off, r, angle, 1.0, uPhase.y * 2.0, tube * 1.25 + 0.035, lean * 1.8, pixel, 5, 61.0);
    threads += 0.7 * weave(off, r, angle, -2.0, uPhase.y, tube * 0.8, lean, pixel, uFine > 0.5 ? 11 : 3, 29.0);
    threads.y *= (1.0 - smoothstep(limit - 0.07, limit, abs(off))) * edge;
    threads *= 1.0 - smoothstep(0.92, 1.0, r);
  }

  float far = abs(off);
  // Light falls off faster on black, where the eye picks up the faintest of it.
  float halo = exp(-far / mix(off > 0.0 ? 0.052 : 0.06, off > 0.0 ? 0.1 : 0.13, uWhite)) * edge;
  // Away from the threads the light evens out, or the head would throw a spoke through the center.
  float around = mix(0.55 * uStrong, lit, exp(-far * 9.0));
  float body = exp(-off * off / (tube * tube + 0.0008)) * edge;

  // What was said travels: in from the edge for the owner, out from the core for the answer.
  float going = moment(r * 1.02) * smoothstep(0.05, 0.34, r) * edge * uOut;
  float coming = moment((1.0 - r) * 1.5) * edge * smoothstep(ring - 0.1 - 0.42 * uLevel, ring + 0.06, r) * uIn;
  float clear = 1.0 - 0.85 * exp(-off * off / (tube * tube * 1.6 + 0.001));
  float moved = (going * motes(r, angle, 1.0, pixel) + coming * motes(r, angle, -1.0, pixel)) * clear;
  float wave = going * mix(0.2, 0.012, uFine) + coming * mix(0.16, 0.014, uFine);
  float core = (1.0 - uFine) * exp(-r * r / 0.018) * (0.55 + 0.3 * uOut * uLevel);

  float sharp = threads.x * lit * mix(0.95, 0.85, uFine) + moved * 1.45 * uFine + core * uStrong;
  float bed = threads.y * lit * mix(0.1, 0.085, uFine) + body * lit * 0.1;
  float soft = bed * mix(0.2, 0.8, uWhite) + halo * mix(0.02 + 0.075 * around, 0.07 + 0.14 * around, uWhite) + wave * mix(1.0, 3.0, uWhite);

  vec3 glow = uInk * (soft + sharp) + vec3(1.0) * pow(min(sharp, 1.6), 2.0) * 0.28;
  glow = 1.0 - exp(-glow * 1.35);
  vec3 shown = pow(glow, vec3(1.0 / 2.2));
  float light = max(shown.r, max(shown.g, shown.b));

  float dye = 1.0 - exp(-(sharp * 1.25 + soft * 0.62));
  vec3 ink = pow(uInk * mix(1.0, 0.72, dye), vec3(1.0 / 2.2)) * dye;

  color = mix(vec4(shown, light), vec4(ink, dye), uWhite);
  // Without this grain the soft falloff shows as bands.
  float grain = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) - 0.5;
  color = clamp(color + grain * min(color.a, 1.0 / 255.0), 0.0, 1.0);
}
`;
