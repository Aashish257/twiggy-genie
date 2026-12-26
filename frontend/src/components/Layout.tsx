import { Link, NavLink, Outlet } from 'react-router'
import { signOut } from '../session/session'
import Icon from './Icon'
import Logo from './Logo'

export default function Layout() {
  return (
    <div className="app">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="top-bar">
        <Link to="/">
          <Logo />
        </Link>
        <nav className="tabs" aria-label="Pages">
          <NavLink to="/" end>
            <Icon name="chat" /> Chat
          </NavLink>
          <NavLink to="/orders">
            <Icon name="orders" /> Orders
          </NavLink>
          <NavLink to="/profile">
            <Icon name="profile" /> Profile
          </NavLink>
        </nav>
        <button type="button" className="button-quiet" onClick={signOut}>
          Log out
        </button>
      </header>
      <main id="main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  )
}
