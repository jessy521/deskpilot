/** A small icon set in the panel's style: 16 px, 1.5 px strokes in the text colour. Decorative by default; give
 * `label` when the icon is the only content of a control. */
import type { ReactNode } from 'react'

const PATHS: Record<string, ReactNode> = {
  computer: (
    <>
      <rect x="2" y="3" width="12" height="8" rx="1.3" />
      <path d="M5.5 13.5h5M8 11v2.5" />
    </>
  ),
  settings: (
    <>
      <circle cx="8" cy="8" r="2" />
      <path d="M8 1.8v1.6M8 12.6v1.6M3.6 3.6l1.1 1.1M11.3 11.3l1.1 1.1M1.8 8h1.6M12.6 8h1.6M3.6 12.4l1.1-1.1M11.3 4.7l1.1-1.1" />
    </>
  ),
  back: <path d="M10 3 5 8l5 5" />,
  more: (
    <>
      <circle cx="3.5" cy="8" r=".6" />
      <circle cx="8" cy="8" r=".6" />
      <circle cx="12.5" cy="8" r=".6" />
    </>
  ),
  cursor: <path d="M4 2.5v10l2.8-2.6 1.9 4 1.6-.8-1.9-3.9H12z" />,
  sound: (
    <>
      <path d="M2.5 6v4h2.5L8.5 13V3L5 6z" />
      <path d="M11 5.5a3.5 3.5 0 0 1 0 5M12.8 3.8a6 6 0 0 1 0 8.4" />
    </>
  ),
  soundOff: (
    <>
      <path d="M2.5 6v4h2.5L8.5 13V3L5 6z" />
      <path d="m11 6 3 4M14 6l-3 4" />
    </>
  ),
  chat: <path d="M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2z" />,
  folder: <path d="M2 4.5V12a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1H8L6.5 3.5H3a1 1 0 0 0-1 1z" />,
  curtain: (
    <>
      <path d="M2 3h12v8H2zM6 14h4M8 11v3" />
      <path d="M4.5 5.5v3M7 5.5v3M9.5 5.5v3M12 5.5v3" />
    </>
  ),
  fullscreen: <path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10" />,
  exitFullscreen: <path d="M6 2.5V6H2.5M13.5 6H10V2.5M10 13.5V10h3.5M2.5 10H6v3.5" />,
  zoomFit: (
    <>
      <rect x="2" y="3" width="12" height="10" rx="1.3" />
      <path d="M5 6.5V5.5h2M11 9.5v1H9" />
    </>
  ),
  zoomActual: (
    <>
      <rect x="2" y="3" width="12" height="10" rx="1.3" />
      <path d="M6 6v4M10 6v4M8 7.2v.1M8 9v.1" />
    </>
  ),
  mic: (
    <>
      <rect x="6" y="2" width="4" height="7.5" rx="2" />
      <path d="M3.8 8a4.2 4.2 0 0 0 8.4 0M8 12.2V14" />
    </>
  ),
  plus: <path d="M8 3v10M3 8h10" />,
  power: (
    <>
      <path d="M8 2v5.5" />
      <path d="M4.8 4.2a5 5 0 1 0 6.4 0" />
    </>
  ),
  lock: (
    <>
      <rect x="3.5" y="7" width="9" height="6.5" rx="1.2" />
      <path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" />
    </>
  ),
  keyboard: (
    <>
      <rect x="1.8" y="4" width="12.4" height="8" rx="1.2" />
      <path d="M4.5 6.5h.1M7 6.5h.1M9.5 6.5h.1M12 6.5h-.1M5 9.5h6" />
    </>
  ),
  clipboard: (
    <>
      <rect x="3.5" y="3" width="9" height="11" rx="1.2" />
      <path d="M6 3V2h4v1" />
    </>
  ),
  close: <path d="m4 4 8 8M12 4l-8 8" />,
  check: <path d="m3 8.5 3 3 7-7" />,
  sidebar: (
    <>
      <rect x="2" y="3" width="12" height="10" rx="1.3" />
      <path d="M6 3v10" />
    </>
  ),
  shield: <path d="M8 2 3 4v3.5c0 3 2.2 5.3 5 6.5 2.8-1.2 5-3.5 5-6.5V4z" />,
  help: (
    <>
      <circle cx="8" cy="8" r="6" />
      <path d="M6.3 6.2a1.8 1.8 0 1 1 2.5 1.7c-.5.2-.8.6-.8 1.1v.4M8 11.3v.1" />
    </>
  ),
}

export type IconName = keyof typeof PATHS

export function Icon({ name, label, size = 16 }: { name: IconName; label?: string; size?: number }) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      {PATHS[name]}
    </svg>
  )
}

/** A button that is just an icon: the label is its accessible name and tooltip. */
export function IconButton({
  name,
  label,
  onClick,
  on,
  disabled,
  className = '',
}: {
  name: IconName
  label: string
  onClick?: () => void
  on?: boolean
  disabled?: boolean
  className?: string
}) {
  return (
    <button
      type="button"
      className={`icon-btn ${on ? 'on' : ''} ${className}`}
      title={label}
      aria-label={label}
      aria-pressed={on === undefined ? undefined : on}
      disabled={disabled}
      onClick={onClick}
    >
      <Icon name={name} />
    </button>
  )
}
