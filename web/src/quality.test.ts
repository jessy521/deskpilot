import { describe as group, expect, it } from 'vitest'
import { connection, describe, lossPct, readStats } from './quality'

const s = (rttMs: number | null, lost = 0, received = 100) => ({ fps: 10, kbps: 500, rttMs, lost, received })

group('connection quality', () => {
  it('from round trip and loss', () => {
    expect(connection(null)).toBe('unknown')
    expect(connection(s(null))).toBe('unknown')
    expect(connection(s(60))).toBe('good')
    expect(connection(s(200))).toBe('fair')
    expect(connection(s(60, 3, 97))).toBe('fair')
    expect(connection(s(500))).toBe('poor')
    expect(connection(s(60, 15, 85))).toBe('poor')
    expect(lossPct({ lost: 0, received: 0 })).toBe(0)
  })

  it('reads a WebRTC report and loss since the last sample', () => {
    const report = [
      { type: 'inbound-rtp', kind: 'video', framesPerSecond: 12, packetsLost: 10, packetsReceived: 990 },
      { type: 'inbound-rtp', kind: 'audio', packetsLost: 99, packetsReceived: 1 },
      { type: 'candidate-pair', nominated: true, state: 'succeeded', currentRoundTripTime: 0.048 },
      { type: 'candidate-pair', nominated: false, state: 'succeeded', currentRoundTripTime: 0.9 },
    ]
    const first = readStats(report, null)
    expect(first).toMatchObject({ fps: 12, rttMs: 48, lost: 0, received: 0, lostTotal: 10, receivedTotal: 990 })
    const later = readStats(
      [{ ...report[0], packetsLost: 15, packetsReceived: 1085 }, report[2]],
      { lost: first.lostTotal, received: first.receivedTotal },
    )
    expect(later).toMatchObject({ lost: 5, received: 95 })
  })

  it('details text', () => {
    expect(describe(s(48, 1, 99))).toBe('10 fps · 500 kbps · 48 ms · 1.0% lost')
    expect(describe(null)).toBe('')
  })
})
