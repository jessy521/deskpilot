// Lapwing voice input: hands the microphone's samples (mono, the context's own rate) to the page in small
// batches. The page downsamples to 16 kHz and makes a WAV file (voice.ts).
class Recorder extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0] && inputs[0][0]
    if (ch && ch.length) this.port.postMessage(ch.slice(0))
    return true
  }
}
registerProcessor('lapwing-recorder', Recorder)
