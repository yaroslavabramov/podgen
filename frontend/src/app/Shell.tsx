import { useLayoutEffect } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { useShows } from '../lib/queries';
import { Cover } from '../components/Primitives';
export function Shell() {
  const shows = useShows();
  const location = useLocation();
  useLayoutEffect(() => {
    window.scrollTo(0, 0);
  }, [location.pathname]);
  return (
    <>
      <a
        className="skip"
        href="#main"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById('main')?.focus();
        }}
      >
        Skip to content
      </a>
      <div className="app">
        <aside className="side" aria-label="Main navigation">
          <Link className="logo" to="/">
            <span className="logo-mark">
              <i />
              <i />
              <i />
            </span>
            Podgen
          </Link>
          <Link className="btn grad" to="/new">
            New episode
          </Link>
          <NavLink className={({ isActive }) => `nav-item ${isActive ? 'on' : ''}`} to="/" end>
            <span className="ico">⌂</span>Home
          </NavLink>
          <div className="side-h">Shows</div>
          {shows.data?.map((s) => (
            <NavLink
              key={s.id}
              className={({ isActive }) => `nav-item ${isActive ? 'on' : ''}`}
              to={`/show/${s.id}`}
            >
              <Cover name={s.name} color={s.color} className="mini" />
              {s.name}
            </NavLink>
          ))}
          <Link className="nav-item muted" to="/new-show">
            ＋ New show
          </Link>
          <div className="side-foot">
            <div className="small muted">Local workspace</div>
            <NavLink className="nav-item" to="/account">
              <span className="avatar">P</span>Account
            </NavLink>
          </div>
        </aside>
        <nav className="mobile-nav" aria-label="Mobile navigation">
          <Link className="logo" to="/">
            Podgen
          </Link>
          <Link className="btn sm grad" to="/new">
            New episode
          </Link>
          <Link className="btn sm" to="/account">
            Account
          </Link>
        </nav>
        <main id="main" tabIndex={-1}>
          <Outlet key={location.pathname} />
        </main>
      </div>
    </>
  );
}
