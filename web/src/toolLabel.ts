/** Plain-language line for a tool step ("Read Notes window", "Pressed “Play”"), as in the phone app
 * (mobile/lib/features/chat/chat_view.dart, toolLabel). */
import type { ToolEvent } from './chatState'

const MODS: Record<string, string> = { cmd: '⌘', shift: '⇧', alt: '⌥', ctrl: '⌃' }

export function toolLabel(t: Pick<ToolEvent, 'name' | 'args' | 'summary'>): string {
  const s = (k: string) => (t.args[k] === undefined || t.args[k] === null ? '' : String(t.args[k]))
  const quoted = (x: string) => `“${x.length > 40 ? `${x.slice(0, 39)}…` : x}”`
  const cap = (x: string) => x.charAt(0).toUpperCase() + x.slice(1)
  const host = (u: string) => {
    try {
      return new URL(u).host.replace('www.', '')
    } catch {
      return u
    }
  }
  switch (t.name) {
    case 'run_shell':
      return `$ ${s('command')}`
    case 'open_app':
      return `Open ${s('name')}`
    case 'open_url':
      return `Open ${host(s('url'))}${s('browser') ? ` in ${s('browser')}` : ''}`
    case 'find_app':
      return `Look for ${quoted(s('query'))}`
    case 'app_control':
      return s('action') === 'list' ? 'Check running apps' : `${cap(s('action'))} ${s('name')}`
    case 'media': {
      const app = s('app') || 'Spotify'
      switch (s('action')) {
        case 'search':
          return `${app} · search ${quoted(s('query'))}`
        case 'now_playing':
          return `${app} · check what’s playing`
        case 'set_volume':
          return `Volume ${s('volume')}`
        case 'play_uri':
          return `${app} · play link`
        default:
          return `${app} · ${s('action')}`
      }
    }
    case 'run_applescript': {
      const m = s('script').match(/tell application (?:id )?"([^"]+)"/)
      return m ? `${m[1]} · script` : 'AppleScript'
    }
    case 'open_in_terminal':
      return `Terminal: ${s('command')}`
    case 'ui_snapshot':
      return s('app') ? `Read ${s('app')} window` : 'Read the front window'
    case 'ui_press': {
      const m = (t.summary ?? '').match(/press "(.*)"/)
      return m ? `Pressed ${quoted(m[1])}` : 'Press a button'
    }
    case 'ui_type':
      return `Type ${quoted(s('text'))}${t.args.submit === true ? ' ⏎' : ''}`
    case 'ui_key':
      return `Press ${(Array.isArray(t.args.mods) ? t.args.mods : []).map((m) => MODS[String(m)] ?? '').join('')}${s('key')}`
    case 'list_dir':
      return `List ${s('path')}`
    case 'read_file':
      return `Read ${s('path')}`
    case 'write_file':
      return `Write ${s('path')}`
    case 'screenshot':
      return 'Screenshot'
    default:
      return t.name
  }
}
