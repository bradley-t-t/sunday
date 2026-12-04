"use strict";
// What Sunday is doing right now, worked out from the Core's live events. The answer is one of the
// Reactor's circumstances (components/drawings/ReactorParts.js) and the voice level it moves to.
globalThis.Circumstance = (() => {
  // How long each passing moment stays, in seconds, before what is under it shows again.
  const LASTS = { name: 0.45, interrupt: 0.8, news: 2.2, finished: 3, trouble: 6 };
  const FLASH = 1.4;                // all "finished" gets while the owner's turn is running out
  const TURN = 12;                  // how long the owner can answer without the name
  const KEEP = 40;                  // questions remembered
  const SETTLE = 3;                 // a question this fresh is left alone by a sync

  return class Circumstance {
    constructor(clock = () => performance.now() / 1000) {
      this.clock = clock;
      this.reachable = true;        // false once the Core has been out of reach a while
      this.muted = false;
      this.chats = [];
      this.asks = new Map();        // question id -> what it has come to
      this.now = null;              // the question on screen
      this.tasks = new Map();       // background operation id -> steps finished
      this.at = {};                 // when each passing moment last began
      this.turn = null;             // { from, seconds } while the owner may answer without the name
      this.clips = [];              // Sunday's voice as it plays: { id, from, step, v }
      this.you = { v: 0, at: -9 };
      this.lastId = null;
      this.made = 0;
    }

    ask(id) {
      let a = this.asks.get(id);
      if (!a) {
        a = { id, doing: "", heard: false, steps: 0, sounding: false, over: false, failed: false, at: 0 };
        this.asks.set(id, a);
        for (const [k, o] of this.asks) {
          if (this.asks.size <= KEEP) break;
          if (o !== this.now && o.over && !o.sounding) this.asks.delete(k);
        }
      }
      a.at = this.clock();
      return a;
    }

    moment(name) { this.at[name] = this.clock(); }

    // A question is over: the voice may still be finishing it.
    end(a, failed) {
      if (!a || a.over) return;
      a.over = true;
      a.failed = !!failed;
      if (!a.sounding) this.after(a);
    }

    after(a) {
      if (a.failed) this.moment("trouble");
      else if (a.steps) this.moment("finished");
      a.failed = false;
      a.steps = 0;
    }

    hush(id) { this.clips = id == null ? [] : this.clips.filter((c) => c.id !== id); }

    startTask(t) { if (!this.tasks.has(t.id)) this.tasks.set(t.id, 0); }
    endTask(id, well) { if (this.tasks.delete(id) && well && !String(id).startsWith("q-")) this.moment("finished"); }

    // What the Core says is so, on connecting and every so often after.
    sync(e) {
      if (Array.isArray(e.chats)) this.chats = e.chats;
      if (Array.isArray(e.active)) {
        const on = new Set(e.active.map((t) => t.id));
        for (const id of [...this.tasks.keys()]) if (!on.has(id)) this.endTask(id, false);
        for (const t of e.active) this.startTask(t);
      }
      if (Array.isArray(e.live)) {
        const live = new Set(e.live), playing = new Set(e.playing || []);
        for (const a of this.asks.values()) {
          if (this.clock() - a.at < SETTLE || live.has(a.id)) continue;
          if (a.sounding && !playing.has(a.id)) { a.sounding = false; this.hush(a.id); }
          a.over = true;
        }
      }
    }

    // The Core has been gone too long for anything it said to still hold.
    letGo() {
      this.tasks.clear();
      this.turn = null;
      this.hush();
      for (const a of this.asks.values()) { a.over = true; a.sounding = false; }
    }

    handle(e) {
      switch (e.type) {
        case "hello": this.muted = !!e.muted; this.sync(e); return;
        case "sync": this.sync(e); return;
        case "mute": this.muted = !!e.muted; return;
        case "chats": this.chats = Array.isArray(e.chats) ? e.chats : []; return;
        case "task":
          if (e.state === "start") this.startTask(e);
          else if (e.state === "update") this.tasks.set(e.id, (this.tasks.get(e.id) || 0) + 1);
          else if (e.state === "end") this.endTask(e.id, true);
          return;
        case "level": if (e.who === "you") this.you = { v: Number(e.v) || 0, at: this.clock() }; return;
        case "envelope": this.envelope(e); return;
        case "turn":
          if (e.on) this.turn = { id: e.id, from: this.clock(), seconds: Number(e.seconds) || TURN };
          else if (!this.turn || e.id == null || e.id === this.turn.id) this.turn = null;
          return;
      }
      const id = e.id ?? (e.type === "listening" || e.type === "announce" ? `local-${++this.made}` : this.lastId);
      if (id != null) this.lastId = id;
      this.question(e, id);
    }

    envelope(e) {
      const v = Array.isArray(e.v) ? e.v : [];
      if (!v.length) return;
      this.clips.push({ id: e.id, from: this.clock() + (Number(e.in) || 0), step: Number(e.step) || 0.05, v });
      if (this.clips.length > 60) this.clips.shift();
    }

    question(e, id) {
      switch (e.type) {
        case "listening": {
          const cut = e.cut || [...this.asks.values()].some((o) => o.sounding && o.id !== id);
          const a = this.now = this.ask(id);
          Object.assign(a, { doing: "you", heard: false, over: false, failed: false, steps: 0 });
          this.turn = null;
          if (cut) this.moment("interrupt");
          else if (e.named ?? !e.followup) this.moment("name");
          return;
        }
        case "partial": case "heard": {
          const a = this.now = this.ask(id);
          if (e.type === "partial" && a.heard) return;
          this.turn = null;
          a.heard = e.type === "heard";
          a.over = false;
          a.doing = a.heard ? "thinking" : "you";
          return;
        }
        case "status": {
          const a = this.now = this.ask(id);
          a.over = false;
          if (e.kind === "filler") return;
          if (e.kind === "tool") a.steps++;
          a.doing = e.kind === "tool" ? "working" : "thinking";
          return;
        }
        case "announce": {
          const a = this.now = this.ask(id);
          Object.assign(a, { doing: "talking", over: false, sounding: true });
          this.moment("news");
          return;
        }
        case "speaking": {
          const a = this.now = this.ask(id);
          Object.assign(a, { sounding: true, over: false });
          return;
        }
        case "spoken": {
          const a = this.asks.get(id);
          this.hush(id);
          if (!a) return;
          const was = a.sounding;
          a.sounding = false;
          if (was && a.over) this.after(a);
          return;
        }
        case "done": {
          const a = this.asks.get(id);
          if (e.interrupted || e.command === "stop" || e.command === "mute") {
            this.hush(id);
            if (a) { if (a.sounding) this.moment("interrupt"); a.sounding = false; a.steps = 0; }
          }
          this.end(a, e.error);
          return;
        }
        case "idle":
          if (e.id != null) this.end(this.asks.get(id));
          else for (const a of this.asks.values()) this.end(a);
      }
    }

    // How loud the voice is that the Reactor is moving to; null when nothing measured it.
    level(id) {
      const t = this.clock();
      if (id === "you") return t - this.you.at < 0.4 ? this.you.v : null;
      if (id !== "talking" && id !== "interrupt") return null;
      this.clips = this.clips.filter((c) => t < c.from + c.v.length * c.step + 0.5);
      let best = null;
      for (const c of this.clips) {
        const i = (t - c.from) / c.step;
        if (i < 0 || i >= c.v.length) continue;
        const a = c.v[Math.floor(i)], b = c.v[Math.min(c.v.length - 1, Math.floor(i) + 1)];
        best = Math.max(best ?? 0, a + (b - a) * (i % 1));
      }
      // Between two clips of the same answer the voice is quiet, not made up.
      return best ?? (this.clips.length ? 0 : null);
    }

    get waiting() { return this.chats.filter((c) => c && c.status === "waiting"); }
    get talking() { return [...this.asks.values()].some((a) => a.sounding); }

    // The one circumstance to show, the most pressing first.
    resolve() {
      const t = this.clock(), in_ = (m) => t - (this.at[m] ?? -99) < LASTS[m];
      const a = this.now && !this.now.over ? this.now : null;
      if (!this.reachable) return "offline";
      if (in_("interrupt")) return "interrupt";
      if (this.talking) return in_("news") ? "news" : "talking";
      if (this.muted) return "mic-off";
      if (a) {
        if (in_("name")) return "name";
        if (a.doing === "you" || a.doing === "thinking" || a.doing === "working") return a.doing;
      }
      if (in_("trouble")) return "trouble";
      if (in_("finished") && !(this.left > 0 && t - this.at.finished > FLASH)) return "finished";
      if (this.left > 0) return "your-turn";
      if (this.waiting.length) return "needs-you";
      if (this.running) return "working";
      return "ready";
    }

    // Seconds left to answer without the name.
    get left() { return this.turn ? this.turn.seconds - (this.clock() - this.turn.from) : 0; }

    // Background operations, leaving out the ones that are only the question already on screen.
    get running() { return [...this.tasks.keys()].filter((id) => !(String(id).startsWith("q-") && this.asks.has(String(id).slice(2)))).length; }

    // Lights for what is running, segments for the steps it has finished.
    get work() {
      const steps = [...this.tasks.values()].reduce((n, v) => n + v, 0);
      return { ops: Math.max(1, Math.min(3, this.running)), done: (this.now && !this.now.over ? this.now.steps : 0) + steps };
    }
  };
})();
