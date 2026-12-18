import React, { useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes, matchRoutes, useLocation } from 'react-router-dom';
import { Navbar } from './components/Navbar';
import { I18nProvider, useI18n } from './i18n';
import { ChatPage } from './pages/ChatPage';
import { GroupChatPage } from './pages/GroupChatPage';
import { DonatePage } from './pages/DonatePage';
import { ForgivenessPage } from './pages/ForgivenessPage';
import { HomePage } from './pages/HomePage';
import { AnalyticsDashboard } from './pages/AnalyticsDashboard';
import { LibraryPage } from './pages/LibraryPage';
import { ShopPage } from './pages/ShopPage';
import { VerifyEmailPage } from './pages/VerifyEmailPage';
import { OrderTrackingPage } from './pages/OrderTrackingPage';
import { sessionTracker } from './utils/sessionTracker';
import { AuthProvider } from './auth/AuthProvider';
import { RequireAuth } from './auth/RequireAuth';
import { LoginPage } from './pages/LoginPage';
import { RegisterPage } from './pages/RegisterPage';
import { CabinetPage } from './pages/CabinetPage';
import { AppointmentsPage } from './pages/AppointmentsPage';
import { CabinetAppointmentsPage } from './pages/CabinetAppointmentsPage';

const bookingPath = '/appointments';
const cabinetAppointmentsPath = '/cabinet/appointments';
const privateRoutes = [bookingPath, cabinetAppointmentsPath].map(path => ({ path: path + '/*' }));

const RouteTracker: React.FC = () => {
  const location = useLocation();
  const { lang } = useI18n();

  useEffect(() => {
    const privateAppointmentPath = matchRoutes(privateRoutes, location.pathname);
    if (!privateAppointmentPath) sessionTracker.recordPageView(location.pathname, lang);
  }, [location.pathname, lang]);

  useEffect(() => {
    const handleUnload = () => sessionTracker.syncWithBackend();
    window.addEventListener('beforeunload', handleUnload);
    return () => window.removeEventListener('beforeunload', handleUnload);
  }, []);

  return null;
};

const Footer: React.FC = () => {
  const { m } = useI18n();
  return <footer className="footer">{m.footer}</footer>;
};

export const App: React.FC = () => (
  <I18nProvider>
    <BrowserRouter>
      <AuthProvider>
      <RouteTracker />
      <Navbar />
      <main>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/verify-email" element={<VerifyEmailPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/cabinet" element={<RequireAuth><CabinetPage /></RequireAuth>} />
          <Route path={bookingPath} element={<RequireAuth roles={['parishioner']}><AppointmentsPage /></RequireAuth>} />
          <Route path={cabinetAppointmentsPath} element={<RequireAuth roles={['parishioner', 'priest']}><CabinetAppointmentsPage /></RequireAuth>} />
          <Route path="/" element={<HomePage />} />
          <Route path="/shop" element={<ShopPage />} />
          <Route path="/orders" element={<OrderTrackingPage />} />
          <Route path="/orders/:orderId" element={<OrderTrackingPage />} />
          <Route path="/analytics" element={<RequireAuth roles={['admin']}><AnalyticsDashboard /></RequireAuth>} />
          <Route path="/forgiveness" element={<ForgivenessPage />} />
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/group-chat" element={<RequireAuth><GroupChatPage /></RequireAuth>} />
          <Route path="/donate" element={<DonatePage />} />
          <Route path="/donations" element={<Navigate to="/donate" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <Footer />
      </AuthProvider>
    </BrowserRouter>
  </I18nProvider>
);

export default App;
