/**
 * P3.5: taps the recorder's mixed graph (mic, or the stereo merger: L = You, R = Others; after Mute) and hands
 * ~250 ms blocks of float32 PCM per channel to `onBlock`, at the context's sample rate. The MediaRecorder path
 * is untouched; this only listens. AudioWorklet first, ScriptProcessor as a fallback.
 */

export interface TapGraph {
  ctx: AudioContext;
  node: AudioNode;
  channels: 1 | 2;
}

export interface LiveTap {
  stop: () => void;
}

const WORKLET = `
class LiveTapProc extends AudioWorkletProcessor {
  constructor(o) { super(); this.n = o.processorOptions.channels; this.bufs = []; this.len = 0; this.flush = o.processorOptions.flush; }
  process(inputs) {
    const inp = inputs[0];
    if (inp && inp.length) {
      const block = [];
      for (let c = 0; c < this.n; c++) block.push(new Float32Array(inp[c] || inp[0]));
      this.bufs.push(block); this.len += block[0].length;
      if (this.len >= this.flush) {
        const out = [];
        for (let c = 0; c < this.n; c++) { const a = new Float32Array(this.len); let o = 0; for (const b of this.bufs) { a.set(b[c], o); o += b[c].length; } out.push(a); }
        this.port.postMessage(out, out.map((a) => a.buffer));
        this.bufs = []; this.len = 0;
      }
    }
    return true;
  }
}
registerProcessor("live-tap", LiveTapProc);
`;

const loaded = new WeakSet<AudioContext>();

const ADD_MODULE_TIMEOUT_MS = 3000;

export async function createLiveTap(g: TapGraph, onBlock: (blocks: Float32Array[], rate: number) => void): Promise<LiveTap> {
  const flush = Math.round(g.ctx.sampleRate * 0.25);
  // A muted sink keeps the tap pulled by the graph without making it audible.
  const sink = g.ctx.createGain();
  sink.gain.value = 0;
  sink.connect(g.ctx.destination);
  try {
    if (!g.ctx.audioWorklet) throw new Error("no AudioWorklet");
    if (!loaded.has(g.ctx)) {
      const url = URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" }));
      try {
        // addModule can hang without settling (seen in headless Chromium); don't let Live stall on it.
        await Promise.race([
          g.ctx.audioWorklet.addModule(url),
          new Promise((_, rej) => setTimeout(() => rej(new Error("AudioWorklet load timed out")), ADD_MODULE_TIMEOUT_MS)),
        ]);
      } finally {
        URL.revokeObjectURL(url);
      }
      loaded.add(g.ctx);
    }
    const node = new AudioWorkletNode(g.ctx, "live-tap", {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      channelCount: g.channels,
      channelCountMode: "explicit",
      channelInterpretation: "discrete",
      processorOptions: { channels: g.channels, flush },
    });
    node.port.onmessage = (e) => onBlock(e.data as Float32Array[], g.ctx.sampleRate);
    g.node.connect(node);
    node.connect(sink);
    return {
      stop: () => {
        node.port.onmessage = null;
        try {
          g.node.disconnect(node);
        } catch {
          /* already gone */
        }
        node.disconnect();
        sink.disconnect();
      },
    };
  } catch {
    // Fallback: ScriptProcessor (deprecated, still everywhere).
    const sp = g.ctx.createScriptProcessor(4096, g.channels, 1);
    let acc: Float32Array[][] = [], len = 0;
    sp.onaudioprocess = (e) => {
      const blk: Float32Array[] = [];
      for (let c = 0; c < g.channels; c++) blk.push(new Float32Array(e.inputBuffer.getChannelData(Math.min(c, e.inputBuffer.numberOfChannels - 1))));
      acc.push(blk);
      len += blk[0].length;
      if (len >= flush) {
        const out = Array.from({ length: g.channels }, (_, c) => {
          const a = new Float32Array(len);
          let o = 0;
          for (const b of acc) {
            a.set(b[c], o);
            o += b[c].length;
          }
          return a;
        });
        acc = [];
        len = 0;
        onBlock(out, g.ctx.sampleRate);
      }
    };
    g.node.connect(sp);
    sp.connect(sink);
    return {
      stop: () => {
        sp.onaudioprocess = null;
        try {
          g.node.disconnect(sp);
        } catch {
          /* already gone */
        }
        sp.disconnect();
        sink.disconnect();
      },
    };
  }
}
