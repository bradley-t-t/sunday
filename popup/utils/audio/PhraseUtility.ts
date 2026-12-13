// Cuts the mic's sound into phrases. Frames are 20 ms, and every length below is in frames.
const PAUSE = 35;        // 0.7 s of quiet ends a phrase
const LONGEST = 600;     // 12 s, the most that is sent at once
const LEAD = 15;         // kept from before the first sound, so a soft start isn't lost
const TAIL = 10;         // kept from the pause after the last one
const FEWEST = 11;       // less sound than this is a click and its ringing, not a word
const REACH = 100;       // how far back a full phrase looks for a quiet place to cut
const MEMORY = 150;      // the quietest frame of the last 3 s is the room's own noise
const QUIET_ROOM = 0.004;

// A sound has to stand out this far from the room's noise.
const loudFrom = (noise: number) => Math.max(0.008, noise * 2.5);

function levelOf(frame: Float32Array): number {
  let sum = 0;
  for (const s of frame) sum += s * s;
  return Math.sqrt(sum / frame.length);
}

// `hear` takes every frame as it comes and answers with its level; `end` gives up whatever is still held. `onPhrase` gets each
// phrase's samples, never one without a voice-like sound in it.
export function phraseCutter(onPhrase: (samples: Float32Array) => void) {
  const room: number[] = Array(MEMORY).fill(QUIET_ROOM);
  let frames: Float32Array[] = [], levels: number[] = [], loud: boolean[] = [];
  let isRest = false;   // what is held goes on from a phrase that was cut at its longest

  // What goes on from a cut phrase was speech already, so a last short word of it counts. Anything else
  // is judged by the quiet fifth of its own frames too: until the first 3 s are over the room's noise
  // isn't known, and steady noise would pass for a voice.
  const isSpoken = () => {
    if (isRest) return loud.includes(true);
    const from = loudFrom(levels.toSorted((a, b) => a - b)[Math.floor(levels.length / 5)] ?? 0);
    return levels.filter((level, i) => loud[i] && level > from).length >= FEWEST;
  };
  const send = (count: number) => {
    if (!isSpoken()) return;
    const kept = frames.slice(0, count), samples = new Float32Array(kept.reduce((n, f) => n + f.length, 0));
    let at = 0;
    for (const frame of kept) { samples.set(frame, at); at += frame.length; }
    onPhrase(samples);
  };
  const keep = (from: number) => { frames = frames.slice(from); levels = levels.slice(from); loud = loud.slice(from); };

  return {
    hear(frame: Float32Array): number {
      const level = levelOf(frame);
      room.shift();
      room.push(level);
      frames.push(frame);
      levels.push(level);
      loud.push(level > loudFrom(Math.min(...room)));
      const last = loud.lastIndexOf(true);
      if (last < 0) {
        if (frames.length >= PAUSE) isRest = false;
        if (!isRest) keep(Math.max(0, frames.length - LEAD));
      } else if (frames.length - 1 - last >= PAUSE) {
        send(last + 1 + TAIL);
        keep(frames.length - LEAD);
        isRest = false;
      } else if (frames.length >= LONGEST) {
        const tail = levels.slice(-REACH);
        const cut = frames.length - REACH + tail.indexOf(Math.min(...tail));
        isRest = isSpoken();
        send(cut);
        keep(cut);
      }
      return level;
    },
    end() {
      send(loud.lastIndexOf(true) + 1 + TAIL);
      keep(frames.length);
      isRest = false;
    },
  };
}
