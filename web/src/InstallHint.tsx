import { useState } from 'react'
import { isIOS, isStandalone } from './device'
import { Icon } from './icons'

const KEY = 'lapwing.installHintClosed'

/** On an iPhone in Safari: how to get the app's icon and full screen. It comes before pairing on purpose: iOS gives
 * the Home Screen app its own storage, so a computer paired in Safari isn't paired there. */
export function InstallHint() {
  const [closed, setClosed] = useState(() => {
    try {
      return localStorage.getItem(KEY) === '1'
    } catch {
      return false
    }
  })
  if (closed || !isIOS() || isStandalone()) return null
  return (
    <aside className="install-hint">
      <button
        className="icon-btn"
        aria-label="Hide this tip"
        onClick={() => {
          setClosed(true)
          try {
            localStorage.setItem(KEY, '1')
          } catch {
            /* fine */
          }
        }}
      >
        <Icon name="close" />
      </button>
      <strong>Put Lapwing on your Home Screen</strong>
      <p>
        Tap <b>⋯</b>, <Icon name="share" /> <b>Share</b>, <b>View More</b>, then <b>Add to Home Screen</b>. It opens full-screen, like an app.
        Do this before pairing: the Home Screen app is paired separately from Safari.
      </p>
    </aside>
  )
}
