import { type ReactNode, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { go } from './App'
import { type ComputerRow, computers, forget, osName, rename, statusOf } from './computers'
import { Confirm, Prompt } from './Dialog'
import { Icon, IconButton } from './icons'
import { usePhone } from './device'
import { InstallHint } from './InstallHint'
import { PairDialog } from './PairDialog'

const COLLAPSED = 'lapwing.sideCollapsed'

const useComputers = () => useSyncExternalStore(computers.subscribe, computers.get)

/** Whether this computer has a network connection (the browser's own idea of it). */
function subscribeOnline(l: () => void) {
  addEventListener('online', l)
  addEventListener('offline', l)
  return () => {
    removeEventListener('online', l)
    removeEventListener('offline', l)
  }
}
const useOnline = () => useSyncExternalStore(subscribeOnline, () => navigator.onLine)

const STATUS_TEXT = { online: 'Online', asleep: 'Asleep', offline: 'Offline' }

/**
 * The app around every signed-in page: a sidebar with the computers and Settings, and the page itself. On wide
 * windows both show; on narrow ones the sidebar is the start page and anything else fills the screen.
 */
export function Shell({ path, children }: { path: string; children: ReactNode }) {
  const { rows } = useComputers()
  const online = useOnline()
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(COLLAPSED) === '1'
    } catch {
      return false
    }
  })
  const [pairing, setPairing] = useState(false)
  const home = path === '/'
  const openId = path.match(/^\/c\/([\w-]+)$/)?.[1]
  const phone = usePhone()

  const toggle = () => {
    setCollapsed(!collapsed)
    try {
      localStorage.setItem(COLLAPSED, collapsed ? '0' : '1')
    } catch {
      /* fine */
    }
  }

  if (phone) {
    return (
      <div className="app">
        <main className="main">
          {!online && (
            <div className="offline-bar" role="status">
              You’re offline. Lapwing reconnects as soon as the internet is back.
            </div>
          )}
          {path === '/settings' && (
            <header className="toolbar">
              <IconButton name="back" label="Back to your computers" onClick={() => go('/')} />
              <div className="bar-title">
                <strong>Settings</strong>
              </div>
            </header>
          )}
          {home ? <PhoneHome /> : children}
        </main>
      </div>
    )
  }

  return (
    <div className={`app ${home ? 'at-home' : 'at-page'} ${collapsed ? 'collapsed' : ''}`}>
      <nav className="side" aria-label="Computers">
        <div className="side-head">
          <button className="brand-btn" onClick={() => go('/')}>
            <img src={`${import.meta.env.BASE_URL}lapwing-64.png`} alt="" width="20" height="20" />
            Lapwing
          </button>
          <IconButton name="sidebar" label="Hide the sidebar" onClick={toggle} className="hide-side" />
        </div>
        <div className="side-title">Computers</div>
        <div className="side-list">
          {rows === null
            ? [0, 1].map((i) => <div key={i} className="nav-row skeleton" />)
            : rows.map((c) => <ComputerNav key={c.id} c={c} active={c.id === openId} />)}
        </div>
        <button className="nav-row add" onClick={() => setPairing(true)}>
          <span className="thumb small add-icon">
            <Icon name="plus" />
          </span>
          Pair with a computer
        </button>
        <div className="grow" />
        <button className={`nav-row ${path === '/settings' ? 'active' : ''}`} onClick={() => go('/settings')}>
          <span className="thumb small add-icon">
            <Icon name="settings" />
          </span>
          Settings
        </button>
      </nav>
      <main className="main">
        {!online && (
          <div className="offline-bar" role="status">
            You're offline. Lapwing reconnects to your computers as soon as the internet is back.
          </div>
        )}
        {collapsed && (
          <IconButton name="sidebar" label="Show the sidebar" onClick={toggle} className="show-side" />
        )}
        {children}
      </main>
      {pairing && <PairDialog onClose={() => setPairing(false)} />}
    </div>
  )
}

/** The start page on phones, as in the phone app (devices_screen.dart): a list, and a button to pair. */
function PhoneHome() {
  const { rows, error } = useComputers()
  const [pairing, setPairing] = useState(false)
  return (
    <>
      <header className="toolbar">
        <div className="bar-title big">
          <strong>Your computers</strong>
        </div>
        <div className="spacer" />
        <IconButton name="settings" label="Settings" onClick={() => go('/settings')} />
      </header>
      <div className="phone-list">
        <InstallHint />
        {error && <p className="error">{error}</p>}
        {rows === null && !error && [0, 1].map((i) => <div key={i} className="phone-row skeleton" />)}
        {rows?.map((c) => {
          const s = statusOf(c)
          return (
            <div className="phone-row" key={c.id}>
              <button className="phone-open" onClick={() => (c.paired ? go(`/c/${c.id}`) : setPairing(true))}>
                <Thumb c={c} />
                <span className="nav-text">
                  <span className="nav-name">{c.name}</span>
                  <span className={`nav-sub ${c.paired ? '' : 'error'}`}>
                    {c.paired && <span className={`dot ${s}`} />}
                    {c.paired ? STATUS_TEXT[s] : 'Not paired with this phone · tap to pair'}
                  </span>
                </span>
              </button>
              <ComputerMenu c={c} />
            </div>
          )
        })}
        {rows?.length === 0 && (
          <p className="phone-empty">
            No computers yet. Install Lapwing on your computer from lapwing.club and sign in there. Then choose Devices →
            Pair a browser…, tap Pair computer here and scan the code.
          </p>
        )}
      </div>
      <button className="primary fab" onClick={() => setPairing(true)}>
        <Icon name="qr" size={20} />
        Pair computer
      </button>
      {pairing && <PairDialog onClose={() => setPairing(false)} />}
    </>
  )
}

