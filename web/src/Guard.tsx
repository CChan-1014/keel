import { Component, type ReactNode } from "react";

/** Keeps one broken card from blanking the whole desk. */
export class Guard extends Component<{ name: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: unknown) { console.error(`KEEL: ${this.props.name} failed to render`, error); }
  render() {
    if (this.state.failed) {
      return <section className="card"><p className="fine">The {this.props.name} section could not be shown. Reload the page; if it persists, restart the server so the page and the server are the same version.</p></section>;
    }
    return this.props.children;
  }
}
