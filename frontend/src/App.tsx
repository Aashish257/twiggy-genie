import { Navigate, Route, Routes } from 'react-router'
import Layout from './components/Layout'
import RequireSession from './components/RequireSession'
import AuthPage from './pages/AuthPage'
import ChatPage from './pages/ChatPage'
import OrdersPage from './pages/OrdersPage'
import ProfilePage from './pages/ProfilePage'

export default function App() {
  return (
    <Routes>
      {/* The keys stop one form from keeping the password that was typed into the other. */}
      <Route path="/login" element={<AuthPage key="login" />} />
      <Route path="/signup" element={<AuthPage key="signup" isSignup />} />
      <Route element={<RequireSession />}>
        <Route element={<Layout />}>
          <Route index element={<ChatPage />} />
          <Route path="/orders" element={<OrdersPage />} />
          <Route path="/profile" element={<ProfilePage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
