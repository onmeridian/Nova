import React, { useState, useEffect, useLayoutEffect, useRef } from 'react';
import { Link, useLocation, useNavigate, Navigate } from 'react-router-dom';
import {
  LayoutDashboard, Bot, PlusCircle, MessageSquare, FileText,
  PanelLeft, Blocks, Menu, Settings, Search, Code2
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import Button from '../components/Button';
import BrandLockup from '../components/BrandLockup';
import ChatsLink from '../components/ChatsLink';
import PageEnter from '../components/PageEnter';
import SidebarAgents from '../components/SidebarAgents';
import { AvatarPicker, useUserAvatar } from '../components/UserAvatar';
import AccountMenu from '../components/AccountMenu';
import CommandPalette from '../components/CommandPalette';
import ThemeToggle from '../components/ThemeToggle';
import ConnectionBanner from '../components/ConnectionBanner';
import { BACK_KEY } from '../features/code/backTarget.js';

const sidebarLinks = [
  { label: 'Overview', icon: LayoutDashboard, href: '/dashboard' },
  { label: 'My Agents', icon: Bot, href: '/catalog' },
  { label: 'Chats', icon: MessageSquare, href: '/chats' },
  { label: 'Artifacts', icon: FileText, href: '/artifacts' },
  { group: 'Build', label: 'Agent Builder', icon: PlusCircle, href: '/builder' },
  { label: 'Nova Code', icon: Code2, href: '/code' },
  { label: 'Integrations', icon: Blocks, href: '/integrations' },
  { group: 'Account', label: 'Settings', icon: Settings, href: '/settings' },
];

const SIDEBAR_KEY = 'nova_sidebar_collapsed';
const isNarrow = () => window.innerWidth < 768;

export default function DashboardLayout({ children }) {
  const [savedCollapsed, setSavedCollapsed] = useState(
    () => isNarrow() || localStorage.getItem(SIDEBAR_KEY) === 'true'
  );
  // Nova Code starts with icons only, without changing the saved preference
  const [codeCollapsed, setCodeCollapsed] = useState(true);
  const [showLogoutConfirm, setShowLogoutConfirm] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const isCode = /^\/code(\/|$)/.test(location.pathname);
  const collapsed = isCode ? codeCollapsed : savedCollapsed;
  const setCollapsed = isCode ? setCodeCollapsed : setSavedCollapsed;
  const { logout, isAuthenticated, signedOut, user } = useAuth();

  // Responsive: auto-collapse on tablet/mobile screens
  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth < 768) {
        setSavedCollapsed(true);
        setCodeCollapsed(true);
      }
    };
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  // Remember the desktop preference; the mobile drawer is always transient
  useEffect(() => {
    if (!isNarrow()) localStorage.setItem(SIDEBAR_KEY, String(savedCollapsed));
  }, [savedCollapsed]);

  // Nova Code's back button returns to the last page seen outside it
  useEffect(() => {
    if (!isCode) sessionStorage.setItem(BACK_KEY, location.pathname + location.search);
  }, [isCode, location.pathname, location.search]);

  // Close the mobile drawer after navigating
  useEffect(() => {
    if (!isNarrow()) return;
    setSavedCollapsed(true);
    setCodeCollapsed(true);
  }, [location.pathname]);

  // Ctrl/Cmd + K opens the command palette, Escape dismisses dialogs
  useEffect(() => {
    const handleKey = (e) => {
      // the editor and terminal keep their own Ctrl+K
      if (e.defaultPrevented || e.target?.closest?.('.monaco-editor, .xterm')) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPaletteOpen((open) => !open);
      } else if (e.key === 'Escape') {
        setShowLogoutConfirm(false);
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, []);

  // Matches the agent chat (/chat, /chat/:agentId) AND the persona chats
  // (/chats, /chats/:chatId) — both fill the space beside the sidebar.
  const isChatMode = location.pathname.startsWith('/chat');

  const avatar = useUserAvatar(user);
  const [avatarPickerOpen, setAvatarPickerOpen] = useState(false);

  // Slide the marker to the current page's link
  const navRef = useRef(null);
  const [markerTop, setMarkerTop] = useState(null);
  useLayoutEffect(() => {
    const link = navRef.current?.querySelector('[data-active="true"]');
    setMarkerTop(link ? link.offsetTop + (link.offsetHeight - 18) / 2 : null);
  }, [location.pathname, collapsed]);

  if (!isAuthenticated) {
    const from = signedOut ? undefined : location.pathname + location.search + location.hash;
    return <Navigate to="/login" replace state={{ from }} />;
  }

  const handleConfirmLogout = () => {
    logout();
    navigate('/login');
  };

  const userName = user?.name || user?.username || 'Admin User';
  const userEmail = user?.email || 'admin@meridian.com';

  const pageTitle =
    sidebarLinks.find((link) => location.pathname.startsWith(link.href))?.label || 'Workspace';
  const palette = <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />;

  // Chat and Nova Code fill the space beside the sidebar and bring their own headers
  const fills = isCode || isChatMode;

  return (
    <div className="flex h-screen bg-canvas overflow-hidden">
      {/* Dimmed backdrop behind the mobile drawer */}
      {!collapsed && (
        <button
          type="button"
          aria-label="Close navigation"
          onClick={() => setCollapsed(true)}
          className="md:hidden fixed inset-0 z-20 bg-black/70"
        />
      )}

      {/* ─── Sidebar ─────────────────────────────── */}
      <aside
        className={`
          vt-sidebar flex flex-col bg-surface border-r border-border transition-[width] duration-200 shrink-0 z-30
          max-md:fixed max-md:inset-y-0 max-md:left-0
          ${collapsed ? 'w-16 max-md:-translate-x-full max-md:invisible' : 'w-60'}
        `}
      >
        <div className={`flex h-14 shrink-0 items-center ${collapsed ? 'justify-center' : 'px-4'}`}>
          <BrandLockup to="/" size="md" collapsed={collapsed} className="vt-brand" />
        </div>

        {/* Nav Links */}
        <nav ref={navRef} aria-label="Main" className="relative flex-1 space-y-0.5 overflow-y-auto px-3 py-2">
          <span aria-hidden="true" className="side-marker" style={{ transform: `translateY(${markerTop ?? 0}px)`, opacity: markerTop === null ? 0 : 1 }} />
          {sidebarLinks.map((link) => {
            const active = location.pathname === link.href || (link.href !== '/' && location.pathname.startsWith(link.href));
            // ChatsLink moves between pages in one motion; nothing animates inside Nova Code
            const NavLink = isCode && link.href === '/code' ? Link : ChatsLink;
            return (
              <React.Fragment key={link.label}>
                {link.group && (collapsed
                  ? <div className="mx-2 my-2 border-t border-border" />
                  : <p className="side-group">{link.group}</p>)}
                <NavLink
                  to={link.href}
                  data-active={active}
                  aria-current={active ? 'page' : undefined}
                  className={`side-link group ${collapsed ? 'justify-center' : ''}`}
                  title={collapsed ? link.label : undefined}
                >
                  <link.icon size={17} className="shrink-0" />
                  {!collapsed && <span className="truncate">{link.label}</span>}
                </NavLink>
              </React.Fragment>
            );
          })}
          <SidebarAgents collapsed={collapsed} />
        </nav>

        <div className="border-t border-border p-2">
          {fills && (
            <button type="button" onClick={() => setCollapsed(!collapsed)} aria-expanded={!collapsed}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              className={`side-link mb-1 w-full cursor-pointer ${collapsed ? 'justify-center' : ''}`}>
              <PanelLeft size={17} className="shrink-0" />
              {!collapsed && <span>Collapse</span>}
            </button>
          )}
          <AccountMenu
            name={userName}
            email={userEmail}
            avatar={avatar}
            collapsed={collapsed}
            onChangeAvatar={() => setAvatarPickerOpen(true)}
            onLogout={() => setShowLogoutConfirm(true)}
          />
        </div>
      </aside>

      {/* ─── Main Content ────────────────────────── */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {!fills && <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border bg-surface px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setCollapsed(!collapsed)}
              className="-ml-1.5 cursor-pointer rounded-lg p-1.5 text-text-muted transition-colors hover:bg-surface-muted hover:text-text-primary"
              title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              aria-expanded={!collapsed}
            >
              <Menu size={18} className="md:hidden" />
              <PanelLeft size={18} className="max-md:hidden" />
            </button>
            <span className="truncate text-sm font-medium text-text-secondary">{pageTitle}</span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="flex h-9 cursor-pointer items-center gap-2 rounded-lg border border-border bg-surface px-3 text-[13px] text-text-muted transition-colors hover:bg-surface-muted hover:text-text-primary lg:w-64"
              aria-label="Search and jump to"
              aria-keyshortcuts="Control+K Meta+K"
            >
              <Search size={15} />
              <span className="hidden flex-1 text-left lg:inline">Search or jump to…</span>
              <kbd className="hidden font-sans text-xs sm:inline">Ctrl K</kbd>
            </button>
            <ThemeToggle />
          </div>
        </header>}

        <ConnectionBanner />

        {/* Page Content */}
        {isCode ? (
          // no key: opening a session must not rebuild the editor
          <main id="main-content" className="min-h-0 flex-1 overflow-hidden bg-canvas">{children}</main>
        ) : isChatMode ? (
          <PageEnter as="main" fadeOnly key={location.pathname.split('/')[1]} id="main-content" className="min-h-0 flex-1 overflow-hidden bg-canvas">{children}</PageEnter>
        ) : (
          <PageEnter as="main" key={location.pathname} id="main-content" className="flex-1 overflow-y-auto bg-canvas px-4 py-6 sm:px-8 sm:py-8">
            {children}
          </PageEnter>
        )}
      </div>

      {palette}

      {avatarPickerOpen && (
        <AvatarPicker user={user} name={userName} onClose={() => setAvatarPickerOpen(false)} />
      )}

      {/* ─── LOGOUT CONFIRMATION MODAL ─── */}
      {showLogoutConfirm && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-black/50 backdrop-blur-xs animate-in fade-in duration-200">
          <div role="dialog" aria-modal="true" aria-labelledby="logout-title" className="w-full max-w-sm rounded-2xl border border-border bg-surface p-6 shadow-xl">
            <h2 id="logout-title" className="text-base">Log out of Nova?</h2>
            <p className="mb-6 mt-1.5 text-sm text-text-secondary">Your agents keep running. You will need to sign in again to manage them.</p>
            <div className="flex gap-3">
              <Button
                variant="secondary"
                onClick={() => setShowLogoutConfirm(false)}
                className="flex-1"
              >
                Cancel
              </Button>
              <Button
                variant="danger"
                onClick={handleConfirmLogout}
                className="flex-1"
              >
                Log out
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
