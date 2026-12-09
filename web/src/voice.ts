/**
 * Voice input for the chat: record from the microphone, make a 16 kHz mono WAV in the page, and send it to the
 * computer to turn into text (`voice.transcribe`, the same as the phone; end-to-end encrypted). WAV because both
 * of the computer's transcribers take it (Whisper and Gemini; Gemini doesn't take WebM).
 *
 * At most MAX_SECONDS: 55 s of 16-bit 16 kHz audio is ~1.8 MB, under the computer's 2 MB limit and the server's
 * 4 MB message limit (base64 and sealing included).
 */

export const RATE = 16000
export const MAX_SECONDS = 55

/** Averages each output sample over the input samples it covers (a simple low-pass before decimating). */
export function downsample(input: Float32Array, fromRate: number, toRate = RATE): Float32Array {
  if (fromRate === toRate) return input
  const ratio = fromRate / toRate
  const out = new Float32Array(Math.floor(input.length / ratio))
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio)
    const end = Math.min(input.length, Math.floor((i + 1) * ratio))
    let sum = 0
    for (let j = start; j < end; j++) sum += input[j]
    out[i] = end > start ? sum / (end - start) : 0
  }
  return out
}

/** 16-bit PCM WAV (RIFF) from samples in [-1, 1]. */
export function encodeWav(samples: Float32Array, rate = RATE): Uint8Array<ArrayBuffer> {
  const data = samples.length * 2
  const buf = new ArrayBuffer(44 + data)
  const v = new DataView(buf)
  const text = (at: number, s: string) => [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)))
  text(0, 'RIFF')
  v.setUint32(4, 36 + data, true)
  text(8, 'WAVE')
  text(12, 'fmt ')
  v.setUint32(16, 16, true) // fmt chunk size
  v.setUint16(20, 1, true) // PCM
  v.setUint16(22, 1, true) // mono
  v.setUint32(24, rate, true)
  v.setUint32(28, rate * 2, true) // bytes per second
  v.setUint16(32, 2, true) // block align
  v.setUint16(34, 16, true) // bits per sample
  text(36, 'data')
  v.setUint32(40, data, true)
  for (let i = 0; i < samples.length; i++) {
    const x = Math.max(-1, Math.min(1, samples[i]))
    v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true)
  }
  return new Uint8Array(buf)
}

export function concat(parts: Float32Array[]): Float32Array {
  const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0))
  let at = 0
  for (const p of parts) {
    out.set(p, at)
    at += p.length
  }
  return out
}

export function base64(bytes: Uint8Array): string {
  let s = ''
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(s)
}

/** One recording. start() asks for the microphone; stop() releases it and returns the WAV. */
export class Recording {
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private parts: Float32Array[] = []
  private length = 0
  private rate = 48000
  private timer: ReturnType<typeof setTimeout> | undefined
  /** Called when the time limit stops the recording by itself. */
  onLimit: () => void = () => {}

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    })
    this.ctx = new AudioContext()
    this.rate = this.ctx.sampleRate
    await this.ctx.audioWorklet.addModule(`${import.meta.env.BASE_URL}recorder-worklet.js`)
    const source = this.ctx.createMediaStreamSource(this.stream)
    const node = new AudioWorkletNode(this.ctx, 'lapwing-recorder')
    node.port.onmessage = (e: MessageEvent<Float32Array>) => {
      if (this.length >= this.rate * MAX_SECONDS) return
      this.parts.push(e.data)
      this.length += e.data.length
    }
    source.connect(node) // not to the speakers: nothing is played back
    this.timer = setTimeout(() => this.onLimit(), MAX_SECONDS * 1000)
  }

  /** The WAV so far (empty if nothing was recorded), with the microphone released. */
  async stop(): Promise<Uint8Array<ArrayBuffer>> {
    clearTimeout(this.timer)
    this.stream?.getTracks().forEach((t) => t.stop())
    await this.ctx?.close().catch(() => {})
    this.stream = null
    this.ctx = null
    const samples = downsample(concat(this.parts), this.rate).subarray(0, RATE * MAX_SECONDS)
    this.parts = []
    return samples.length ? encodeWav(samples) : new Uint8Array()
  }

  cancel() {
    void this.stop()
  }
}
