import { useState, useEffect, useRef, useCallback } from 'react';
import type { ReactNode } from 'react';
import { API_BASE, apiGet, logout } from './api';
import type { AdminCtx, AdminOrder, ToastType, AdminRole } from './types';
import { Dashboard, Orders, MenuView, Users, Coupons, Broadcast, Couriers, Settings } from './views';
import { HashRouter, Routes, Route, Navigate, Link, useLocation } from 'react-router-dom';
import { LayoutDashboard, ShoppingBag, Menu, Users as UsersIcon, Tag, Megaphone as BroadcastIcon, Truck, Settings as SettingsIcon, Images, CheckCircle2, XCircle, Info, Volume2, VolumeX, X, LogOut } from 'lucide-react';
import CourierApp from './courier';
import { playBeep } from './notifications';
import { Promotions } from './promotions';

type AdminPage = 'dashboard' | 'orders' | 'menu' | 'promotions' | 'users' | 'coupons' | 'broadcast' | 'couriers' | 'settings';

interface NavDef {
  page: AdminPage;
  label: string;
  icon: ReactNode;
  superadminOnly?: boolean;
}

interface NavSection {
  title: string;
  items: NavDef[];
}

const NAV_SECTIONS: NavSection[] = [
  {
    title: 'Asosiy',
    items: [
      { page: 'dashboard', label: 'Dashboard', icon: <LayoutDashboard size={18} /> },
      { page: 'orders', label: 'Buyurtmalar', icon: <ShoppingBag size={18} /> },
    ]
  },
  {
    title: 'Katalog & Savdo',
    items: [
      { page: 'menu', label: 'Menyu', icon: <Menu size={18} /> },
      { page: 'promotions', label: 'Stories & Banner', icon: <Images size={18} /> },
      { page: 'coupons', label: 'Kuponlar', icon: <Tag size={18} /> },
    ]
  },
  {
    title: 'Boshqaruv',
    items: [
      { page: 'users', label: 'Foydalanuvchilar', icon: <UsersIcon size={18} /> },
      { page: 'couriers', label: 'Kuryerlar', icon: <Truck size={18} /> },
      { page: 'broadcast', label: 'Broadcast', icon: <BroadcastIcon size={18} />, superadminOnly: true },
    ]
  },
  {
    title: 'Tizim',
    items: [
      { page: 'settings', label: 'Sozlamalar', icon: <SettingsIcon size={18} />, superadminOnly: true },
    ]
  }
];

interface AuthResponse {
  valid?: boolean;
  is_admin?: boolean;
  token?: string;
  role?: AdminRole;
  reason?: string;
  error?: string;
}

async function readAuthResponse(response: Response): Promise<AuthResponse> {
  let data: AuthResponse;
  try {
    data = await response.json() as AuthResponse;
  } catch {
    throw new Error(`Admin server noto'g'ri javob qaytardi (${response.status})`);
  }
  if (!response.ok) {
    throw new Error(data.reason || data.error || `Admin server xatosi (${response.status})`);
  }
  return data;
}

interface ToastItem {
  id: number;
  msg: string;
  type: ToastType;
}

function ToastContainer({ toasts }: { toasts: ToastItem[] }) {
  return (
    <div id="toast-container">
      {toasts.map(t => (
        <div key={t.id} className="toast"
          style={{ backgroundColor: t.type === 'success' ? 'var(--success)' : t.type === 'error' ? 'var(--error)' : 'var(--info)' }}>
          <span style={{ display: 'inline-flex', alignItems: 'center' }}>
            {t.type === 'success' ? <CheckCircle2 size={16} aria-hidden="true" /> : t.type === 'error' ? <XCircle size={16} aria-hidden="true" /> : <Info size={16} aria-hidden="true" />}
          </span>
          <span>{t.msg}</span>
        </div>
      ))}
    </div>
  );
}

