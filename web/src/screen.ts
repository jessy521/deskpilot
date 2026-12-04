/**
 * One LiveKit connection to a computer's room: its screen and sound, plus take-over input over the data
 * channel (topic `input`), as mobile/lib/features/screen/screen_controller.dart does.
 *
 * End-to-end encrypted: video and sound frames use the streaming session's media key (sent by the computer
 * over this browser's encrypted channel); input and its state replies are sealed with this browser's keys.
 */
import {
  ExternalE2EEKeyProvider,
  type RemoteAudioTrack,
  type RemoteTrack,
  type RemoteTrackPublication,
  type RemoteVideoTrack,
  Room,
  RoomEvent,
  Track,
} from 'livekit-client'
import type { PairKeys } from './e2ee'
import { readStats, type Sample } from './quality'

export interface ControlState {
  on: boolean
  allowed: boolean
  trusted: boolean
  /** Windows: the lock screen is up (unlocking is done from the phone, which holds the unlock key) */
  locked: boolean
  w: number
  h: number
}

export interface ScreenEvents {
  onVideo(track: RemoteVideoTrack | null): void
  onAudio(track: RemoteAudioTrack | null): void
  onState(s: ControlState): void
  onReconnecting(on: boolean): void
  /** Gone for good (LiveKit gave up, or no video for a while): the owner asks for a new stream. */
  onLost(why: string): void
}

const NO_VIDEO_MS = 8000
const te = new TextEncoder()
const td = new TextDecoder()

export class ScreenLink {
  private room: Room | null = null
  private keys: PairKeys
  private ev: ScreenEvents
  private sendChain: Promise<void> = Promise.resolve()
  private noVideo: ReturnType<typeof setTimeout> | undefined
  private lost = false
  private disposed = false
  private hasVideo = false
  state: ControlState = { on: false, allowed: true, trusted: true, locked: false, w: 16, h: 10 }

  constructor(keys: PairKeys, ev: ScreenEvents) {
    this.keys = keys
    this.ev = ev
  }

  async connect(url: string, token: string, mediaKey: string) {
    const keyProvider = new ExternalE2EEKeyProvider()
    await keyProvider.setKey(mediaKey)
    const worker = new Worker(new URL('livekit-client/e2ee-worker', import.meta.url), { type: 'module' })
    const room = new Room({ adaptiveStream: false, dynacast: true, e2ee: { keyProvider, worker } })
    room
      .on(RoomEvent.TrackSubscribed, (track: RemoteTrack, _pub: RemoteTrackPublication) => this.gotTrack(track))
      .on(RoomEvent.TrackUnsubscribed, (track: RemoteTrack) => {
        if (track.kind === Track.Kind.Video) {
          this.hasVideo = false
          this.ev.onVideo(null)
          this.expectVideo()
        } else this.ev.onAudio(null)
      })
      .on(RoomEvent.Reconnecting, () => this.ev.onReconnecting(true))
      .on(RoomEvent.Reconnected, () => {
        this.ev.onReconnecting(false)
        this.send({ t: 'hello' })
        if (!this.hasVideo) this.expectVideo()
      })
      .on(RoomEvent.Disconnected, () => this.gone('disconnected'))
      .on(RoomEvent.DataReceived, (data: Uint8Array, _p, _k, topic?: string) => void this.onData(data, topic))
      .on(RoomEvent.EncryptionError, () => this.gone('could not decrypt the screen'))
    await room.connect(url, token)
    await room.setE2EEEnabled(true)
    if (this.disposed) {
      await room.disconnect()
      return
    }
    this.room = room
    for (const p of room.remoteParticipants.values()) {
      for (const pub of p.trackPublications.values()) if (pub.track) this.gotTrack(pub.track as RemoteTrack)
    }
    this.send({ t: 'hello' }) // the computer answers with its screen size and control state
    if (!this.hasVideo) this.expectVideo()
  }

  private gotTrack(track: RemoteTrack) {
    if (track.kind === Track.Kind.Video) {
      this.hasVideo = true
      clearTimeout(this.noVideo)
      this.ev.onVideo(track as RemoteVideoTrack)
    } else if (track.kind === Track.Kind.Audio) {
      this.ev.onAudio(track as RemoteAudioTrack)
    }
  }

  /** In the room but no video: the computer isn't streaming to it (it stopped while we were away). */
  private expectVideo() {
    clearTimeout(this.noVideo)
    this.noVideo = setTimeout(() => {
      if (!this.hasVideo) this.gone('no video')
    }, NO_VIDEO_MS)
  }

  private gone(why: string) {
    if (this.disposed || this.lost) return
    this.lost = true
    this.ev.onLost(why)
  }

  private async onData(data: Uint8Array, topic?: string) {
    if (topic !== 'input_state') return
    try {
      const outer = JSON.parse(td.decode(data))
      if (outer.to !== this.keys.clientId) return // a copy for another device
      const m = await this.keys.openJson(String(outer.c), 'd2p', true)
      const w = Number(m.w)
      const h = Number(m.h)
      this.state = {
        on: m.on === true,
        allowed: m.allowed !== false,
        trusted: m.trusted !== false,
        locked: m.locked === true,
        w: w > 0 ? w : this.state.w,
        h: h > 0 ? h : this.state.h,
      }
      this.ev.onState(this.state)
    } catch {
      /* not ours, stale or replayed */
    }
  }

  /** One input event. Pointer moves are lossy (newest wins); everything else is reliable. Sealed in order,
   * so a click can't overtake the move before it. */
  send(event: Record<string, unknown>, reliable = true) {
    const lp = this.room?.localParticipant
    if (!lp) return
    this.sendChain = this.sendChain
      .then(async () => {
        const c = await this.keys.sealJson(event, 'p2d', true)
        await lp.publishData(te.encode(JSON.stringify({ f: this.keys.clientId, c })), { reliable, topic: 'input' })
      })
      .catch(() => {})
  }

  setControl(on: boolean) {
    this.send({ t: 'ctl', on })
  }

  private prevPackets: { lost: number; received: number } | null = null

  /** One sample of the screen's connection (frame rate, bitrate, round trip, loss), for the toolbar's dot. */
  async sample(): Promise<Sample | null> {
    for (const p of this.room?.remoteParticipants.values() ?? []) {
      for (const pub of p.videoTrackPublications.values()) {
        const t = pub.track as RemoteVideoTrack | undefined
        if (!t) continue
        const report = await t.getRTCStatsReport().catch(() => undefined)
        if (!report) return null
        const r = readStats(report.values() as Iterable<Record<string, unknown>>, this.prevPackets)
        this.prevPackets = { lost: r.lostTotal, received: r.receivedTotal }
        return { fps: r.fps, kbps: Math.round(t.currentBitrate / 1000), rttMs: r.rttMs, lost: r.lost, received: r.received }
      }
    }
    return null
  }

  async dispose() {
    this.disposed = true
    clearTimeout(this.noVideo)
    if (this.state.on) this.setControl(false)
    await this.sendChain
    await this.room?.disconnect()
  }
}
