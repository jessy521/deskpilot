import { useEffect, useState, useSyncExternalStore } from 'react'
import { auth, signOut } from './api'
import { computers, osName } from './computers'
import { isIOS, isTouch } from './device'
import { install } from './install'
import { Confirm } from './Dialog'
import { browserName } from './pair'
import { type Theme, prefs } from './prefs'
import { forgetEverything, identity } from './store'

const THEMES: [Theme, string][] = [
  ['system', 'Automatic'],
  ['light', 'Light'],
  ['dark', 'Dark'],
]

/** This browser's settings: who it is, what it's paired with, how it looks and notifies, and signing out. */
export default function Settings() {
  const p = useSyncExternalStore(prefs.subscribe, prefs.get)
  const inst = useSyncExternalStore(install.subscribe, install.get)
  const { rows } = useSyncExternalStore(computers.subscribe, computers.get)
  const [clientId, setClientId] = useState('')
  const [confirmForget, setConfirmForget] = useState(false)
  const [permission, setPermission] = useState(() =>
    typeof Notification === 'undefined' ? 'unsupported' : Notification.permission,
  )

  useEffect(() => {
    identity().then((me) => setClientId(me.id), () => setClientId(''))
  }, [])

  async function setNotifications(on: boolean) {
    prefs.set({ notifications: on })
    if (on && typeof Notification !== 'undefined' && Notification.permission === 'default') {
      setPermission(await Notification.requestPermission())
    }
  }

  const paired = (rows ?? []).filter((r) => r.paired)

  return (
    <div className="page settings">
      <h1>Settings</h1>

      <h2 className="group-title">This browser</h2>
      <div className="group">
        <div className="row">
          <div className="label">Name on your computers</div>
          <div className="value">{browserName()}</div>
        </div>
        <div className="row">
          <div className="label">
            Browser id
            <div className="sub">How your computers' Lapwing panels and logs refer to it.</div>
          </div>
          <div className="value mono selectable">{clientId || '…'}</div>
        </div>
        <div className="row">
          <div className="label">Account</div>
          <div className="value">{auth.email}</div>
        </div>
      </div>

      <h2 className="group-title">Paired computers</h2>
      <div className="group">
        {paired.length === 0 ? (
          <div className="row muted">Not paired with any computer yet.</div>
        ) : (
          paired.map((c) => (
            <div className="row" key={c.id}>
              <div className="label">
                {c.name}
                <div className="sub">{osName(c.os)}</div>
              </div>
            </div>
          ))
        )}
      </div>
      <p className="group-foot">What this browser may do on each computer is set there, in Lapwing → Permissions.</p>

      <h2 className="group-title">App</h2>
      <div className="group">
        <div className="row">
          <div className="label">
            Install Lapwing
            <div className="sub">
              {inst.installed
                ? isTouch()
                  ? 'Installed: open Lapwing from its icon on your Home Screen.'
                  : 'Installed: Lapwing opens in its own window from your Dock, taskbar or Start menu.'
                : inst.available
                  ? 'Its own window and icon, like an app. Nothing else is installed.'
                  : isIOS()
                    ? 'In Safari: ⋯ → Share → View More → Add to Home Screen. The Home Screen app is paired separately from Safari.'
                    : /Safari/.test(navigator.userAgent) && !/Chrome|Edg/.test(navigator.userAgent)
                    ? 'In Safari: File → Add to Dock.'
                    : 'Your browser offers it in its address bar or menu once Lapwing is ready to install.'}
            </div>
          </div>
          {inst.available && (
            <button className="primary" onClick={() => void install.prompt()}>
              Install
            </button>
          )}
        </div>
      </div>

      <h2 className="group-title">Appearance</h2>
      <div className="group">
        <div className="row">
          <div className="label">Theme</div>
          <div className="segmented" role="radiogroup" aria-label="Theme">
            {THEMES.map(([t, label]) => (
              <button key={t} role="radio" aria-checked={p.theme === t} className={p.theme === t ? 'on' : ''} onClick={() => prefs.set({ theme: t })}>
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* phones stop pages that aren't on screen, so there is nothing to notify from */}
      {!isTouch() && <>
      <h2 className="group-title">Notifications</h2>
      <div className="group">
        <div className="row">
          <label className="label switch-row">
            <span>
              Notify me when the tab is in the background
              <span className="sub">
                When the agent needs your OK or finishes a task. Only while this tab is open; nothing goes through the server.
              </span>
            </span>
            <input
              type="checkbox"
              className="switch"
              checked={p.notifications}
              disabled={permission === 'unsupported'}
              onChange={(e) => void setNotifications(e.target.checked)}
            />
          </label>
        </div>
        {permission === 'denied' && p.notifications && (
          <div className="row small warn-text">
            This browser blocks notifications for Lapwing. Allow them in the site settings (the icon left of the address).
          </div>
        )}
      </div>
      </>}

      <h2 className="group-title">Sign out</h2>
      <div className="group">
        <div className="row">
          <div className="label">
            Sign out
            <div className="sub">This browser stays paired; sign in again to use it.</div>
          </div>
          <button onClick={() => signOut()}>Sign out</button>
        </div>
        <div className="row">
          <div className="label">
            Sign out and forget this browser
            <div className="sub">Deletes its keys: it needs pairing again with every computer. Use this on a shared computer.</div>
          </div>
          <button className="danger" onClick={() => setConfirmForget(true)}>
            Forget…
          </button>
        </div>
      </div>

      {confirmForget && (
        <Confirm
          title="Forget this browser?"
          body="Its keys are deleted, so it can't reach any of your computers until you pair it again from each one. Your computers and other devices aren't affected."
          action="Sign out and forget"
          danger
          onConfirm={async () => {
            await forgetEverything()
            signOut()
          }}
          onClose={() => setConfirmForget(false)}
        />
      )}
    </div>
  )
}