function Login({ onAuth, showToast }: {
  onAuth: (token: string, user: Record<string, unknown>, role: AdminRole) => void;
  showToast: (msg: string, type?: ToastType) => void;
}) {
  const temporaryHost = import.meta.env.DEV
    || window.location.hostname === 'localhost'
    || window.location.hostname === '127.0.0.1'
    || /\.(trycloudflare\.com|loca\.lt)$/.test(window.location.hostname);
  const [tab, setTab] = useState<'telegram' | 'pin'>(() => temporaryHost ? 'pin' : 'telegram');
  const [pin, setPin] = useState('');
  const widgetRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    window.onTelegramAuth = async (tgUser: Record<string, unknown>) => {
      showToast('Tekshirilmoqda...', 'info');
      try {
        const res = await fetch(`${API_BASE}/api/auth/verify`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(tgUser)
        });
        const data = await readAuthResponse(res);
        if (data.valid && data.is_admin && data.token) {
          sessionStorage.setItem('admin_token', data.token);
          sessionStorage.setItem('admin_user', JSON.stringify(tgUser));
          sessionStorage.setItem('admin_role', data.role || 'staff');
          onAuth(data.token, tgUser, data.role || 'staff');
          showToast('Xush kelibsiz!', 'success');
        } else {
          showToast(data.reason || "Sizda admin ruxsati yo'q!", 'error');
        }
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Server bilan aloqa uzildi', 'error');
      }
    };

    const script = document.createElement('script');
    script.async = true;
    script.src = 'https://telegram.org/js/telegram-widget.js?22';
    const botLogin = String(import.meta.env.VITE_BOT_USERNAME || 'foood_city_official_bot').replace(/^@/, '');
    script.setAttribute('data-telegram-login', botLogin);
    script.setAttribute('data-size', 'large');
    script.setAttribute('data-radius', '8');
    script.setAttribute('data-onauth', 'onTelegramAuth(user)');
    script.setAttribute('data-request-access', 'write');
    widgetRef.current?.appendChild(script);

    return () => { delete window.onTelegramAuth; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function onPinLogin(): Promise<void> {
    if (pin.length !== 6) { showToast('6 xonali PIN kod kiriting!', 'error'); return; }
    showToast('Tekshirilmoqda...', 'info');
    try {
      const res = await fetch(`${API_BASE}/api/auth/pin`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pin })
      });
      const data = await readAuthResponse(res);
      if (data.valid && data.token) {
        const pinUser = { first_name: 'Admin', id: 'pin' };
        sessionStorage.setItem('admin_token', data.token);
        sessionStorage.setItem('admin_user', JSON.stringify(pinUser));
        sessionStorage.setItem('admin_role', 'superadmin');
        onAuth(data.token, pinUser, 'superadmin');
        showToast('Xush kelibsiz!', 'success');
      } else {
        showToast(data.reason || "Noto'g'ri PIN kod!", 'error');
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Server bilan aloqa uzildi', 'error');
    }
  }

  return (
    <section id="login-page">
      <div className="login-card">
        <div className="login-logo" style={{ display: 'flex', justifyContent: 'center' }}>
          <img
            src="/images/gusto-logo.webp"
            alt="GUSTO BY EGO"
            style={{ width: 84, height: 84, borderRadius: 20, objectFit: 'contain', background: '#FFFFFF', padding: 4 }}
          />
        </div>
        <h1 className="login-title">GUSTO</h1>
        <p className="login-subtitle">BY EGO • Restaurant Admin Panel</p>
        {temporaryHost && (
          <p className="login-host-notice">
            Vaqtinchalik yoki lokal manzilda Telegram login domeni tasdiqlanmagan bo'lishi mumkin.
            Admin PIN orqali kiring.
          </p>
        )}

        <div className="login-tabs">
          <button className={`login-tab-btn${tab === 'telegram' ? ' active' : ''}`} onClick={() => setTab('telegram')}>Telegram</button>
          <button className={`login-tab-btn${tab === 'pin' ? ' active' : ''}`} onClick={() => setTab('pin')}>PIN Kod</button>
        </div>

        <div style={{ display: tab === 'telegram' ? 'block' : 'none' }}>
          <div ref={widgetRef}></div>
        </div>

        <div style={{ display: tab === 'pin' ? 'block' : 'none' }}>
          <div className="form-group">
            <input type="password" className="form-input" placeholder="6 xonali PIN kod" maxLength={6}
              value={pin} onChange={e => setPin(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') onPinLogin(); }}
              style={{ textAlign: 'center', fontSize: '1.5rem', letterSpacing: '0.5rem' }} />
          </div>
          <button className="btn btn-primary" onClick={onPinLogin} style={{ width: '100%', justifyContent: 'center', padding: '0.8rem' }}>Kirish</button>
        </div>
      </div>
    </section>
  );
}

interface ModalState {
  title: string;
  body: ReactNode;
  footer: ReactNode;
}

function AppContent({ onAuth, showToast }: { onAuth: (token: string) => void; showToast: (msg: string, type?: ToastType) => void }) {
  const [modal, setModal] = useState<ModalState | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const location = useLocation();
  const currentPage = location.pathname.replace(/^\//, '') || 'dashboard';
  const currentPageRef = useRef(currentPage);
  currentPageRef.current = currentPage;
  const mainContentRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    mainContentRef.current?.scrollTo({ top: 0 });
  }, [currentPage]);

  const openModal = useCallback((title: string, body: ReactNode, footer: ReactNode = null) => {
    setModal({ title, body, footer });
  }, []);
  const closeModal = useCallback(() => setModal(null), []);
  const bumpRefresh = useCallback(() => setRefreshTick(t => t + 1), []);

  const [isMuted, setIsMuted] = useState(() => localStorage.getItem('foodcity_admin_muted') === 'true');
  const isMutedRef = useRef(isMuted);
  isMutedRef.current = isMuted;

  const toggleMute = () => {
    setIsMuted(prev => {
      const next = !prev;
      localStorage.setItem('foodcity_admin_muted', String(next));
      return next;
    });
  };

  useEffect(() => {
    const token = sessionStorage.getItem('admin_token');
    if (!token) return;
    if (window.Notification && Notification.permission === 'default') {
      Notification.requestPermission();
    }

    const rawSeen = sessionStorage.getItem('seen_new_order_ids');
    let parsedSeen: string[] = [];
    if (rawSeen) {
      try {
        const candidate = JSON.parse(rawSeen);
        if (Array.isArray(candidate)) parsedSeen = candidate.map(String);
      } catch {
        parsedSeen = [];
      }
    }
    const seenIds = new Set<string>(parsedSeen);
    let isFirstCheck = rawSeen === null;

    function persistSeenIds(): void {
      sessionStorage.setItem('seen_new_order_ids', JSON.stringify(Array.from(seenIds).slice(-200)));
    }

    async function checkForNewOrders(): Promise<void> {
      if (document.visibilityState !== 'visible') return;
      try {
        const orders = await apiGet<AdminOrder[]>('/api/admin/orders?status=new&limit=10');
        if (!Array.isArray(orders)) return;

        if (isFirstCheck) {
          orders.forEach(o => seenIds.add(o.id));
          isFirstCheck = false;
          persistSeenIds();
          return;
        }

        const freshOrders = orders.filter(o => !seenIds.has(o.id));
        if (freshOrders.length === 0) return;

        freshOrders.forEach(o => seenIds.add(o.id));
        persistSeenIds();

        if (!isMutedRef.current) {
          playBeep();
        }
        const msg = freshOrders.length === 1
          ? `Yangi buyurtma keldi: #${freshOrders[0].id}`
          : `${freshOrders.length} ta yangi buyurtma keldi!`;
        showToast(msg, 'success');
        if (window.Notification && Notification.permission === 'granted') {
          new Notification('GUSTO — Yangi Buyurtma', { body: msg });
        }
        if (currentPageRef.current === 'orders' || currentPageRef.current === 'dashboard') {
          setRefreshTick(t => t + 1);
        }
      } catch (e) {
        console.warn('Order check failed:', e);
      }
    }

    checkForNewOrders();
    const interval = setInterval(checkForNewOrders, 10000);
    return () => clearInterval(interval);
  }, [showToast]);

  const adminRole = (sessionStorage.getItem('admin_role') || 'staff') as AdminRole;
  const isSuperAdmin = adminRole === 'superadmin';
  const ctx: AdminCtx = { showToast, openModal, closeModal, refreshTick, bumpRefresh, adminRole };

  const adminUser = (() => {
    try {
      return JSON.parse(sessionStorage.getItem('admin_user') || '{}');
    } catch {
      return {};
    }
  })();

  useEffect(() => {
    if (!modal) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeModal();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [modal, closeModal]);

  return (
    <>
      <main id="app">
        <aside className="sidebar">
          <div className="sidebar-brand">
            <div className="sidebar-brand-badge" style={{ background: '#161211', border: '1px solid rgba(217,38,44,0.45)', overflow: 'hidden', padding: 2 }}>
              <img src="/images/gusto-logo.webp" alt="GUSTO" style={{ width: '100%', height: '100%', objectFit: 'contain', borderRadius: 8, background: '#fff' }} />
            </div>
            <div className="sidebar-brand-info">
              <span className="sidebar-brand-title">GUSTO</span>
              <span className="sidebar-brand-sub">BY EGO • Admin</span>
            </div>
          </div>

          <div className="nav-list">
            {NAV_SECTIONS.map((section, sIdx) => {
              const visibleItems = section.items.filter(n => !n.superadminOnly || isSuperAdmin);
              if (visibleItems.length === 0) return null;
              return (
                <div key={sIdx} className="nav-section">
                  <div className="nav-section-title">{section.title}</div>
                  <ul style={{ listStyle: 'none' }}>
                    {visibleItems.map(n => (
                      <li key={n.page} className={`nav-item${currentPage === n.page ? ' active' : ''}`}>
                        <Link
                          to={`/${n.page}`}
                          className="nav-link"
                          title={n.label}
                          aria-current={currentPage === n.page ? 'page' : undefined}
                        >
                          {n.icon}
                          <span>{n.label}</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>

          <div className="sidebar-footer">
            <div className="sidebar-user-card">
              <div className="sidebar-user-info">
                <div className="sidebar-user-avatar">
                  {(adminUser.first_name || 'A').charAt(0).toUpperCase()}
                </div>
                <div className="sidebar-user-meta">
                  <span className="sidebar-user-name">{adminUser.first_name || 'Admin'}</span>
                  <span className="sidebar-user-role">{adminRole === 'superadmin' ? 'Superadmin' : 'Menejer'}</span>
                </div>
              </div>
            </div>

            <div className="sidebar-actions-row">
              <button
                type="button"
                className="sidebar-action-btn"
                onClick={toggleMute}
                title={isMuted ? "Ovozli bildirishnomani yoqish" : "Ovozli bildirishnomani o'chirish"}
              >
                <span style={{ display: 'inline-flex', alignItems: 'center' }}>{isMuted ? <VolumeX size={15} aria-hidden="true" /> : <Volume2 size={15} aria-hidden="true" />}</span>
                <span>{isMuted ? "O'chiq" : "Yoniq"}</span>
              </button>
              <button
                type="button"
                className="sidebar-action-btn logout"
                onClick={() => { logout(); onAuth(''); }}
                title="Tizimdan chiqish"
              >
                <LogOut size={15} aria-hidden="true" />
                <span>Chiqish</span>
              </button>
            </div>
          </div>
        </aside>

        <section className="main-content" ref={mainContentRef}>
          <div key={currentPage} className="admin-view-enter">
            <Routes>
              <Route path="/" element={<Navigate to="/dashboard" replace />} />
              <Route path="/dashboard" element={<Dashboard ctx={ctx} />} />
              <Route path="/orders" element={<Orders ctx={ctx} />} />
              <Route path="/menu" element={<MenuView ctx={ctx} />} />
              <Route path="/promotions" element={<Promotions ctx={ctx} />} />
              <Route path="/users" element={<Users ctx={ctx} />} />
              <Route path="/coupons" element={<Coupons ctx={ctx} />} />
              <Route path="/couriers" element={<Couriers ctx={ctx} />} />
              <Route path="/broadcast" element={isSuperAdmin ? <Broadcast ctx={ctx} /> : <Navigate to="/dashboard" replace />} />
              <Route path="/settings" element={isSuperAdmin ? <Settings ctx={ctx} /> : <Navigate to="/dashboard" replace />} />
            </Routes>
          </div>
        </section>
      </main>

      {modal && (
        <div className="modal-overlay" onClick={e => { if (e.target === e.currentTarget) closeModal(); }}>
          <div className="modal" role="dialog" aria-modal="true" aria-label={modal.title}>
            <div className="modal-header">
              <h3>{modal.title}</h3>
              <button className="btn btn-outline" onClick={closeModal} style={{ padding: '0.35rem 0.5rem', display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }} aria-label="Yopish">
                <X size={16} aria-hidden="true" />
              </button>
            </div>
            <div className="modal-body">{modal.body}</div>
            <div className="modal-footer">{modal.footer}</div>
          </div>
        </div>
      )}
    </>
  );
}

export default function App() {
  const [token, setToken] = useState<string | null>(() => sessionStorage.getItem('admin_token'));
  const [role, setRole] = useState<AdminRole | null>(() => (sessionStorage.getItem('admin_role') as AdminRole | null));
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const toastId = useRef(0);

  const showToast = useCallback((msg: string, type: ToastType = 'success') => {
    const id = ++toastId.current;
    setToasts(t => [...t, { id, msg, type }]);
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), 3000);
  }, []);

  const handleAuth = useCallback((tk: string, _user: Record<string, unknown>, r: AdminRole) => {
    setToken(tk);
    setRole(r);
  }, []);

  const handleLogout = useCallback(() => {
    logout(); // sessionStorage.clear() + reload — token/role holati shu bilan tozalanadi
  }, []);

  return (
    <HashRouter>
      <ToastContainer toasts={toasts} />
      {!token || !role ? (
        <Login showToast={showToast} onAuth={handleAuth} />
      ) : role === 'courier' ? (
        <CourierApp showToast={showToast} onLogout={handleLogout} />
      ) : (
        <AppContent onAuth={setToken} showToast={showToast} />
      )}
    </HashRouter>
  );
}
