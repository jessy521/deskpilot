import { describe, expect, it } from 'vitest'
import { base64, concat, downsample, encodeWav, MAX_SECONDS, RATE } from './voice'

describe('voice', () => {
  it('downsamples 48 kHz to 16 kHz by averaging', () => {
    const input = Float32Array.from({ length: 48 }, (_, i) => (i % 3 === 0 ? 0.3 : 0))
    const out = downsample(input, 48000)
    expect(out).toHaveLength(16)
    expect(out[0]).toBeCloseTo(0.1)
    expect(downsample(input, RATE)).toBe(input)
  })

  it('writes a valid 16-bit mono 16 kHz WAV', () => {
    const wav = encodeWav(Float32Array.from([0, 1, -1, 0.5]))
    const v = new DataView(wav.buffer)
    const str = (at: number) => String.fromCharCode(...wav.subarray(at, at + 4))
    expect([str(0), str(8), str(12), str(36)]).toEqual(['RIFF', 'WAVE', 'fmt ', 'data'])
    expect(v.getUint16(22, true)).toBe(1) // mono
    expect(v.getUint32(24, true)).toBe(16000)
    expect(v.getUint16(34, true)).toBe(16)
    expect(v.getUint32(40, true)).toBe(8)
    expect(wav.length).toBe(52)
    expect([v.getInt16(44, true), v.getInt16(46, true), v.getInt16(48, true)]).toEqual([0, 32767, -32768])
  })

  it('the longest recording fits the computer’s 2 MB limit', () => {
    const bytes = 44 + RATE * MAX_SECONDS * 2
    expect(bytes).toBeLessThan(2_000_000)
    // and the sealed, base64 message stays under the server's 4 MB
    expect(Math.ceil(bytes / 3) * 4 + 2000).toBeLessThan(4 << 20)
  })

  it('helpers', () => {
    expect(concat([Float32Array.from([1]), Float32Array.from([2, 3])])).toEqual(Float32Array.from([1, 2, 3]))
    expect(base64(Uint8Array.from([104, 105]))).toBe('aGk=')
  })
})
