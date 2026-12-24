import { describe, expect, it } from 'vitest'
import { b64ue } from './e2ee'
import { browserName, parsePairing, sameServer, scannedPairing } from './pair'

const x = b64ue(new Uint8Array(16).fill(1))
const k = b64ue(new Uint8Array(32).fill(2))
const frag = `v=1&u=https%3A%2F%2Fdeskpilot.example&o=off-1&t=claim-1&x=${x}&k=${k}&n=Jess%27s%20MacBook`

describe('parsePairing', () => {
  it('reads the fragment, or a whole link', () => {
    for (const raw of [frag, `#${frag}`, `https://deskpilot.example/app/pair#${frag}`]) {
      const l = parsePairing(raw)!
      expect(l.offerId).toBe('off-1')
      expect(l.claimToken).toBe('claim-1')
      expect(l.secret).toHaveLength(16)
      expect(l.laptopPub).toHaveLength(32)
      expect(l.laptopName).toBe("Jess's MacBook")
      expect(l.server).toBe('https://deskpilot.example')
    }
  })

  it('refuses anything incomplete or wrong-sized', () => {
    expect(parsePairing('')).toBeNull()
    expect(parsePairing('https://deskpilot.example/app/pair')).toBeNull()
    expect(parsePairing(frag.replace('v=1', 'v=2'))).toBeNull()
    expect(parsePairing(frag.replace(`x=${x}`, `x=${b64ue(new Uint8Array(8))}`))).toBeNull()
    expect(parsePairing(frag.replace(`k=${k}`, 'k=zz'))).toBeNull()
    expect(parsePairing(frag.replace('o=off-1&', ''))).toBeNull()
    expect(parsePairing(frag.replace('t=claim-1&', ''))).toBeNull()
  })

  it('checks the server', () => {
    const l = parsePairing(frag)!
    expect(sameServer(l, 'https://deskpilot.example')).toBe(true)
    expect(sameServer(l, 'https://DESKPILOT.example/')).toBe(true)
    expect(sameServer(l, 'https://other.example')).toBe(false)
  })
})

describe('browserName', () => {
  it('names common browsers', () => {
    expect(browserName('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36')).toBe('Chrome on Windows')
    expect(browserName('Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 Edg/131.0')).toBe('Edge on Windows')
    const iphone = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)'
    expect(browserName(`${iphone} Version/18.6 Mobile/15E148 Safari/604.1`)).toBe('Safari on iPhone')
    expect(browserName(`${iphone} CriOS/131.0 Mobile/15E148 Safari/604.1`)).toBe('Chrome on iPhone')
    expect(browserName(`${iphone} Mobile/15E148`)).toBe('Lapwing on iPhone') // opened from the Home Screen
    expect(browserName('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15')).toBe('Safari on Mac')
    expect(browserName('Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0')).toBe('Firefox on Linux')
  })
})

describe('the server\u2019s old and new addresses', () => {
  const old = `v=1&u=https%3A%2F%2Fdeskpilot.duckdns.org&o=off-1&t=claim-1&x=${x}&k=${k}&n=Mac`
  it('a computer that still has the old address pairs with a browser on lapwing.club', () => {
    expect(sameServer(parsePairing(old)!, 'https://lapwing.club')).toBe(true)
    expect(sameServer(parsePairing(old)!, 'https://deskpilot.duckdns.org')).toBe(true)
    expect(sameServer(parsePairing(old)!, 'https://other.example')).toBe(false)
  })
  it('a scanned code from either address gives the fields; anything else is refused', () => {
    expect(scannedPairing(`https://deskpilot.duckdns.org/app/pair#${old}`, 'https://lapwing.club')).toBe(`#${old}`)
    expect(scannedPairing(`https://lapwing.club/app/pair#${old}`, 'https://lapwing.club')).toBe(`#${old}`)
    expect(scannedPairing(`https://evil.example/app/pair#${old}`, 'https://lapwing.club')).toBeNull()
    expect(scannedPairing(`lapwing://pair?${old}`, 'https://lapwing.club')).toBeNull() // a phone code
    expect(scannedPairing('hello', 'https://lapwing.club')).toBeNull()
  })
})
