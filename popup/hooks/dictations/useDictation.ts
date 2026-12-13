import { useCallback, useEffect, useRef, useState } from "react";
import { phraseCutter } from "@/utils/audio/PhraseUtility";
import { wavOf } from "@/utils/audio/WAVUtility";

const RATE = 16000;
const START_MS = 10000;   // the longest the microphone is given to bring its first sound
const LAST_MS = 1500;     // the longest the recorder is given to hand over its last sound
const SILENT = 25;        // frames of 20 ms: a recorder just connected gives a few empty ones, a muted microphone nothing else

export type DictationPhase = "off" | "starting" | "listening" | "finishing";
export type DictationTrouble = "refused" | "missing" | "unrecorded" | "unheard" | "unreachable";

interface Session {
  trouble: DictationTrouble | null;
  ended: Promise<void>;       // settles when the recording should stop
  end: () => void;
  isEnding: boolean;
  isHeard: boolean;           // some words came back
  sent: Promise<void>;        // settles when every phrase so far has come back
  placed: Promise<void>;      // settles when its words are in the field too
  done: Promise<void>;        // settles when all of that is over and another can start
}

// Records the microphone and has each phrase written down, one at a time and in order. `onWords` gets a
// phrase's words, and the next words wait until it has placed them. The wake word is held from the
// start until the last phrase is back, however long its words take to be placed.
export function useDictation(onWords: (words: string) => void | Promise<void>) {
  const [phase, setPhase] = useState<DictationPhase>("off");
  const [trouble, setTrouble] = useState<DictationTrouble | null>(null);
  const [waiting, setWaiting] = useState(0);
  const session = useRef<Session>(null);
  const loudness = useRef(0);
  const heard = useRef(onWords);
  heard.current = onWords;

  const level = useCallback(() => loudness.current, []);
  const dismiss = useCallback(() => setTrouble(null), []);

  // Stops recording. Settles with whether everything that was said has been written down, which it has
  // when nothing was said.
  const stop = useCallback(async () => {
    const own = session.current;
    own?.end();
    await own?.done;
    return !own?.trouble || own.trouble === "unheard";
  }, []);

  const start = useCallback(() => {
    if (session.current) return;
    let settle = () => {};
    const own: Session = {
      trouble: null, isEnding: false, isHeard: false, sent: Promise.resolve(), placed: Promise.resolve(), done: Promise.resolve(),
      ended: new Promise((done) => { settle = done; }),
      end: () => { own.isEnding = true; settle(); },
    };
    session.current = own;
    setTrouble(null);
    setPhase("starting");

    // After one phrase is lost the rest are let go, so no words land after a gap.
    const send = (samples: Float32Array) => {
      setWaiting((n) => n + 1);
      const words = own.sent.then(async () => {
        if (own.trouble === "unreachable") return "";
        return (await window.chat.dictate(wavOf(samples, RATE))).text;
      }).catch(() => {
        own.trouble = "unreachable";
        own.end();
        return "";
      });
      own.sent = words.then(() => {});
      own.placed = own.placed.then(async () => {
        const text = await words;
        if (!text) return;
        own.isHeard = true;
        await heard.current(text);
      }).finally(() => setWaiting((n) => n - 1));
    };
    own.done = record(own, send, (rms) => { loudness.current = loudnessOf(rms); }, setPhase).finally(() => {
      loudness.current = 0;
      session.current = null;
      setPhase("off");
      setTrouble(own.trouble);
    });
  }, []);

  useEffect(() => {
    const onHide = () => { if (document.hidden) void stop(); };
    document.addEventListener("visibilitychange", onHide);
    return () => { document.removeEventListener("visibilitychange", onHide); void stop(); };
  }, [stop]);

  return { phase, trouble, isBehind: phase === "finishing" || waiting > 1, level, start, stop, dismiss };
}

async function record(own: Session, send: (samples: Float32Array) => void, onLevel: (rms: number) => void, onPhase: (phase: DictationPhase) => void) {
  const cutter = phraseCutter(send);
  let mic: Promise<MediaStream> | undefined, context: AudioContext | undefined, isHeld = false, isBegun = false;
  try {
    if (!(await window.chat.micAccess())) { own.trouble = "refused"; return; }
    if (own.isEnding) return;
    window.chat.dictating(true);
    isHeld = true;
    const late = new Promise<void>((done) => setTimeout(done, START_MS));
    mic = navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
    context = new AudioContext({ sampleRate: RATE });
    const opened = await Promise.race([Promise.all([mic, context.audioWorklet.addModule("DictationWorklet.js")]), own.ended, late]);
    if (!opened) return;
    const [stream] = opened;
    const tap = new AudioWorkletNode(context, "dictation", { numberOfOutputs: 0 });
    let begin = () => {}, empty = () => {}, frames = 0;
    const begun = new Promise<void>((done) => { begin = done; }), emptied = new Promise<void>((done) => { empty = done; });
    tap.port.onmessage = ({ data }: MessageEvent<Float32Array | null>) => {
      if (!data) { empty(); return; }
      const rms = cutter.hear(data);
      onLevel(rms);
      if (isBegun || own.isEnding || (!rms && ++frames < SILENT)) return;
      isBegun = true;
      onPhase("listening");
      begin();
    };
    context.createMediaStreamSource(stream).connect(tap);
    stream.getAudioTracks()[0].addEventListener("ended", () => { own.trouble ??= "missing"; own.end(); });
    await Promise.race([begun, own.ended, late]);
    if (isBegun) await own.ended;
    onPhase("finishing");
    // The last word may still be on its way here.
    tap.port.postMessage(null);
    await Promise.race([emptied, new Promise((done) => setTimeout(done, LAST_MS))]);
    tap.port.close();
  } catch (e) {
    own.trouble ??= e instanceof DOMException && e.name === "NotAllowedError" ? "refused" : "missing";
  } finally {
    void mic?.then((stream) => stream.getTracks().forEach((track) => track.stop()), () => {});   // it may open only now
    void context?.close();
    onPhase("finishing");
    cutter.end();
    await own.sent;
    if (isHeld) window.chat.dictating(false);
    await own.placed;
    if (!own.isHeard) own.trouble ??= isBegun ? "unheard" : "unrecorded";
  }
}

// 0 at a whisper's level and 1 at a raised voice, in steps the ear hears as even.
const loudnessOf = (rms: number) => Math.min(1, Math.max(0, (20 * Math.log10(rms + 1e-6) + 52) / 40));