/** One computer in the sidebar: picture, name, status, and its ⋯ menu. */
function ComputerNav({ c, active }: { c: ComputerRow; active: boolean }) {
  const s = statusOf(c)
  return (
    <div className={`nav-row computer ${active ? 'active' : ''} ${c.paired ? '' : 'unpaired'}`}>
      <button
        className="nav-main"
        onClick={() => go(`/c/${c.id}`)}
        aria-current={active ? 'page' : undefined}
        title={c.paired ? `${c.name}: ${STATUS_TEXT[s]}` : `${c.name}: not paired with this browser`}
      >
        <Thumb c={c} small />
        <span className="nav-text">
          <span className="nav-name">{c.name}</span>
          <span className="nav-sub">
            <span className={`dot ${s}`} />
            {c.paired ? STATUS_TEXT[s] : 'Not paired here'}
          </span>
        </span>
      </button>
      <ComputerMenu c={c} />
    </div>
  )
}

export function Thumb({ c, small }: { c: ComputerRow; small?: boolean }) {
  return (
    <span className={`thumb ${small ? 'small' : ''}`}>
      {c.thumb ? <img src={c.thumb} alt="" /> : <Icon name="computer" size={small ? 14 : 28} />}
    </span>
  )
}

/** Rename (on the account) and Forget on this browser. */
export function ComputerMenu({ c }: { c: ComputerRow }) {
  const [open, setOpen] = useState(false)
  const [dialog, setDialog] = useState<'rename' | 'forget' | null>(null)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false)
    }
    addEventListener('pointerdown', close)
    return () => removeEventListener('pointerdown', close)
  }, [open])
  return (
    <div className="menu-wrap" ref={box}>
      <IconButton name="more" label={`More for ${c.name}`} onClick={() => setOpen(!open)} className="row-more" />
      {open && (
        <div className="popover" role="menu">
          <button role="menuitem" onClick={() => (setOpen(false), setDialog('rename'))}>
            Rename…
          </button>
          {c.paired && (
            <button role="menuitem" className="danger-text" onClick={() => (setOpen(false), setDialog('forget'))}>
              Forget on this browser…
            </button>
          )}
        </div>
      )}
      {dialog === 'rename' && (
        <Prompt
          title={`Rename ${c.name}`}
          label="Name"
          initial={c.name}
          action="Rename"
          onSubmit={(name) => rename(c.id, name)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === 'forget' && (
        <Confirm
          title={`Forget ${c.name} on this browser?`}
          body={
            <>
              This browser deletes its keys for {c.name} and can't reach it any more until you pair again from Lapwing on
              that computer. The computer and your other devices aren't affected.
            </>
          }
          action="Forget"
          danger
          onConfirm={async () => {
            await forget(c.id)
            if (location.pathname.endsWith(`/c/${c.id}`)) go('/')
          }}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  )
}

/** The start page on wide windows: every computer as a card with its last picture. */
export function Home() {
  const { rows, error } = useComputers()
  const [pairing, setPairing] = useState(false)
  return (
    <div className="page">
      <h1>Your computers</h1>
      {error && <p className="error">{error}</p>}
      <div className="cards">
        {rows === null
          ? [0, 1, 2].map((i) => <div key={i} className="card-computer skeleton" />)
          : rows.map((c) => {
              const s = statusOf(c)
              return (
                <div key={c.id} className={`card-computer ${c.paired ? '' : 'unpaired'}`}>
                  <button className="card-open" onClick={() => go(`/c/${c.id}`)} aria-label={`Open ${c.name}`}>
                    <Thumb c={c} />
                  </button>
                  <div className="card-info">
                    <div className="card-text">
                      <div className="card-name">{c.name}</div>
                      <div className="card-sub">
                        <span className={`dot ${s}`} />
                        {c.paired ? `${STATUS_TEXT[s]} · ${osName(c.os)}` : 'Not paired with this browser'}
                      </div>
                    </div>
                    <ComputerMenu c={c} />
                  </div>
                </div>
              )
            })}
        <button className="card-computer card-add" onClick={() => setPairing(true)}>
          <Icon name="plus" size={22} />
          Pair with a computer
        </button>
      </div>
      {rows && rows.length === 0 && (
        <p className="muted">
          No computers on this account yet. Install Lapwing on a computer, then pair this browser from its Lapwing panel
          (Devices → Pair a browser…).
        </p>
      )}
      <p className="muted small foot">Everything between this browser and your computers is end-to-end encrypted.</p>
      {pairing && <PairDialog onClose={() => setPairing(false)} />}
    </div>
  )
}
