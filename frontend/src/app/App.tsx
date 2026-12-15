import { Component } from 'react';
import type { ReactNode } from 'react';
import { HashRouter, Link, Route, Routes } from 'react-router-dom';
import { useSession } from '../lib/queries';
import { ErrorNotice, Loading } from '../components/Feedback';
import { Library } from '../features/library/Library';
import { ShowEditor } from '../features/shows/ShowEditor';
import { Composer } from '../features/composer/Composer';
import { Episode } from '../features/episode/Episode';
import { Account } from '../features/account/Account';
import { Shell } from './Shell';
export class RenderBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <div className="page">
        <h1>This page could not be displayed</h1>
        <p>Your saved work is kept on the server.</p>
        <button className="btn" onClick={() => location.reload()}>
          Reload Podgen
        </button>
      </div>
    ) : (
      this.props.children
    );
  }
}
export function App() {
  const session = useSession();
  if (session.isPending)
    return (
      <div className="startup">
        <div className="logo">Podgen</div>
        <Loading>Connecting to your workspace…</Loading>
      </div>
    );
  if (session.error)
    return (
      <div className="startup">
        <h1>Connect to Podgen</h1>
        <p className="muted">
          The local server must be running with a configured project and object store.
        </p>
        <ErrorNotice error={session.error} retry={() => void session.refetch()} />
      </div>
    );
  return (
    <HashRouter>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<Library />} />
          <Route path="show/:id" element={<Library />} />
          <Route path="show/:id/settings" element={<ShowEditor />} />
          <Route path="new-show" element={<ShowEditor />} />
          <Route path="new" element={<Composer />} />
          <Route path="e/:id" element={<Episode />} />
          <Route path="account" element={<Account />} />
          <Route
            path="*"
            element={
              <div className="page">
                <h1>Page not found</h1>
                <Link className="btn" to="/">
                  Back home
                </Link>
              </div>
            }
          />
        </Route>
      </Routes>
    </HashRouter>
  );
}
