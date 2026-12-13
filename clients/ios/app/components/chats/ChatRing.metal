// Shipped as text and compiled on the phone (ChatRing.swift), so no build needs the Metal toolchain.
#include <metal_stdlib>
using namespace metal;

// The same fields in the same order as RingUniforms in ChatRing.swift.
struct Uniforms {
    float2 size;        // pixels
    float scale;        // pixels in a point
    float turn;         // radians the light has run
    float sway;         // the clock the strands drift on
    float level;        // the voice, 0 to 1
    float thinking;     // how much of each activity shows, 0 to 1
    float writing;
    float dictating;
    float dark;         // 1 on black, 0 on white
};

struct Corner { float4 position [[position]]; };

vertex Corner ringVertex(uint i [[vertex_id]]) {
    float2 at = float2((i << 1) & 2, i & 2);
    return { float4(at * 2 - 1, 0, 1) };
}

// A light that runs around the ring with a tail behind it.
static float comet(float angle, float head, float tail) {
    float behind = fract((head - angle) / (2 * M_PI_F));
    return exp(-behind * tail) + exp(-(1 - behind) * 60);
}

fragment float4 ringFragment(Corner in [[stage_in]], constant Uniforms &u [[buffer(0)]]) {
    float half_ = 0.5 * min(u.size.x, u.size.y);
    float2 p = (in.position.xy - 0.5 * u.size) / half_;
    p.y = -p.y;
    float r = length(p), a = atan2(p.y, p.x);
    // Small rings have few pixels, so they get fewer waves and steadier strands, and are even at rest:
    // one bright arc on a small ring reads as loading.
    float big = smoothstep(30, 120, half_ / u.scale);
    float pixel = 1 / half_;

    float breath = sin(u.sway * 0.8);
    float radius = 0.74 + 0.008 * breath + 0.035 * u.level * u.dictating;
    float spread = mix(0.042, 0.026, big) * (1 + 0.15 * breath) + 0.012 * u.thinking + 0.010 * u.writing;
    float voice = u.dictating * (0.012 + 0.115 * u.level);

    float line = 0, glow = 0;
    for (int i = 0; i < 6; i++) {
        float n = float(i), side = i % 2 ? 1.0 : -1.0;
        float t = u.sway * (0.32 + 0.05 * n) * side;
        float wave = 0.55 * sin(2 * a + t + n * 1.05)
                   + 0.30 * sin(3 * a - t * 1.3 + n * 2.1)
                   + 0.15 * big * sin(5 * a + t * 1.7 + n * 0.7);
        float spoken = sin(5 * a + u.sway * 2.6 * side + n * 0.9) * (0.6 + 0.4 * sin(2 * a - u.sway * 1.1 + n));
        spoken += 0.45 * big * sin(11 * a - u.sway * 3.4 * side + n * 1.9);
        float d = abs(r - radius - spread * wave - voice * spoken * (0.45 + 0.11 * n));

        // The strands take turns being bright, so the braid never reads as six equal circles.
        float share = 0.55 + 0.45 * sin(a + n * 1.047 + t * 0.8);
        float thick = max(0.0042, mix(0.45, 0.62, big) * pixel * u.scale);
        line += share * smoothstep(thick + 1.5 * pixel, thick * 0.35, d) * mix(0.75, 0.62, big);
        glow += share * exp(-d / mix(0.085, 0.034, big)) * 0.16;
    }

    float drift = pow(0.5 + 0.5 * cos(a - u.turn), 5);
    float rest = mix(0.80, 0.42, big) + 0.75 * big * drift;
    float chase = 0.22 + 1.25 * max(comet(a, u.turn, 5), 0.8 * comet(a, u.turn + M_PI_F, 7));
    float flow = 0.62 + 0.55 * pow(0.5 + 0.5 * sin(3 * a - 3 * u.turn), 2);
    float heard = 0.70 + 0.65 * u.level;
    float still = saturate(1 - u.thinking - u.writing - u.dictating);
    float light = rest * still + chase * u.thinking + flow * u.writing + heard * u.dictating;

    float3 ink = mix(float3(0.07, 0.08, 0.10), float3(0.94, 0.96, 1.0), u.dark);
    float3 violet = mix(float3(0.416, 0.204, 0.875), float3(0.663, 0.455, 1.0), u.dark);
    float3 blue = mix(float3(0.078, 0.341, 0.910), float3(0.231, 0.510, 1.0), u.dark);
    float3 cyan = mix(float3(0.0, 0.569, 0.710), float3(0.247, 0.863, 1.0), u.dark);
    float3 color = ink * still + violet * u.thinking + blue * u.writing + cyan * u.dictating;

    float tinted = 1 - still;
    // Ink has no glow of its own on white: there it would read as a smudge.
    glow *= mix(mix(0.22, 0.62, tinted), mix(0.75, 1.15, tinted), u.dark);
    // Room light: what the ring throws inward, only on black.
    float inside = u.dark * big * exp(-max(radius - r, 0.0) * 6.5) * step(r, radius) * mix(0.030, 0.075, tinted);

    float edge = smoothstep(1.0, 0.90, r);
    float amount = (line + glow) * light * edge + inside * light;
    float alpha = 1 - exp(-amount * 1.35);
    // Where strands cross on black the light is hottest, and goes to white.
    color = mix(color, float3(1), u.dark * 0.55 * smoothstep(0.9, 2.2, line * light));
    // A little grain, so the glow doesn't show steps.
    float grain = fract(sin(dot(in.position.xy, float2(12.9898, 78.233))) * 43758.5453) - 0.5;
    alpha = saturate(alpha + grain * (1.6 / 255.0) * step(0.004, alpha));
    return float4(color * alpha, alpha);
}
