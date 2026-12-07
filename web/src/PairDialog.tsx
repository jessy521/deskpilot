import { useEffect, useRef, useState } from 'react'
import { Dialog } from './Dialog'
import { parsePairing, scannedPairing } from './pair'

type Detector = new (o: object) => { detect(v: HTMLVideoElement): Promise<{ rawValue: string }[]> }

/** Pair this browser with a computer: paste the link from its Lapwing panel, or scan the code with a camera. */
export function PairDialog({ onClose }: { onClose: () => void }) {
  const [pasted, setPasted] = useState('')
  const [error, setError] = useState('')
  const [camera, setCamera] = useState(false)
  const canScan = !!navigator.mediaDevices?.getUserMedia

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

type Decode = (video: HTMLVideoElement) => Promise<string[]>

/** The browser's own QR reader where it really reads QR codes (Chrome and Edge on Mac, Android), else the bundled
 * one (Windows, Firefox, Safari), loaded only now. */
async function qrDecoder(): Promise<Decode> {
  const D = (globalThis as { BarcodeDetector?: Detector & { getSupportedFormats?: () => Promise<string[]> } }).BarcodeDetector
  const formats = D?.getSupportedFormats ? await D.getSupportedFormats().catch(() => [] as string[]) : []
  if (D && formats.includes('qr_code')) {
    const detector = new D({ formats: ['qr_code'] })
    return async (v) => (await detector.detect(v).catch(() => [])).map((c) => c.rawValue)
  }
  const { default: jsQR } = await import('jsqr')
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  return async (v) => {
    if (!ctx || !v.videoWidth) return []
    // at most 960 px wide: plenty for a code on a screen, and quick to scan
    const scale = Math.min(1, 960 / v.videoWidth)
    canvas.width = Math.round(v.videoWidth * scale)
    canvas.height = Math.round(v.videoHeight * scale)
    ctx.drawImage(v, 0, 0, canvas.width, canvas.height)
    const img = ctx.getImageData(0, 0, canvas.width, canvas.height)
    const found = jsQR(img.data, img.width, img.height, { inversionAttempts: 'attemptBoth' })
    return found ? [found.data] : []
  }
}

/** Reads the pairing QR from the computer's screen with this computer's camera. */
function Scanner() {
  const video = useRef<HTMLVideoElement>(null)
  const [msg, setMsg] = useState('Starting the camera…')

  useEffect(() => {
    let stream: MediaStream | undefined
    let timer: ReturnType<typeof setInterval> | undefined
    let stopped = false
    let busy = false
    Promise.all([
      navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1280 }, height: { ideal: 720 } } }),
      qrDecoder(),
    ])
      .then(([s, decode]) => {
        stream = s
        if (stopped || !video.current) return
        video.current.srcObject = s
        void video.current.play()
        setMsg('Hold the code from Lapwing on the other computer up to this camera. Closer is better.')
        timer = setInterval(async () => {
          if (busy || !video.current) return
          busy = true
          try {
            for (const raw of await decode(video.current)) {
              const fields = scannedPairing(raw, location.origin)
              if (fields) {
                clearInterval(timer)
                setMsg('Found it. Pairing…')
                // the pair page reads the fragment once and clears it from the address bar
                history.pushState(null, '', `/app/pair${fields}`)
                location.reload()
                return
              }
              setMsg(
                raw.startsWith('lapwing://')
                  ? 'That\u2019s the code for pairing a phone. On the computer choose Devices \u2192 Pair a browser\u2026 instead.'
                  : 'That code isn\u2019t a Lapwing browser pairing code.',
              )
            }
          } finally {
            busy = false
          }
        }, 250)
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
