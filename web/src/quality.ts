/**
 * How good the live screen's connection is, for the dot in the toolbar. From the browser's WebRTC statistics:
 * round-trip time to the relay and packets lost since the last sample. (Frame rate isn't used on its own: the
 * computer only sends frames when its screen changes, so a still screen at 1 fps is normal.)
 */

export interface Sample {
  fps: number | null
  kbps: number | null
  rttMs: number | null
  /** packets lost and received since the previous sample */
  lost: number
  received: number
}

export type Quality = 'good' | 'fair' | 'poor' | 'unknown'

export function lossPct(s: Pick<Sample, 'lost' | 'received'>): number {
  const total = s.lost + s.received
  return total > 0 ? (s.lost * 100) / total : 0
}

export function connection(s: Sample | null): Quality {
  if (!s || s.rttMs === null) return 'unknown'
  const loss = lossPct(s)
  if (s.rttMs > 400 || loss >= 10) return 'poor'
  if (s.rttMs > 150 || loss >= 2) return 'fair'
  return 'good'
}

export const QUALITY_TEXT: Record<Quality, string> = {
  good: 'Good connection',
  fair: 'Slow connection',
  poor: 'Poor connection',
  unknown: 'Measuring the connection…',
}

export function describe(s: Sample | null): string {
  if (!s) return ''
  const parts = [
    s.fps !== null ? `${Math.round(s.fps)} fps` : null,
    s.kbps !== null ? `${s.kbps} kbps` : null,
    s.rttMs !== null ? `${Math.round(s.rttMs)} ms` : null,
    s.lost + s.received > 0 ? `${lossPct(s).toFixed(1)}% lost` : null,
  ]
  return parts.filter(Boolean).join(' · ')
}

/** Picks the numbers out of a WebRTC stats report (inbound video + the nominated candidate pair). */
export function readStats(
  report: Iterable<Record<string, unknown>>,
  prev: { lost: number; received: number } | null,
): { fps: number | null; rttMs: number | null; lostTotal: number; receivedTotal: number; lost: number; received: number } {
  let fps: number | null = null
  let rttMs: number | null = null
  let lostTotal = 0
  let receivedTotal = 0
  for (const r of report) {
    if (r.type === 'inbound-rtp' && r.kind === 'video') {
      if (typeof r.framesPerSecond === 'number') fps = r.framesPerSecond
      lostTotal += typeof r.packetsLost === 'number' ? r.packetsLost : 0
      receivedTotal += typeof r.packetsReceived === 'number' ? r.packetsReceived : 0
    }
    if (r.type === 'candidate-pair' && r.nominated === true && r.state === 'succeeded') {
      if (typeof r.currentRoundTripTime === 'number' && r.currentRoundTripTime > 0) rttMs = r.currentRoundTripTime * 1000
    }
  }
  const lost = prev ? Math.max(0, lostTotal - prev.lost) : 0
  const received = prev ? Math.max(0, receivedTotal - prev.received) : 0
  return { fps, rttMs, lostTotal, receivedTotal, lost, received }
}
