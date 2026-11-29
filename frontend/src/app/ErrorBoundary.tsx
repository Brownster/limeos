/**
 * Keeps one page's failure inside that page: the shell (navigation, account,
 * sign-out) stays usable, the page says it hit a problem, offers to try again
 * and shows a reference for support. Keyed by the route in main.tsx, so
 * navigating away resets it.
 */
import { Component, type ErrorInfo, type ReactNode } from "react";
import { StateMessage } from "../ui/primitives";

interface State { failure: { name: string; message: string; reference: string } | null }

export class PageErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { failure: null };

  static getDerivedStateFromError(error: unknown): State {
    const e = error instanceof Error ? error : new Error(String(error));
    return { failure: { name: e.name, message: e.message.slice(0, 300), reference: `ui-${Date.now().toString(36)}` } };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    // Kept in the browser console for support, with the reference shown on the page.
    console.warn("LimeOS page error", this.state.failure?.reference, error, info.componentStack);
  }

  render() {
    const failure = this.state.failure;
    if (!failure) return this.props.children;
    return (
      <StateMessage kind="error" title="This page hit a problem" onRetry={() => this.setState({ failure: null })}>
        <p>Something on this page couldn't be shown. The rest of LimeOS still works: use the menu to go elsewhere, or try again.</p>
        <details className="state-support">
          <summary>Details for support</summary>
          <p>{failure.name}: {failure.message} · reference <code>{failure.reference}</code></p>
        </details>
      </StateMessage>
    );
  }
}
