// Catches render errors below it so one broken chart cannot blank the whole app. Resets when resetKey changes
// (i.e. on navigation), so moving to another view recovers without a reload.
import { Component, type ErrorInfo, type ReactNode } from 'react';
import { ErrorBox } from './ui';

interface Props { children: ReactNode; resetKey: string }
interface State { error: Error | null; key: string }

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, key: this.props.resetKey };

  static getDerivedStateFromError(error: unknown): Partial<State> {
    return { error: error instanceof Error ? error : new Error(String(error)) };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    return props.resetKey !== state.key ? { error: null, key: props.resetKey } : null;
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('View crashed', error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <ErrorBox title="Something went wrong while drawing this page" message={this.state.error.message}>
        <div className="muted">
          Reload the page to try again.{' '}
          <button type="button" className="link-btn" onClick={() => window.location.reload()}>Reload</button>
        </div>
      </ErrorBox>
    );
  }
}
