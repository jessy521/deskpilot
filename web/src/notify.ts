/**
 * System notifications while this tab is open but not in view: the agent wants your OK, or finished a task.
 * Made in the page from the decrypted message, so nothing passes through the server (no Web Push). The tab title
 * also shows ● while an approval waits.
 */

export interface NotifyContext {
  hidden: boolean
  focused: boolean
  enabled: boolean
  permission: NotificationPermission | 'unsupported'
}

/** Only when the person can't see the page, wants notifications, and the browser allows them. */
export const shouldNotify = (c: NotifyContext) =>
  c.enabled && c.permission === 'granted' && (c.hidden || !c.focused)

/** Ask for permission now (from a click) unless the person already decided. */
export const canAsk = (c: Pick<NotifyContext, 'enabled' | 'permission'>) => c.enabled && c.permission === 'default'

export function context(enabled: boolean): NotifyContext {
  return {
    hidden: document.hidden,
    focused: document.hasFocus(),
    enabled,
    permission: typeof Notification === 'undefined' ? 'unsupported' : Notification.permission,
  }
}

/** The first line of an answer, short enough for a notification. */
export function firstLine(text: string, max = 120): string {
  const line = text.replace(/[*_`#>]/g, '').split('\n').map((l) => l.trim()).find(Boolean) ?? ''
  return line.length > max ? `${line.slice(0, max - 1)}…` : line
}

/** Shows one notification; clicking it brings this tab forward. `tag` replaces an older one of the same kind. */
export function show(title: string, body: string, tag: string) {
  try {
    const n = new Notification(title, { body, tag, icon: `${import.meta.env.BASE_URL}lapwing-192.png` })
    n.onclick = () => {
      window.focus()
      n.close()
    }
  } catch {
    /* not allowed here (some browsers only allow notifications from a service worker) */
  }
}

const MARK = '● '

/** ● in front of the tab title while something waits for the person. */
export function markTitle(waiting: boolean, doc: Pick<Document, 'title'> = document) {
  const bare = doc.title.startsWith(MARK) ? doc.title.slice(MARK.length) : doc.title
  doc.title = waiting ? MARK + bare : bare
}
