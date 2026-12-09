import { Component, type ErrorInfo, type ReactNode } from 'react'

/** Instead of a blank page when something breaks: what happened and a Reload button. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Lapwing page error', error, info.componentStack)
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <main className="shell narrow">
        <h1 className="brand">Something went wrong</h1>
        <p className="muted">
          This page hit an error it couldn't recover from. Your computers aren't affected; reloading usually fixes it.
        </p>
        <pre className="args">{this.state.error.message}</pre>
        <div className="actions start">
          <button className="primary" onClick={() => location.reload()}>
            Reload
          </button>
          <button onClick={() => location.assign('/app/')}>Go to my computers</button>
        </div>
      </main>
    )
  }
}
