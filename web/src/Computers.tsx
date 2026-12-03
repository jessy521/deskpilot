import { useCallback, useEffect, useRef, useState } from 'react'
import { type Device, devices, signOut } from './api'
import { go } from './App'
import { parsePairing } from './pair'
import { forgetEverything, pairedIds } from './store'

function status(d: Device): [string, string] {
  if (d.online) return ['ok', 'Online']
  if (d.asleep) return ['warn', 'Asleep']
  return ['off', 'Offline']
}

export default function Computers() {
  const [list, setList] = useState<Device[] | null>(null)
  const [paired, setPaired] = useState<Set<string>>(new Set())
  const [error, setError] = useState('')
  const [scanning, setScanning] = useState(false)

  const load = useCallback(async () => {
    try {
      const [ds, ids] = await Promise.all([devices(), pairedIds()])
      setList(ds)
      setPaired(new Set(ids))
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }, [])

  useEffect(() => {
    void load()
    const t = setInterval(load, 15_000)
    return () => clearInterval(t)
  }, [load])

  async function leave(forget: boolean) {
    if (forget) {
      if (!confirm('Forget this browser? It will need pairing again with every computer.')) return
      await forgetEverything()
    }
    signOut()
  }

  return (
    <main className="shell">
      <header className="bar">
        <h1 className="brand">Lapwing</h1>
        <div className="spacer" />
        <button onClick={() => setScanning(true)}>Pair with a computer</button>
        <button onClick={() => leave(false)}>Sign out</button>
      </header>
      {error && <p className="error">{error}</p>}
      {scanning && <Scanner onClose={() => setScanning(false)} />}
      <h2 className="group-title">Your computers</h2>
      <div className="group">
        {list === null ? (
          <div className="row muted">Loading…</div>
        ) : list.length === 0 ? (
          <div className="row muted">No computers on this account yet. Install Lapwing on a computer and pair it.</div>
        ) : (
          list.map((d) => {
            const [kind, label] = status(d)
            const mine = paired.has(d.id)
            return (
              <div className="row" key={d.id}>
                <div className="label">
                  <div>{d.name}</div>
                  <div className="sub">
                    {mine
                      ? `${d.os === 'darwin' ? 'Mac' : d.os === 'windows' ? 'Windows' : d.os}`
                      : 'Not paired with this browser yet: on that computer open Lapwing → Devices → Pair a browser…'}
                  </div>
                </div>
                <span className={`status ${kind}`}>{label}</span>
                <button className="primary" disabled={!mine} onClick={() => go(`/c/${d.id}`)}>
                  Open
                </button>
              </div>
            )
          })
        )}
      </div>
      <p className="muted small">
        Everything between this browser and your computers is end-to-end encrypted.{' '}
        <button className="link" onClick={() => leave(true)}>
          Sign out and forget this browser
        </button>
      </p>
    </main>
  )
}

/** Reads the pairing QR from the computer's screen with this computer's camera (Chrome and Edge). */
function Scanner({ onClose }: { onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null)
  const [msg, setMsg] = useState('Or hold the code up to the camera.')
  const Detector = (globalThis as { BarcodeDetector?: new (o: object) => { detect(v: HTMLVideoElement): Promise<{ rawValue: string }[]> } }).BarcodeDetector

  useEffect(() => {
    if (!Detector) return
    let stream: MediaStream | undefined
    let timer: ReturnType<typeof setInterval> | undefined
    let stopped = false
    const detector = new Detector({ formats: ['qr_code'] })
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: 'environment' } })
      .then((s) => {
        stream = s
        if (stopped || !video.current) return
        video.current.srcObject = s
        void video.current.play()
        timer = setInterval(async () => {
          if (!video.current) return
          for (const code of await detector.detect(video.current).catch(() => [])) {
            const link = parsePairing(code.rawValue)
            let sameSite = false
            try {
              sameSite = new URL(code.rawValue).origin === location.origin
            } catch {
              /* not a URL */
            }
            if (link && sameSite && code.rawValue.includes('/app/pair#')) {
              clearInterval(timer)
              location.assign(code.rawValue) // the pair page takes it from here
              return
            }
            setMsg('That code isn’t a Lapwing browser pairing code.')
          }
        }, 300)
      })
      .catch(() => setMsg('No camera, or access was refused. Open the pairing link instead.'))
    return () => {
      stopped = true
      clearInterval(timer)
      stream?.getTracks().forEach((t) => t.stop())
    }
  }, [Detector])

  const [pasted, setPasted] = useState('')
  const [pasteError, setPasteError] = useState('')
  function submitPasted() {
    const raw = pasted.trim()
    if (!parsePairing(raw)) {
      setPasteError('That isn\u2019t a whole pairing link. Copy it again with Copy link in Lapwing on the computer.')
      return
    }
    // the pair page reads the fragment from memory, so go there with it
    history.pushState(null, '', `/app/pair${raw.slice(raw.indexOf('#'))}`)
    location.reload()
  }

  return (
    <div className="card scanner">
      <p>
        On the computer, open Lapwing → Devices → <strong>Pair a browser…</strong>, then paste its link here or scan its
        code with this computer's camera.
      </p>
      <div className="paste">
        <input type="text" placeholder="Paste the pairing link" value={pasted} onChange={(e) => setPasted(e.target.value)} />
        <button className="primary" disabled={!pasted.trim()} onClick={submitPasted}>
          Pair
        </button>
      </div>
      {pasteError && <p className="error">{pasteError}</p>}
      {Detector ? (
        <video ref={video} muted playsInline />
      ) : (
        <p className="muted small">This browser can't read codes with the camera; use the link.</p>
      )}
      <p className="muted">{msg}</p>
      <button onClick={onClose}>Close</button>
    </div>
  )
}
