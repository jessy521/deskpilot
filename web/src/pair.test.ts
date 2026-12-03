import { describe, expect, it } from 'vitest'
import { b64ue } from './e2ee'
import { browserName, parsePairing, sameServer } from './pair'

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
    expect(browserName('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15')).toBe('Safari on Mac')
    expect(browserName('Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0')).toBe('Firefox on Linux')
  })
})
