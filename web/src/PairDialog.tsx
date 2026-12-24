import { useEffect, useRef, useState } from 'react'
import { renderSVG } from 'uqr'
import { ApiError, createIntro, waitIntro } from './api'
import { usePhone } from './device'
import { Dialog } from './Dialog'
import { identity } from './store'
import { acceptIntro, browserName, introLink, parsePairing, scannedPairing } from './pair'

type Detector = new (o: object) => { detect(v: HTMLVideoElement): Promise<{ rawValue: string }[]> }

/** Pair this browser with a computer: at the computer (its link or code), or by having the phone add it. */
export function PairDialog({ onClose }: { onClose: () => void }) {
  const [way, setWay] = useState<'computer' | 'phone'>('computer')
  const phone = usePhone() // this is the phone: nothing to scan its own screen with
  return (
    <Dialog title="Pair with a computer" onClose={onClose}>
      {!phone && <div className="segmented pair-way" role="tablist">
        <button role="tab" aria-selected={way === 'computer'} className={way === 'computer' ? 'on' : ''} onClick={() => setWay('computer')}>
          At the computer
        </button>
        <button role="tab" aria-selected={way === 'phone'} className={way === 'phone' ? 'on' : ''} onClick={() => setWay('phone')}>
          Use my phone
        </button>
      </div>}
      {way === 'computer' ? <AtTheComputer onClose={onClose} /> : <WithPhone onClose={onClose} />}
    </Dialog>
  )
}

/** The phone vouches for this browser: it scans this QR and asks each of its computers to add it
 * (docs/superpowers/specs/2026-12-09-pair-browser-with-phone-design.md). The secret stays in this page. */
function WithPhone({ onClose }: { onClose: () => void }) {
  const [svg, setSvg] = useState('')
  const [added, setAdded] = useState<string[]>([])
  const [note, setNote] = useState('')
  const [phase, setPhase] = useState<'starting' | 'waiting' | 'expired' | 'failed'>('starting')
  const [round, setRound] = useState(0) // "Make a new code" starts again

  useEffect(() => {
    let gone = false
    const secret = crypto.getRandomValues(new Uint8Array(16))
    setPhase('starting')
    setNote('')
    ;(async () => {
      try {
        const me = await identity()
        const { id } = await createIntro()
        if (gone) return
        const server = (import.meta.env.DEV && import.meta.env.VITE_LAPWING_SERVER) || location.origin
        setSvg(renderSVG(introLink(server, id, me.pub, secret, browserName()), { border: 2 }))
        setPhase('waiting')
        let after = 0
        while (!gone) {
          let answers
          try {
            ;({ answers } = await waitIntro(id, after))
          } catch (e) {
            if (e instanceof ApiError && e.status === 404) return setPhase('expired')
            if (gone) return
            await new Promise((r) => setTimeout(r, 3000)) // offline for a moment: keep waiting
            continue
          }
          after += answers.length
          for (const a of answers) {
            try {
              const name = await acceptIntro(a, id, secret)
              if (!gone) setAdded((list) => (list.includes(name) ? list : [...list, name]))
            } catch (e) {
              if (!gone) setNote((e as Error).message)
            }
          }
        }
      } catch (e) {
        if (!gone) {
          setPhase('failed')
          setNote((e as Error).message)
        }
      } finally {
        secret.fill(0)
      }
    })()
    return () => {
      gone = true
    }
  }, [round])

  return (
    <>
      <ol className="steps">
        <li>
          On your phone, open <strong>Lapwing</strong> → <strong>⋮</strong> → <strong>Add a browser</strong>.
        </li>
        <li>Scan this code, and choose the computers this browser may reach. It gets the same access as your phone.</li>
      </ol>
      {phase === 'waiting' && <div className="intro-qr" aria-label="Code for your phone" dangerouslySetInnerHTML={{ __html: svg }} />}
      {phase === 'starting' && <p className="muted small">Making a code…</p>}
      {phase === 'expired' && (
        <p className="muted small">
          The code expired.{' '}
          <button className="link" onClick={() => setRound((n) => n + 1)}>
            Make a new code
          </button>
        </p>
      )}
      {phase === 'failed' && <p className="error small">Couldn’t make a code: {note}</p>}
      {phase !== 'failed' && note && <p className="error small">{note}</p>}
      {added.length > 0 ? (
        <p className="intro-added">✓ Paired with {added.join(', ')}</p>
      ) : (
        phase === 'waiting' && <p className="muted small">Waiting for your phone…</p>
      )}
      <div className="actions">
        {added.length > 0 ? (
          <button className="primary" onClick={() => location.assign('/app/')}>
            Open my computers
          </button>
        ) : (
          <button onClick={onClose}>Close</button>
        )}
      </div>
    </>
  )
}

/** Paste the link from the computer's Lapwing panel, or scan its code with this computer's camera. */
function AtTheComputer({ onClose }: { onClose: () => void }) {
  const [pasted, setPasted] = useState('')
  const [error, setError] = useState('')
  const [camera, setCamera] = useState(false)
  const phone = usePhone()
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
    <>
      <ol className="steps">
        <li>
          On the computer, open <strong>Lapwing</strong> → <strong>Devices</strong> → <strong>Pair a browser…</strong> and choose
          what this browser may do.
        </li>
        <li>{phone ? 'Scan the code it shows, or paste its link.' : "Paste the link it shows, or scan its code with this computer's camera."}</li>
      </ol>
      {phone && canScan && !camera && (
        <button className="primary" onClick={() => setCamera(true)}>
          Scan the code
        </button>
      )}
      {phone && camera && <Scanner />}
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
        <button className={phone ? '' : 'primary'} disabled={!pasted.trim()}>
          Pair
        </button>
      </form>
      {error && <p className="error small">{error}</p>}
      {phone ? null : camera ? (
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
    </>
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
