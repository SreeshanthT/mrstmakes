import { Component, type ReactNode } from 'react'

/**
 * Keeps a broken preview (its code failed to download, or the 3D view crashed) from blanking the page: the
 * photo step and everything else stay, with a short note in the preview's place.
 */
export default class PreviewBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (this.state.failed) {
      return (
        <p className="muted" role="status">
          The 3D preview could not load. Reload the page to try again; you can still continue with your photo.
        </p>
      )
    }
    return this.props.children
  }
}
