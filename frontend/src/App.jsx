import React, { lazy, Suspense } from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import MainLayout from './layouts/MainLayout';
import DashboardLayout from './layouts/DashboardLayout';
import LandingPage from './pages/LandingPage';
import AgentCatalog from './pages/AgentCatalog';
import Dashboard from './pages/Dashboard';
import AgentBuilder from './pages/AgentBuilder';
import Integrations from './pages/Integrations';
import Settings from './pages/Settings';
import Chat from './pages/Chat';
import Login from './pages/Login';
import ForgotPassword from './pages/ForgotPassword';
import ResetPassword from './pages/ResetPassword';
import VerifyEmail from './pages/VerifyEmail';
import DocumentationPage from './pages/DocumentationPage';
import ChatsPage from './features/chats/ChatsPage';
import { ChatsProvider } from './features/chats/context/ChatsProvider';
import { DESKTOP_AGENT_ID, IS_DESKTOP_AGENT } from './utils/desktopAgent';
import EmbedChat from './pages/EmbedChat';
import Artifacts from './pages/Artifacts';
import ArtifactDetail from './pages/ArtifactDetail';

import { AgentProvider } from './context/AgentContext';
import { AuthProvider } from './context/AuthContext';
import { McpProvider } from './context/McpContext';
import ErrorBoundary from './components/ErrorBoundary';
import RouteEffects from './components/RouteEffects';
import DesktopHome from './desktop/DesktopHome';
import Splash from './desktop/Splash';
import DesktopAuth from './pages/DesktopAuth';
import OAuthFinish from './pages/OAuthFinish';
import { isDesktop, keepsNativeMenu } from './desktop/desktop';

// The desktop app has one front door: sign in through the browser. No password forms.
const inApp = isDesktop();

// The installed app is not a web page: no "Save link as" on a right click
if (inApp) {
  window.addEventListener('contextmenu', (event) => {
    if (!keepsNativeMenu(event.target, String(window.getSelection() || ''))) event.preventDefault();
  });
}

// Design system reference: development builds only
const DesignSystem = import.meta.env.DEV ? lazy(() => import('./pages/DesignSystem')) : null;

// Nova Code IDE: loaded only when someone opens /code
const CodeApp = lazy(() => import('./features/code/CodeApp'));

export default function App() {
  const homeElement = inApp ? <DesktopHome /> : IS_DESKTOP_AGENT
    ? <Login />
    : <MainLayout><LandingPage /></MainLayout>;
  const chatElement = <DashboardLayout><Chat /></DashboardLayout>;
  const chatsElement = (
    <DashboardLayout>
      <ChatsProvider>
        <ChatsPage />
      </ChatsProvider>
    </DashboardLayout>
  );

  return (
    <AuthProvider>
      <AgentProvider>
        <McpProvider>
          <BrowserRouter>
            <RouteEffects />
            {inApp && <Splash />}
            <ErrorBoundary>
              <Routes>
              <Route path="/login" element={inApp ? <DesktopHome /> : <Login />} />
              <Route path="/signup" element={inApp ? <DesktopHome /> : <Login initialSignup={true} />} />
              <Route path="/forgot-password" element={inApp ? <DesktopHome /> : <ForgotPassword />} />
              <Route path="/reset-password" element={inApp ? <DesktopHome /> : <ResetPassword />} />
              <Route path="/verify-email" element={inApp ? <DesktopHome /> : <VerifyEmail />} />
              
              {/* Public pages with MainLayout */}
              <Route path="/" element={homeElement} />
              <Route path="/desktop-auth" element={<DesktopAuth />} />
              <Route path="/oauth/finish" element={<OAuthFinish />} />
              <Route path="/documentation" element={<MainLayout><DocumentationPage /></MainLayout>} />

              {DesignSystem && <Route path="/design-system" element={<Suspense fallback={null}><DesignSystem /></Suspense>} />}

              {/* Standalone Embeddable Chat Widget route */}
              <Route path="/embed" element={<EmbedChat />} />
              <Route path="/embed/:publishToken" element={<EmbedChat />} />

              {/* Independent Artifact share link (works signed-in or signed-out) */}
              <Route path="/artifacts/shared/:shareToken" element={<ArtifactDetail shared={true} />} />

              {/* Dashboard pages with DashboardLayout */}
              <Route path="/catalog" element={<DashboardLayout><AgentCatalog /></DashboardLayout>} />
              <Route path="/artifacts" element={<DashboardLayout><Artifacts /></DashboardLayout>} />
              <Route path="/artifacts/:artifactId" element={<DashboardLayout><ArtifactDetail /></DashboardLayout>} />
              <Route path="/dashboard" element={<DashboardLayout><Dashboard /></DashboardLayout>} />
              <Route path="/builder" element={<DashboardLayout><AgentBuilder /></DashboardLayout>} />
              <Route path="/integrations" element={<DashboardLayout><Integrations /></DashboardLayout>} />
              <Route path="/settings" element={<DashboardLayout><Settings /></DashboardLayout>} />
              <Route path="/code" element={<DashboardLayout><Suspense fallback={null}><CodeApp /></Suspense></DashboardLayout>} />
              <Route path="/code/:sessionId" element={<DashboardLayout><Suspense fallback={null}><CodeApp /></Suspense></DashboardLayout>} />
              <Route path="/chat" element={chatElement} />
              <Route path="/chat/:agentId" element={chatElement} />
              <Route path="/chats" element={chatsElement} />
              <Route path="/chats/:chatId" element={chatsElement} />
              {IS_DESKTOP_AGENT && <Route path="/desktop" element={<DashboardLayout><Chat forcedAgentId={DESKTOP_AGENT_ID} /></DashboardLayout>} />}
            </Routes>
          </ErrorBoundary>
        </BrowserRouter>
        </McpProvider>
      </AgentProvider>
    </AuthProvider>
  );
}
