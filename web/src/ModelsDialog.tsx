import type { Models, SessionState } from './chatState'
import { Dialog } from './Dialog'

/** Pick the computer's main AI model, as in the phone app (model_sheet.dart). Models without a key are listed too,
 * greyed out: keys are only ever added on the computer. */
export function ModelsDialog({ m, state, onClose }: { m: Models; state: SessionState; onClose: () => void }) {
  const ready = m.options.filter((o) => o.ready)
  const missing = m.options.filter((o) => !o.ready)
  return (
    <Dialog title="AI model on the computer" onClose={onClose}>
      {!m.known && <p className="muted">Update Lapwing on the computer to choose the model from here.</p>}
      {m.known && !m.cloud && <p className="warn-text">No AI model is set up yet. {m.hint}</p>}
      <div className="models" role="radiogroup" aria-label="AI model">
        {ready.map((o) => (
          <label className="check" key={o.model}>
            <input
              type="radio"
              name="model"
              checked={o.model === m.main}
              onChange={() => {
                state.setModel(o.model)
                onClose()
              }}
            />
            <span>
              {o.label}
              <span className="sub">{[o.vision ? '' : 'Can’t see the screen', o.note].filter(Boolean).join(' · ')}</span>
            </span>
          </label>
        ))}
      </div>
      {missing.length > 0 && (
        <>
          <h3>Need a key on the computer</h3>
          <ul className="rules">
            {missing.map((o) => (
              <li key={o.model} className="muted">
                {o.label}
              </li>
            ))}
          </ul>
          <p className="muted small">Add keys on the computer: Lapwing panel → Models and keys.</p>
        </>
      )}
      <div className="actions">
        <button onClick={onClose}>Close</button>
      </div>
    </Dialog>
  )
}
