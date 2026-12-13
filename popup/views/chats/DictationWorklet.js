// Hands the mic's sound to the page in frames of 20 ms. Any message asks for what is left of the last
// frame, and null comes after it. A file of its own beside the page, because the
// page's content policy refuses a worklet from a blob: address.
const FRAME = 320;

class DictationWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Float32Array(FRAME);
    this.filled = 0;
    this.port.onmessage = () => {
      if (this.filled) this.port.postMessage(this.frame.slice(0, this.filled));
      this.port.postMessage(null);
      this.filled = 0;
    };
  }

  process([input]) {
    const samples = input[0];
    if (!samples) return true;
    for (const sample of samples) {
      this.frame[this.filled++] = sample;
      if (this.filled < FRAME) continue;
      this.port.postMessage(this.frame, [this.frame.buffer]);
      this.frame = new Float32Array(FRAME);
      this.filled = 0;
    }
    return true;
  }
}

registerProcessor("dictation", DictationWorklet);
