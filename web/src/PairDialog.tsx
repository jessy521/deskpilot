import { useEffect, useRef, useState } from 'react'
import { Dialog } from './Dialog'
import { parsePairing } from './pair'

type Detector = new (o: object) => { detect(v: HTMLVideoElement): Promise<{ rawValue: string }[]> }

/** Pair this browser with a computer: paste the link from its Lapwing panel, or scan the code with a camera. */
export function PairDialog({ onClose }: { onClose: () => void }) {
  const [pasted, setPasted] = useState('')
  const [error, setError] = useState('')
  const [camera, setCamera] = useState(false)
  const canScan = !!(globalThis as { BarcodeDetector?: Detector }).BarcodeDetector

  function submit() {
    const raw = pasted.trim()
    if (!parsePairing(raw) || !raw.includes('#')) {
      setError('That isn’t a whole pairing link. Copy it again with Copy link in Lapwing on the computer.')
      return
    }
    // the pair page reads the fragment once and clears it from the address bar
    history.pushState(null, '', `/app/pair${raw.slice(raw.indexOf('#'))}`)
    location.reload()
  }

  return (
    <Dialog title="Pair with a computer" onClose={onClose}>
      <ol className="steps">
        <li>
          On the computer, open <strong>Lapwing</strong> → <strong>Devices</strong> → <strong>Pair a browser…</strong> and choose
          what this browser may do.
        </li>
        <li>Paste the link it shows, or scan its code with this computer's camera.</li>
      </ol>
      <form
        className="paste"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <input
          type="text"
          aria-label="Pairing link"
          placeholder="Paste the pairing link"
          value={pasted}
          onChange={(e) => {
            setPasted(e.target.value)
            setError('')
          }}
        />
        <button className="primary" disabled={!pasted.trim()}>
          Pair
        </button>
      </form>
      {error && <p className="error small">{error}</p>}
      {camera ? (
        <Scanner />
      ) : (
        canScan && (
          <button className="link" onClick={() => setCamera(true)}>
            Scan the code with the camera instead
          </button>
        )
      )}
      <div className="actions">
        <button onClick={onClose}>Close</button>
      </div>
    </Dialog>
  )
}

/** Reads the pairing QR with this computer's camera (Chrome and Edge have BarcodeDetector). */
function Scanner() {
  const video = useRef<HTMLVideoElement>(null)
  const [msg, setMsg] = useState('Hold the code from Lapwing up to the camera.')

  useEffect(() => {
    const D = (globalThis as { BarcodeDetector?: Detector }).BarcodeDetector
    if (!D) return
    let stream: MediaStream | undefined
    let timer: ReturnType<typeof setInterval> | undefined
    let stopped = false
    const detector = new D({ formats: ['qr_code'] })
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
            let sameSite = false
            try {
              sameSite = new URL(code.rawValue).origin === location.origin
            } catch {
              /* not a URL */
            }
            if (parsePairing(code.rawValue) && sameSite && code.rawValue.includes('/app/pair#')) {
              clearInterval(timer)
              location.assign(code.rawValue) // the pair page takes it from here
              return
            }
            setMsg('That code isn’t a Lapwing browser pairing code.')
          }
        }, 300)
      })
      .catch(() => setMsg('No camera, or access was refused. Paste the link instead.'))
    return () => {
      stopped = true
      clearInterval(timer)
      stream?.getTracks().forEach((t) => t.stop())
    }
  }, [])

  return (
    <div className="scanner">
      <video ref={video} muted playsInline />
      <p className="muted small">{msg}</p>
    </div>
  )
}
