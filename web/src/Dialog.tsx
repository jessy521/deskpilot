import { type ReactNode, useEffect, useRef, useState } from 'react'

/** A modal sheet: Escape or a click outside closes it; focus moves into it and back when it closes. */
export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    box.current?.querySelector<HTMLElement>('input, textarea, button.primary, button')?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onClose()
      }
    }
    addEventListener('keydown', onKey, true)
    return () => {
      removeEventListener('keydown', onKey, true)
      before?.focus?.()
    }
  }, [onClose])
  return (
    <div className="modal" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="sheet" role="dialog" aria-modal="true" aria-label={title} ref={box}>
        <h2>{title}</h2>
        {children}
      </div>
    </div>
  )
}

/** "Are you sure?" with a named action; the action button is red when it deletes something. */
export function Confirm({
  title,
  body,
  action,
  danger,
  onConfirm,
  onClose,
}: {
  title: string
  body: ReactNode
  action: string
  danger?: boolean
  onConfirm: () => Promise<void> | void
  onClose: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  return (
    <Dialog title={title} onClose={onClose}>
      <div className="muted">{body}</div>
      {error && <p className="error">{error}</p>}
      <div className="actions">
        <button onClick={onClose}>Cancel</button>
        <button
          className={danger ? 'danger' : 'primary'}
          disabled={busy}
          onClick={async () => {
            setBusy(true)
            try {
              await onConfirm()
              onClose()
            } catch (e) {
              setError((e as Error).message)
              setBusy(false)
            }
          }}
        >
          {action}
        </button>
      </div>
    </Dialog>
  )
}

/** One line of text to edit (renaming). */
export function Prompt({
  title,
  label,
  initial,
  action,
  max = 60,
  onSubmit,
  onClose,
}: {
  title: string
  label: string
  initial: string
  action: string
  max?: number
  onSubmit: (value: string) => Promise<void>
  onClose: () => void
}) {
  const [value, setValue] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const ok = value.trim().length > 0 && value.trim().length <= max && value.trim() !== initial
  return (
    <Dialog title={title} onClose={onClose}>
      <form
        className="form"
        onSubmit={async (e) => {
          e.preventDefault()
          if (!ok) return
          setBusy(true)
          try {
            await onSubmit(value.trim())
            onClose()
          } catch (err) {
            setError((err as Error).message)
            setBusy(false)
          }
        }}
      >
        <label>
          {label}
          <input type="text" value={value} maxLength={max} onChange={(e) => setValue(e.target.value)} />
        </label>
        {error && <p className="error">{error}</p>}
        <div className="actions">
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="primary" disabled={!ok || busy}>
            {action}
          </button>
        </div>
      </form>
    </Dialog>
  )
}
