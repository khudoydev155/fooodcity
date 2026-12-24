import { useState, useEffect, useLayoutEffect, useRef, useCallback, useMemo } from 'react';
import { safeCssUrl, sanitizeHttpUrl } from '../shared/safeUrl';
import {
  AlertTriangle,
  ArrowLeft,
  Award,
  Banknote,
  Bell,
  Bike,
  Briefcase,
  Check,
  CheckCircle2,
  ChefHat,
  Clock,
  Clock3,
  Code2,
  Coffee,
  Coins,
  Compass,
  CreditCard,
  Crown,
  Flame,
  Gift,
  GraduationCap,
  Headset,
  Heart,
  Home,
  Info,
  Instagram,
  Languages,
  Loader2,
  Mail,
  MapPin,
  Menu as MenuIcon,
  Moon,
  Music,
  Package,
  PackageCheck,
  Palette,
  Pencil,
  Phone,
  RefreshCw,
  Rocket,
  Search,
  Send,
  Shield,
  ShoppingBag,
  ShoppingCart,
  Smile,
  Sparkles,
  Star,
  Store,
  Sun,
  Tag,
  Truck,
  User,
  UtensilsCrossed,
  X,
  Zap,
} from 'lucide-react';
import { API_BASE, tg, supabaseClient, user, lang, strings, categoryGradients, DEFAULT_GRADIENT, DELIVERY_FEE, authHeaders, menuItemImageUrl } from './config';
import { AVATARS, AVATAR_KEY, saveAvatar } from './avatars';
import { t } from './i18n';
import { ClickLogo, PaymeLogo, CashLogo } from './PaymentIcons';
import type { MenuItem, Category, Cart, AppliedCoupon, UserOrder, OrderStatus, Profile, Avatar, Promotion } from './types';

interface PublicBranch {
  id?: string;
  name_uz?: string;
  name_ru?: string;
  name_en?: string;
  latitude?: number | null;
  longitude?: number | null;
  lat?: number | null;
  lon?: number | null;
  lng?: number | null;
  radius_km?: number | null;
  min_order_amount?: number | null;
  is_active?: boolean;
  delivery_enabled?: boolean;
  delivery_available?: boolean;
}

interface PricingConfig {
  deliveryFee: number;
  maxRadiusKm: number;
  pointValueUzs: number;
  maxDiscountPercent: number;
}

interface TrackingPayment {
  method: 'cash' | 'click' | 'payme';
  status: 'pending' | 'paid' | 'rejected' | 'cancelled';
  receiptUrl?: string | null;
  total: number;
  paymentUrl?: string | null;
}

type Page = 'menu' | 'cart' | 'orders' | 'wishlist' | 'profile' | 'contact' | 'success' | 'tracking';
type OrdersState = UserOrder[] | null | 'error' | 'no-auth';
type FulfillmentMode = 'delivery' | 'pickup';

const CART_STORAGE_KEY = 'gusto_miniapp_cart_v1';

const BOT_USERNAME = String(import.meta.env.VITE_BOT_USERNAME || 'foood_city_official_bot').replace(/^@/, '');

const gradFor = (item: MenuItem): string =>
  categoryGradients[item.categories?.name_en || 'Other'] || DEFAULT_GRADIENT;
const nameFor = (item: MenuItem): string =>
  (item[`name_${lang}`] as string | undefined) || item.name_uz;

function createConfetti(): void {
  for (let i = 0; i < 50; i++) {
    const c = document.createElement('div');
    c.className = 'confetti';
    c.style.left = Math.random() * 100 + 'vw';
    c.style.backgroundColor = ['#E8001C', '#FF6B00', '#FFB800', '#00C853'][Math.floor(Math.random() * 4)];
    c.style.animationDelay = Math.random() * 2 + 's';
    document.body.appendChild(c);
    setTimeout(() => c.remove(), 3000);
  }
}

interface NominatimAddress {
  road?: string; street?: string; house_number?: string;
  neighbourhood?: string; suburb?: string;
  city?: string; town?: string; village?: string;
}

async function reverseGeocode(lat: number, lon: number): Promise<string | null> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 5000);
  try {
    const res = await fetch(
      `https://nominatim.openstreetmap.org/reverse?lat=${lat}&lon=${lon}&format=json&accept-language=uz`,
      { headers: { 'Accept-Language': 'uz,ru,en' }, signal: controller.signal }
    );
    clearTimeout(timeoutId);
    const data: { address?: NominatimAddress; display_name?: string } = await res.json();
    if (!data || !data.address) return null;
    const addr = data.address;
    const parts: string[] = [];
    if (addr.road || addr.street) parts.push((addr.road || addr.street)!);
    if (addr.house_number) parts.push(addr.house_number);
    if (addr.neighbourhood || addr.suburb) parts.push((addr.neighbourhood || addr.suburb)!);
    if (addr.city || addr.town || addr.village) parts.push((addr.city || addr.town || addr.village)!);
    return parts.length > 0 ? parts.join(', ') : data.display_name || null;
  } catch (e) {
    clearTimeout(timeoutId);
    console.error('Geocode error:', e);
    return null;
  }
}

function formatUzPhone(value: string): string {
  const digits = value.replace(/\D/g, '');
  if (!digits) return '';
  let core = digits;
  if (core.startsWith('998')) {
    core = core.slice(3);
  }
  core = core.slice(0, 9);
  let res = '+998';
  if (core.length > 0) res += ' (' + core.slice(0, 2);
  if (core.length >= 2) res += ') ' + core.slice(2, 5);
  if (core.length >= 5) res += '-' + core.slice(5, 7);
  if (core.length >= 7) res += '-' + core.slice(7, 9);
  return res;
}

function safeStorageGet(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeStorageSet(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Restricted WebView storage fallback
  }
}

function safeStorageRemove(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch {
    // Restricted WebView storage fallback
  }
}

function readStoredWishlist(): string[] {
  try {
    const parsed = JSON.parse(localStorage.getItem('wishlist') || '[]');
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}

function readStoredCart(): Cart {
  try {
    const raw = localStorage.getItem(CART_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Record<string, { item?: MenuItem; qty?: number }>;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const safeCart: Cart = {};
    Object.entries(parsed).forEach(([key, entry]) => {
      const qty = Math.trunc(Number(entry?.qty ?? 0));
      if (entry?.item && typeof entry.item.id === 'string' && qty > 0 && qty <= 99) {
        safeCart[key] = { item: entry.item, qty };
      }
    });
    return safeCart;
  } catch {
    return {};
  }
}

function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 6371 * (2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a)));
}

function extractDeepOrderId(): string | null {
  try {
    const params = new URLSearchParams(window.location.search);
    const queryOrder = (params.get('order_id') || '').trim().replace(/^#/, '');
    if (queryOrder) return queryOrder;
    const startParam = (tg.initDataUnsafe?.start_param || '').trim();
    if (startParam.startsWith('order_')) {
      return startParam.slice('order_'.length).trim().replace(/^#/, '') || null;
    }
  } catch {
    return null;
  }
  return null;
}

function AvatarGlyph({ icon, size = 22 }: { icon: Avatar['icon']; size?: number }) {
  const props = { size, strokeWidth: 2.2, color: '#FFFFFF', 'aria-hidden': true as const };
  switch (icon) {
    case 'flame': return <Flame {...props} />;
    case 'briefcase': return <Briefcase {...props} />;
    case 'chef': return <ChefHat {...props} />;
    case 'code': return <Code2 {...props} />;
    case 'coffee': return <Coffee {...props} />;
    case 'music': return <Music {...props} />;
    case 'search': return <Search {...props} />;
    case 'rocket': return <Rocket {...props} />;
    case 'crown': return <Crown {...props} />;
    case 'sparkles': return <Sparkles {...props} />;
    case 'award': return <Award {...props} />;
    case 'heart': return <Heart {...props} />;
    case 'palette': return <Palette {...props} />;
    case 'star': return <Star {...props} />;
    case 'zap': return <Zap {...props} />;
    case 'compass': return <Compass {...props} />;
    case 'graduation': return <GraduationCap {...props} />;
    case 'smile': return <Smile {...props} />;
    case 'shield': return <Shield {...props} />;
    default: return <User {...props} />;
  }
}

export default function App() {
  const [splashVisible, setSplashVisible] = useState(true);
  const [splashFading, setSplashFading] = useState(false);
  const [page, setPage] = useState<Page>('menu');
  const [toast, setToast] = useState<{ msg: string; show: boolean }>({ msg: '', show: false });
  const [menuItems, setMenuItems] = useState<MenuItem[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [menuLoading, setMenuLoading] = useState(true);
  const [menuError, setMenuError] = useState('');
  const [promotions, setPromotions] = useState<Promotion[]>([]);
  const [activeBannerIndex, setActiveBannerIndex] = useState(0);
  const [bannerDirection, setBannerDirection] = useState<'next' | 'previous'>('next');
  const [selectedProduct, setSelectedProduct] = useState<MenuItem | null>(null);
  const [selectedStoryIndex, setSelectedStoryIndex] = useState<number | null>(null);
  const [showMenuDrawer, setShowMenuDrawer] = useState(false);
  const [cart, setCart] = useState<Cart>(readStoredCart);
  const [pricingConfig, setPricingConfig] = useState<PricingConfig>({
    deliveryFee: DELIVERY_FEE,
    maxRadiusKm: 15,
    pointValueUzs: 10,
    maxDiscountPercent: 30,
  });
  const [branches, setBranches] = useState<PublicBranch[]>([]);
  const [geoCoords, setGeoCoords] = useState<{ lat: number; lon: number } | null>(null);
  const [wishlist, setWishlist] = useState<string[]>(readStoredWishlist);
  const [currentCat, setCurrentCat] = useState<string>('all');
  const [search, setSearch] = useState('');
  const [appliedCoupon, setAppliedCoupon] = useState<AppliedCoupon | null>(null);
  const [couponCode, setCouponCode] = useState('');
  const [couponMsg, setCouponMsg] = useState<{ text: string; color: string }>({ text: '', color: '' });
  const [usePoints, setUsePoints] = useState(false);
  const [userPoints, setUserPoints] = useState(0);
  const [address, setAddress] = useState('');
  const [addressDisabled, setAddressDisabled] = useState(false);
  const [note, setNote] = useState('');
  const [availablePaymentMethods, setAvailablePaymentMethods] = useState<{ cash: boolean; click: boolean; payme: boolean }>({
    cash: true,
    click: false,
    payme: false,
  });
  const [cashRestricted, setCashRestricted] = useState<boolean>(false);
  const [cashRestrictedReason, setCashRestrictedReason] = useState<string | null>(null);
  const [paymentMethod, setPaymentMethod] = useState<'click' | 'payme' | 'cash'>('cash');
  const [ordering, setOrdering] = useState(false);
  const [payingNow, setPayingNow] = useState(false);
  const [orders, setOrders] = useState<OrdersState>(null);
  const [profile, setProfile] = useState<Profile>({ points: 0, orders: 0, spent: 0 });
  const [phoneVerified, setPhoneVerified] = useState<boolean | null>(null);
  const [phoneNumber, setPhoneNumber] = useState<string | null>(null);
  const [customerPhone, setCustomerPhone] = useState<string>(() => safeStorageGet('foodcity-customer-phone') || '');
  const [phoneError, setPhoneError] = useState<string>('');
  const [fulfillmentMode, setFulfillmentMode] = useState<FulfillmentMode>('delivery');
  const [cancelOrderId, setCancelOrderId] = useState<string | null>(null);
  const [cancellingOrderId, setCancellingOrderId] = useState<string | null>(null);
  const [theme, setTheme] = useState<'light' | 'dark'>(() =>
    safeStorageGet('foodcity-theme') === 'dark' ? 'dark' : 'light'
  );
  const [successOrderNum, setSuccessOrderNum] = useState('');
  const [successPoints, setSuccessPoints] = useState<string | null>(null);
  const [trackingId, setTrackingId] = useState<string | null>(null);
  const [trackingStatus, setTrackingStatus] = useState<OrderStatus | null>(null);
  const [trackingFulfillmentMode, setTrackingFulfillmentMode] = useState<FulfillmentMode>('delivery');
  const [trackingPayment, setTrackingPayment] = useState<TrackingPayment | null>(null);
  const [showRating, setShowRating] = useState(false);
  const [avatarModalOpen, setAvatarModalOpen] = useState(false);
  const [avatarId, setAvatarId] = useState<string>(() => safeStorageGet(AVATAR_KEY) || 'm1');
  const [useTelegramPhoto, setUseTelegramPhoto] = useState(() =>
    Boolean(tg.initDataUnsafe?.user?.photo_url) && safeStorageGet('foodcity-profile-photo') !== 'avatar'
  );
  const [cartBump, setCartBump] = useState(false);

  const toastTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const trackingInterval = useRef<ReturnType<typeof setInterval> | null>(null);
  const trackingPaymentUrlRef = useRef<string | null>(null);
  const trackingIdRef = useRef<string | null>(null);
  trackingIdRef.current = trackingId;
  const checkoutIdemKeyRef = useRef<string | null>(null);
  const geo = useRef<{ lat: number | null; lon: number | null }>({ lat: null, lon: null });
  const categoriesRef = useRef<Category[]>([]);
  categoriesRef.current = categories;
  const pageRef = useRef<Page>(page);
  const menuLoadController = useRef<AbortController | null>(null);
  const bannerTouchStart = useRef<number | null>(null);
  pageRef.current = page;

  const avatar: Avatar = AVATARS.find(a => a.id === avatarId) || AVATARS[0];
  const telegramPhoto = useTelegramPhoto ? tg.initDataUnsafe?.user?.photo_url : undefined;

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
    safeStorageSet('foodcity-theme', theme);
  }, [theme]);

  useEffect(() => {
    const updateSafeArea = () => {
      const root = document.documentElement.style;
      const safeArea = tg.safeAreaInset;
      const contentSafeArea = tg.contentSafeAreaInset;
      root.setProperty('--telegram-safe-area-top', `${safeArea?.top ?? 0}px`);
      root.setProperty('--telegram-safe-area-right', `${safeArea?.right ?? 0}px`);
      root.setProperty('--telegram-safe-area-bottom', `${safeArea?.bottom ?? 0}px`);
      root.setProperty('--telegram-safe-area-left', `${safeArea?.left ?? 0}px`);
      root.setProperty('--telegram-content-safe-area-top', `${contentSafeArea?.top ?? 0}px`);
      root.setProperty('--telegram-content-safe-area-bottom', `${contentSafeArea?.bottom ?? 0}px`);
    };
    const eventNames = ['safeAreaChanged', 'contentSafeAreaChanged', 'viewportChanged'];
    updateSafeArea();
    eventNames.forEach(eventName => tg.onEvent?.(eventName, updateSafeArea));
    window.addEventListener('resize', updateSafeArea);
    return () => {
      eventNames.forEach(eventName => tg.offEvent?.(eventName, updateSafeArea));
      window.removeEventListener('resize', updateSafeArea);
    };
  }, []);

  const showToast = useCallback((msg: string) => {
    setToast({ msg, show: true });
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(t => ({ ...t, show: false })), 2500);
  }, []);

  const reconcileCartWithMenu = useCallback((latestMenu: MenuItem[]) => {
    const byId = new Map(latestMenu.map(item => [item.id, item]));
    let removedAny = false;
    setCart(prev => {
      const entries = Object.entries(prev);
      if (entries.length === 0) return prev;
      let changed = false;
      const next: Cart = {};
      for (const [id, entry] of entries) {
        const fresh = byId.get(id);
        if (!fresh || !fresh.is_available) {
          removedAny = true;
          changed = true;
          continue;
        }
        if (fresh.price !== entry.item.price || fresh.name_uz !== entry.item.name_uz || fresh.image_url !== entry.item.image_url) {
          changed = true;
        }
        next[id] = { item: fresh, qty: entry.qty };
      }
      return changed ? next : prev;
    });
    if (removedAny) {
      showToast(t('menuUpdatedCart', lang));
    }
  }, [showToast]);

  const loadMenu = useCallback(async (): Promise<void> => {
    menuLoadController.current?.abort();
    const controller = new AbortController();
    menuLoadController.current = controller;
    setMenuLoading(true);
    setMenuError('');
    try {
      const res = await fetch(`${API_BASE}/api/menu`, { signal: controller.signal });
      if (!res.ok) throw new Error(`Menyu serverida xatolik (${res.status})`);
      const payload: unknown = await res.json();
      if (!Array.isArray(payload)) throw new Error("Menyu ma'lumotlari noto'g'ri formatda");
      const items = (payload as MenuItem[]).map(item => ({
        ...item,
        image_url: menuItemImageUrl(item)
      }));
      setMenuItems(items);
      reconcileCartWithMenu(items);

      const catMap = new Map<string, Category>();
      items.forEach(item => {
        if (item.categories && !catMap.has(item.category_id)) {
          catMap.set(item.category_id, {
            id: item.category_id,
            name_uz: item.categories.name_uz,
            name_ru: item.categories.name_ru,
            name_en: item.categories.name_en,
            emoji: item.categories.emoji,
            sort_order: item.categories.sort_order
          });
        }
      });
      setCategories(Array.from(catMap.values()).sort((a, b) => a.sort_order - b.sort_order));
    } catch (e) {
      if (controller.signal.aborted) return;
      console.error('Menu load error:', e);
      setMenuError(e instanceof Error ? e.message : t('menuUnavailable', lang));
    } finally {
      if (!controller.signal.aborted) setMenuLoading(false);
    }
  }, [reconcileCartWithMenu]);

  // INIT
  useEffect(() => {
    void loadMenu();
    void fetch(`${API_BASE}/api/public/config`)
      .then(async res => (res.ok ? res.json() : null))
      .then((cfg: {
        delivery?: { fee?: number; max_radius_km?: number };
        loyalty?: { point_value_uzs?: number; max_discount_percent?: number };
        branches?: PublicBranch[];
      } | null) => {
        if (!cfg) return;
        setPricingConfig({
          deliveryFee: typeof cfg.delivery?.fee === 'number' && cfg.delivery.fee >= 0 ? cfg.delivery.fee : DELIVERY_FEE,
          maxRadiusKm: typeof cfg.delivery?.max_radius_km === 'number' && cfg.delivery.max_radius_km > 0 ? cfg.delivery.max_radius_km : 15,
          pointValueUzs: typeof cfg.loyalty?.point_value_uzs === 'number' && cfg.loyalty.point_value_uzs > 0 ? cfg.loyalty.point_value_uzs : 10,
          maxDiscountPercent: typeof cfg.loyalty?.max_discount_percent === 'number' && cfg.loyalty.max_discount_percent > 0 ? cfg.loyalty.max_discount_percent : 30,
        });
        if (Array.isArray(cfg.branches)) {
          setBranches(cfg.branches);
        }
      })
      .catch(() => {});
    void fetch(`${API_BASE}/api/payments/methods`)
      .then(async res => (res.ok ? res.json() : null))
      .then((methods: { cash?: boolean; click?: boolean; payme?: boolean } | null) => {
        if (!methods) return;
        const next = {
          cash: methods.cash !== false,
          click: Boolean(methods.click),
          payme: Boolean(methods.payme),
        };
        setAvailablePaymentMethods(next);
        setPaymentMethod(curr => {
          if (curr === 'click' && !next.click) return next.payme ? 'payme' : 'cash';
          if (curr === 'payme' && !next.payme) return next.click ? 'click' : 'cash';
          if (next.click && curr === 'cash') return 'click';
          return curr;
        });
      })
      .catch(() => {});
    void fetch(`${API_BASE}/api/promotions`)
      .then(async response => {
        if (!response.ok) throw new Error(`Promolar serverida xatolik (${response.status})`);
        const payload: unknown = await response.json();
        if (!Array.isArray(payload)) throw new Error("Promo ma'lumotlari noto'g'ri formatda");
        setPromotions(payload as Promotion[]);
      })
      .catch(error => console.warn('Promotions load failed:', error));
    const fullscreen = tg.requestFullscreen;
    if (fullscreen && tg.isVersionAtLeast('8.0')) {
      try {
        fullscreen.call(tg);
      } catch (error) {
        console.warn('Telegram fullscreen request was not accepted:', error);
      }
    }
    const deepOrderId = extractDeepOrderId();
    if (deepOrderId) {
      showOrderTracking(deepOrderId);
      setSplashFading(true);
      setTimeout(() => setSplashVisible(false), 300);
    } else {
      setTimeout(() => {
        setSplashFading(true);
        setTimeout(() => setSplashVisible(false), 500);
      }, 1200);
    }
    loadProfile(); // lojallik ballari savatda ko'rinishi uchun boshidayoq yuklanadi
    // Forced Splash Dismissal (Safety Net)
    const safety = setTimeout(() => {
      setSplashFading(true);
      setTimeout(() => setSplashVisible(false), 500);
    }, 5000);
    return () => {
      menuLoadController.current?.abort();
      clearTimeout(safety);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadMenu]);

  useEffect(() => {
    const refreshProfileOnReturn = () => {
      if (document.visibilityState === 'visible') {
        loadProfile();
        if (pageRef.current === 'tracking' && trackingIdRef.current) {
          void updateTracking(trackingIdRef.current);
        }
      }
    };
    document.addEventListener('visibilitychange', refreshProfileOnReturn);
    return () => document.removeEventListener('visibilitychange', refreshProfileOnReturn);
    // loadProfile uses stable module-level Telegram/auth data and React state setters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // SUPABASE REALTIME
  useEffect(() => {
    if (!supabaseClient) return;
    const client = supabaseClient;
    const channel = client
      .channel('menu_changes')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'menu_items' }, (payload) => {
        setMenuItems(prev => {
          if (payload.eventType === 'INSERT') {
            const inserted = payload.new as MenuItem & { is_deleted?: boolean };
            if (inserted.is_deleted) return prev;
            const matchedCat = categoriesRef.current.find(c => c.id === inserted.category_id) || inserted.categories || null;
            const enriched = { ...inserted, categories: matchedCat, image_url: menuItemImageUrl(inserted) };
            return prev.some(i => i.id === enriched.id) ? prev : [...prev, enriched];
          }
          if (payload.eventType === 'UPDATE') {
            const updated = payload.new as MenuItem & { is_deleted?: boolean };
            if (updated.is_deleted) {
              return prev.filter(i => i.id !== updated.id);
            }
            return prev.map(i => i.id === updated.id
              ? {
                  ...i,
                  ...updated,
                  categories: i.categories || categoriesRef.current.find(c => c.id === updated.category_id) || null,
                  image_url: menuItemImageUrl({ ...i, ...updated }),
                }
              : i);
          }
          if (payload.eventType === 'DELETE') {
            const removed = payload.old as { id: string };
            return prev.filter(i => i.id !== removed.id);
          }
          return prev;
        });
        showToast(t('menuUpdated', lang));
      })
      .subscribe();
    return () => { client.removeChannel(channel); };
  }, [showToast]);

  useEffect(() => {
    if (menuItems.length > 0) {
      reconcileCartWithMenu(menuItems);
    }
  }, [menuItems, reconcileCartWithMenu]);

  // Derived cart values
  const cartValues = Object.values(cart);
  const cartCount = cartValues.reduce((s, c) => s + c.qty, 0);
  const cartTotal = cartValues.reduce((s, c) => s + c.qty * c.item.price, 0);
  const subtotal = cartTotal;

  // Chegirma joriy savat summasidan hisoblanadi (savat o'zgarsa ham to'g'ri qoladi)
  let discount = 0;
  if (appliedCoupon) {
    if (appliedCoupon.discount_type === 'percent') {
      const pct = Math.min(100, Math.max(0, Number(appliedCoupon.discount_value) || 0));
      discount = Math.floor(subtotal * (pct / 100));
    } else if (appliedCoupon.discount_value) {
      discount = Number(appliedCoupon.discount_value) || 0;
    } else {
      discount = Number(appliedCoupon.discount) || 0;
    }
    discount = Math.min(Math.max(0, discount), subtotal);
  }

  const pointValue = pricingConfig.pointValueUzs > 0 ? pricingConfig.pointValueUzs : 10;
  const maxPointsCap = Math.floor(subtotal * (pricingConfig.maxDiscountPercent / 100));
  const payableAfterCoupon = Math.max(0, subtotal - discount);
  let pointsUsed = 0;
  if (usePoints) {
    const rawCap = Math.min(maxPointsCap, payableAfterCoupon, userPoints * pointValue);
    pointsUsed = Math.max(0, Math.floor(rawCap / pointValue) * pointValue);
  }

  const canUseCash = availablePaymentMethods.cash && !cashRestricted;
  const paymentMethodValid =
    paymentMethod === 'cash'
      ? canUseCash
      : paymentMethod === 'click'
        ? availablePaymentMethods.click
        : availablePaymentMethods.payme;

  useEffect(() => {
    if (paymentMethod === 'cash' && !canUseCash) {
      if (availablePaymentMethods.click) setPaymentMethod('click');
      else if (availablePaymentMethods.payme) setPaymentMethod('payme');
    }
  }, [paymentMethod, canUseCash, availablePaymentMethods.click, availablePaymentMethods.payme]);

  const deliveryFee = fulfillmentMode === 'delivery' ? pricingConfig.deliveryFee : 0;
  const total = Math.max(0, subtotal + deliveryFee - discount - pointsUsed);

  let deliveryZoneError: string | null = null;
  if (fulfillmentMode === 'delivery') {
    const activeBranches = branches.filter(
      b => b.is_active !== false && b.delivery_available !== false && b.delivery_enabled !== false
    );
    const geoBranches = activeBranches.filter(b => {
      const lat = b.latitude ?? b.lat;
      const lon = b.longitude ?? b.lon ?? b.lng;
      return typeof lat === 'number' && Number.isFinite(lat) && typeof lon === 'number' && Number.isFinite(lon);
    });
    let matchedBranch: PublicBranch | null = null;
    if (geoCoords && geoBranches.length > 0) {
      let bestDist = Number.POSITIVE_INFINITY;
      for (const b of geoBranches) {
        const lat = Number(b.latitude ?? b.lat);
        const lon = Number(b.longitude ?? b.lon ?? b.lng);
        const dist = haversineKm(geoCoords.lat, geoCoords.lon, lat, lon);
        if (dist < bestDist) {
          bestDist = dist;
          matchedBranch = b;
        }
      }
      const allowedRadius = Number(matchedBranch?.radius_km || pricingConfig.maxRadiusKm || 15);
      if (bestDist > allowedRadius) {
        deliveryZoneError = t('outOfZoneError', lang);
      }
    }
    const minOrderValues = matchedBranch?.min_order_amount
      ? [Number(matchedBranch.min_order_amount)]
      : activeBranches.map(b => Number(b.min_order_amount || 0)).filter(v => v > 0);
    const minRequired = minOrderValues.length > 0 ? Math.min(...minOrderValues) : 0;
    if (!deliveryZoneError && minRequired > 0 && subtotal > 0 && subtotal < minRequired) {
      deliveryZoneError = `${t('minOrderErrorPrefix', lang)}: ${minRequired.toLocaleString()} so'm`;
    }
  }

  const orderDisabled = !(
    (fulfillmentMode === 'pickup' || address.trim().length > 5)
    && Object.keys(cart).length > 0
    && paymentMethodValid
    && !deliveryZoneError
  ) || ordering;

  // Savat bo'shaganda eski kupon va ball tanlovi tozalanadi; savat o'zgarganda localStorage va idempotency key yangilanadi
  const cartEmpty = cartValues.length === 0;
  useEffect(() => {
    try {
      localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(cart));
    } catch {
      // ignore storage quota errors
    }
  }, [cart]);
  useEffect(() => {
    checkoutIdemKeyRef.current = null;
  }, [cart]);
  useEffect(() => {
    if (cartEmpty) {
      setAppliedCoupon(null);
      setCouponMsg({ text: '', color: '' });
      setCouponCode('');
      setUsePoints(false);
    }
  }, [cartEmpty]);

  // CART ACTIONS
  function addCart(id: string): void {
    const item = menuItems.find(x => x.id === id);
    if (!item || item.is_available === false) return;
    setCart(prev => ({
      ...prev,
      [id]: { item, qty: (prev[id]?.qty || 0) + 1 }
    }));
    tg.HapticFeedback.impactOccurred('medium');
    setCartBump(true);
    setTimeout(() => setCartBump(false), 300);
  }

  function updateQty(id: string, delta: number): void {
    setCart(prev => {
      if (!prev[id]) return prev;
      const qty = prev[id].qty + delta;
      const next = { ...prev };
      if (qty <= 0) delete next[id];
      else next[id] = { ...next[id], qty };
      return next;
    });
    tg.HapticFeedback.selectionChanged();
  }

  function toggleFav(id: string): void {
    tg.HapticFeedback.selectionChanged();
    setWishlist(prev => {
      let next: string[];
      if (prev.includes(id)) {
        next = prev.filter(x => x !== id);
      } else {
        next = [...prev, id];
        showToast(t('savedWishlist', lang));
      }
      localStorage.setItem('wishlist', JSON.stringify(next));
      return next;
    });
  }

  // NAVIGATION
  const nav = useCallback((p: Page) => {
    if (trackingInterval.current && p !== 'tracking') {
      clearInterval(trackingInterval.current);
      trackingInterval.current = null;
    }
    setPage(p);
    window.scrollTo(0, 0);
    if (p === 'cart') void loadMenu();
    if (p === 'orders') fetchOrders();
    if (p === 'profile') loadProfile();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadMenu]);

  useEffect(() => {
    const hasOverlay = Boolean(
      selectedProduct ||
      selectedStoryIndex !== null ||
      showMenuDrawer ||
      avatarModalOpen ||
      cancelOrderId !== null
    );
    const shouldShowBack = hasOverlay || page !== 'menu';
    const backBtn = tg.BackButton;
    const handleBack = () => {
      if (cancelOrderId !== null) {
        setCancelOrderId(null);
      } else if (avatarModalOpen) {
        setAvatarModalOpen(false);
      } else if (selectedStoryIndex !== null) {
        setSelectedStoryIndex(null);
      } else if (selectedProduct) {
        setSelectedProduct(null);
      } else if (showMenuDrawer) {
        setShowMenuDrawer(false);
      } else if (page === 'tracking') {
        nav('orders');
      } else if (page !== 'menu') {
        nav('menu');
      }
    };
    if (backBtn) {
      if (shouldShowBack) {
        backBtn.show();
        backBtn.onClick(handleBack);
      } else {
        backBtn.hide();
      }
    }
    if ((page === 'cart' && cartCount > 0) || Boolean(selectedProduct) || cancelOrderId !== null) {
      tg.enableClosingConfirmation?.();
    } else {
      tg.disableClosingConfirmation?.();
    }
    return () => {
      if (backBtn && shouldShowBack) {
        backBtn.offClick(handleBack);
      }
    };
  }, [page, selectedProduct, selectedStoryIndex, showMenuDrawer, avatarModalOpen, cancelOrderId, cartCount, nav]);

  function setCat(id: string): void {
    setCurrentCat(id);
    tg.HapticFeedback.impactOccurred('light');
  }

  // COUPON
  async function applyCoupon(): Promise<void> {
    const code = couponCode.trim().toUpperCase();
    if (!code) return;
    const sub = Object.values(cart).reduce((s, c) => s + c.qty * c.item.price, 0);
    try {
      const res = await fetch(`${API_BASE}/api/coupon/validate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({ code, subtotal: sub })
      });
      const data: {
        valid: boolean;
        discount?: number;
        error?: string;
        coupon?: { discount_type?: 'percent' | 'fixed'; discount_value?: number };
      } = await res.json();
      if (data.valid) {
        setAppliedCoupon({
          code,
          discount_type: data.coupon?.discount_type || 'fixed',
          discount_value: data.coupon?.discount_value || 0,
          discount: data.discount
        });
        setCouponMsg({ text: `Kupon qabul qilindi! (-${data.discount?.toLocaleString()} so'm)`, color: '#16794B' });
        tg.HapticFeedback.notificationOccurred('success');
      } else {
        setAppliedCoupon(null);
        setCouponMsg({ text: data.error || 'Kupon yaroqsiz', color: '#D9262C' });
        tg.HapticFeedback.notificationOccurred('error');
      }
    } catch (e) {
      console.error('Coupon error:', e);
      setCouponMsg({ text: 'Xatolik yuz berdi', color: '' });
    }
  }

  // LOCATION
  async function onLocationSuccess(latitude: number, longitude: number): Promise<void> {
    geo.current = { lat: latitude, lon: longitude };
    setGeoCoords({ lat: latitude, lon: longitude });
    setAddress("Manzil aniqlanmoqda...");
    setAddressDisabled(true);
    const addr = await reverseGeocode(latitude, longitude);
    setAddressDisabled(false);
    if (addr) {
      setAddress(addr);
      showToast("Manzil aniqlandi");
    } else {
      setAddress(`${latitude.toFixed(5)}, ${longitude.toFixed(5)}`);
      showToast("Joylashuv olindi");
    }
  }

  function showLocationFallback(): void {
    if (navigator.geolocation) {
      showToast("Joylashuv aniqlanmoqda...");
      navigator.geolocation.getCurrentPosition(
        async (pos) => { await onLocationSuccess(pos.coords.latitude, pos.coords.longitude); },
        () => {
          tg.showPopup({
            title: "Manzil kiriting",
            message: "Joylashuvni avtomatik ololmadik. Qo'lda kiriting.",
            buttons: [{ type: 'ok', text: 'Tushunarli' }]
          });
          document.getElementById('address-input')?.focus();
        },
        { timeout: 10000, enableHighAccuracy: true }
      );
    } else {
      document.getElementById('address-input')?.focus();
      showToast("Manzilni qo'lda kiriting");
    }
  }

  function requestLocation(): void {
    if (tg.isVersionAtLeast('6.9')) {
      tg.LocationManager.init(() => {
        if (tg.LocationManager.isLocationAvailable) {
          tg.LocationManager.getLocation(async (locationData) => {
            if (locationData) {
              await onLocationSuccess(locationData.latitude, locationData.longitude);
            } else {
              showLocationFallback();
            }
          });
        } else {
          showLocationFallback();
        }
      });
    } else {
      showLocationFallback();
    }
  }

  function openPaymentUrl(url?: string | null): void {
    const safeUrl = sanitizeHttpUrl(url);
    if (!safeUrl) return;
    try {
      if (tg?.openLink) {
        tg.openLink(safeUrl);
      } else {
        window.open(safeUrl, '_blank', 'noopener,noreferrer');
      }
    } catch {
      window.open(safeUrl, '_blank', 'noopener,noreferrer');
    }
  }

  async function fetchPaymentLink(orderId: string, provider: string, openNow = false): Promise<string | null> {
    if (openNow) setPayingNow(true);
    try {
      const res = await fetch(`${API_BASE}/api/order/${orderId}/payment-link?provider=${provider}`, {
        headers: authHeaders(),
      });
      if (res.ok) {
        const d = await res.json();
        if (d?.payment_url) {
          trackingPaymentUrlRef.current = d.payment_url;
          setTrackingPayment(prev => prev ? { ...prev, paymentUrl: d.payment_url } : null);
          if (openNow) {
            openPaymentUrl(d.payment_url);
          }
          return d.payment_url as string;
        }
      }
      if (openNow) {
        showToast(t('errorTitle', lang));
      }
    } catch (e) {
      console.error('fetchPaymentLink error:', e);
      if (openNow) {
        showToast(t('errorTitle', lang));
      }
    } finally {
      if (openNow) setPayingNow(false);
    }
    return null;
  }

  // ORDER
  async function placeOrder(): Promise<void> {
    if (ordering) return;
    const phoneDigits = customerPhone.replace(/\D/g, '');
    let cleanPhone = '';
    if (phoneDigits.startsWith('998') && phoneDigits.length === 12) {
      cleanPhone = '+' + phoneDigits;
    } else if (phoneDigits.length === 9) {
      cleanPhone = '+998' + phoneDigits;
    }

    if (!cleanPhone) {
      setPhoneError(t('phoneRequiredError', lang));
      showToast(t('phoneRequiredError', lang));
      const el = document.getElementById('phone-input');
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      el?.focus();
      return;
    }

    if (paymentMethod === 'cash' && !canUseCash) {
      showToast(t('cashRestrictedBanner', lang));
      if (availablePaymentMethods.click) setPaymentMethod('click');
      else if (availablePaymentMethods.payme) setPaymentMethod('payme');
      return;
    }

    if (deliveryZoneError) {
      showToast(deliveryZoneError);
      return;
    }

    tg.HapticFeedback.impactOccurred('heavy');
    setOrdering(true);

    const items = Object.values(cart).map(c => ({
      id: c.item.id,
      name: c.item.name_uz || c.item.name_ru || c.item.name_en || 'Taom',
      name_uz: c.item.name_uz || '',
      name_ru: c.item.name_ru || '',
      name_en: c.item.name_en || '',
      qty: Math.trunc(c.qty) || 1,
      price: Math.trunc(c.item.price) || 0,
      emoji: c.item.emoji || '',
      image_url: c.item.image_url || null,
      category_id: c.item.category_id || null
    }));

    const sub = items.reduce((s, i) => s + i.price * i.qty, 0);
    let disc = 0;
    if (appliedCoupon) {
      disc = appliedCoupon.discount_type === 'percent'
        ? Math.floor(sub * (appliedCoupon.discount_value / 100))
        : Math.trunc(appliedCoupon.discount_value);
    }
    disc = Math.trunc(disc) || 0;

    let ptsUsed = 0;
    if (usePoints) {
      const pv = pricingConfig.pointValueUzs > 0 ? pricingConfig.pointValueUzs : 10;
      const cap = Math.min(
        Math.floor(sub * (pricingConfig.maxDiscountPercent / 100)),
        Math.max(0, sub - disc),
        userPoints * pv,
      );
      ptsUsed = Math.max(0, Math.floor(cap / pv) * pv);
    }
    const delivery_fee = fulfillmentMode === 'delivery' ? pricingConfig.deliveryFee : 0;

    const locationPayload =
      geo.current.lat !== null && geo.current.lon !== null
        ? { lat: geo.current.lat, lon: geo.current.lon }
        : {};

    const payload = {
      items,
      subtotal: sub,
      delivery_fee,
      discount: disc,
      loyalty_points_used: ptsUsed,
      total: Math.max(0, Math.trunc(sub + delivery_fee - disc - ptsUsed)),
      coupon_code: appliedCoupon ? appliedCoupon.code : null,
      delivery_address: fulfillmentMode === 'pickup' ? t('pickupDetails', lang) : address,
      location: locationPayload,
      fulfillment_mode: fulfillmentMode,
      phone: cleanPhone,
      note,
      language: lang,
      payment_method: paymentMethod
    };

    if (!checkoutIdemKeyRef.current) {
      checkoutIdemKeyRef.current = typeof crypto !== 'undefined' && crypto.randomUUID
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    }

    try {
      const response = await fetch(`${API_BASE}/api/orders`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-TG-Init-Data': tg.initData,
          'Idempotency-Key': checkoutIdemKeyRef.current,
        },
        body: JSON.stringify(payload)
      });

      // Kill-Switch / cash or verification gate
      if (response.status === 403) {
        const result: { error?: string; code?: string } = await response.json();
        if (result.code === 'CASH_PAYMENT_RESTRICTED') {
          setCashRestricted(true);
          if (availablePaymentMethods.click) setPaymentMethod('click');
          else if (availablePaymentMethods.payme) setPaymentMethod('payme');
          tg.showPopup({
            title: t('cashRestrictedTitle', lang),
            message: result.error || t('cashRestrictedBanner', lang),
            buttons: [{ type: 'ok', text: t('understoodBtn', lang) }]
          });
        } else {
          tg.showPopup({
            title: t('errorTitle', lang),
            message: result.error || t('loadFailed', lang),
            buttons: [{ type: 'ok', text: t('understoodBtn', lang) }]
          });
        }
        setOrdering(false);
        return;
      }

      const result: { success?: boolean; error?: string; order?: { id: string; points_earned?: number }; payment_url?: string } = await response.json();
      if (response.ok && result.success && result.order) {
        checkoutIdemKeyRef.current = null;
        createConfetti();
        setCart({});
        setOrdering(false);
        const pUrl = result.payment_url || null;
        showSuccessPage(result.order.id, result.order.points_earned || 0, pUrl);
        showToast(t('orderAcceptedToast', lang));
        if (pUrl && (paymentMethod === 'click' || paymentMethod === 'payme')) {
          setTimeout(() => openPaymentUrl(pUrl), 500);
        }
      } else {
        if (response.status >= 400 && response.status < 500) {
          checkoutIdemKeyRef.current = null;
        }
        throw new Error(result.error || "Buyurtma rad etildi");
      }
    } catch (e) {
      console.error("Order error:", e);
      tg.showPopup({
        title: t('errorTitle', lang),
        message: (e instanceof Error && e.message) || t('loadFailed', lang),
        buttons: [{ type: 'ok', text: t('understoodBtn', lang) }]
      });
      setOrdering(false);
    }
  }

  function showSuccessPage(orderNum: string, pointsEarned = 0, initialPaymentUrl: string | null = null): void {
    setSuccessOrderNum('#' + orderNum);
    setSuccessPoints(pointsEarned > 0 ? t('pointsPendingSummary', lang).replace('{pts}', String(pointsEarned)) : null);
    setPage('success');
    window.scrollTo(0, 0);
    setTimeout(() => {
      if (pageRef.current === 'success') showOrderTracking('#' + orderNum, initialPaymentUrl);
    }, 2800);
  }

  // TRACKING
  async function updateTracking(orderId: string, preservedPaymentUrl?: string | null): Promise<void> {
    const cleanId = orderId.toString().replace('#', '');
    try {
      const res = await fetch(`${API_BASE}/api/order/${cleanId}/status`, { headers: authHeaders() });
      if (!res.ok) return;
      const data: {
        status?: OrderStatus; error?: string;
        fulfillment_mode?: FulfillmentMode;
        rating?: number | null;
        payment_method?: 'cash' | 'click' | 'payme'; payment_status?: 'pending' | 'paid' | 'rejected' | 'cancelled';
        payment_receipt_url?: string | null; total?: number;
      } = await res.json();
      if (!data || data.error || !data.status) return;
      if (trackingIdRef.current && trackingIdRef.current !== cleanId) return;
      setTrackingStatus(data.status);
      if (data.fulfillment_mode === 'pickup' || data.fulfillment_mode === 'delivery') {
        setTrackingFulfillmentMode(data.fulfillment_mode);
      }
      const pMethod = (data.payment_method as 'cash' | 'click' | 'payme') || 'cash';
      const pStatus = data.payment_status || 'pending';

      setTrackingPayment(prev => {
        const pUrl = preservedPaymentUrl || trackingPaymentUrlRef.current || prev?.paymentUrl || null;
        if (pUrl) trackingPaymentUrlRef.current = pUrl;
        return {
          method: pMethod,
          status: pStatus,
          receiptUrl: data.payment_receipt_url || null,
          total: data.total ?? prev?.total ?? 0,
          paymentUrl: pUrl,
        };
      });

      // Agar Click yoki Payme bo'lsa va paymentUrl hali olinmagan bo'lsa, faqat 1 marta olamiz
      if ((pMethod === 'click' || pMethod === 'payme') && pStatus === 'pending' && !preservedPaymentUrl && !trackingPaymentUrlRef.current) {
        void fetchPaymentLink(cleanId, pMethod);
      }

      if (data.status === 'delivered') {
        if (trackingInterval.current) {
          clearInterval(trackingInterval.current);
          trackingInterval.current = null;
        }
        setShowRating(data.rating === null || data.rating === undefined);
      }
      if (data.status === 'cancelled') {
        if (trackingInterval.current) {
          clearInterval(trackingInterval.current);
          trackingInterval.current = null;
        }
      }
    } catch (e) {
      console.error('Tracking error:', e);
    }
  }

  function showOrderTracking(orderId: string, initialPaymentUrl: string | null = null): void {
    const cleanId = orderId.toString().replace('#', '');
    trackingPaymentUrlRef.current = initialPaymentUrl;
    trackingIdRef.current = cleanId;
    setTrackingId(cleanId);
    setTrackingStatus(null);
    setTrackingFulfillmentMode('delivery');
    setTrackingPayment(initialPaymentUrl ? {
      method: (paymentMethod as 'cash' | 'click' | 'payme') || 'cash',
      status: 'pending',
      receiptUrl: null,
      total: 0,
      paymentUrl: initialPaymentUrl,
    } : null);
    setShowRating(false);
    setPage('tracking');
    window.scrollTo(0, 0);
    if (trackingInterval.current) clearInterval(trackingInterval.current);
    updateTracking(cleanId, initialPaymentUrl);
    // Click va Payme uchun real-time 4 soniyalik polling (faqat sahifa ko'rinib turganda)
    trackingInterval.current = setInterval(() => {
      if (document.visibilityState === 'visible') {
        void updateTracking(cleanId);
      }
    }, 4000);
  }

  useEffect(() => () => { if (trackingInterval.current) clearInterval(trackingInterval.current); }, []);

  async function rateOrder(rating: number): Promise<void> {
    try {
      const res = await fetch(`${API_BASE}/api/order/${trackingId}/rate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({ rating })
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      showToast(t('rateThanks', lang));
      setShowRating(false);
    } catch (e) {
      console.error('Rate error:', e);
      showToast(t('rateError', lang));
    }
  }

  // ORDERS
  async function fetchOrders(): Promise<void> {
    setOrders(null);
    const userId = tg.initDataUnsafe?.user?.id || user?.id;
    if (!userId || userId === 111111) {
      setOrders('no-auth');
      return;
    }
    try {
      const res = await fetch(`${API_BASE}/api/user/orders`, { headers: authHeaders() });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: UserOrder[] = await res.json();
      setOrders(Array.isArray(data) ? data : []);
    } catch (e) {
      console.error('Orders error:', e);
      setOrders('error');
    }
  }

  async function confirmOrderCancellation(): Promise<void> {
    if (!cancelOrderId || cancellingOrderId) return;
    const orderId = cancelOrderId.replace(/^#/, '');
    setCancellingOrderId(orderId);
    try {
      const response = await fetch(`${API_BASE}/api/user/orders/${encodeURIComponent(orderId)}/cancel`, {
        method: 'POST',
        headers: authHeaders(),
      });
      const result: { error?: string; success?: boolean; cash_restricted?: boolean } = await response.json();
      if (response.status === 409) throw new Error(result.error || t('cancelNotAllowed', lang));
      if (!response.ok || !result.success) throw new Error(result.error || t('loadFailed', lang));
      if (result.cash_restricted) {
        setCashRestricted(true);
      }
      setCancelOrderId(null);
      showToast(result.cash_restricted ? t('cashRestrictedTitle', lang) : t('cancelSuccess', lang));
      await fetchOrders();
      loadProfile();
    } catch (error) {
      console.error('Order cancellation failed:', error);
      showToast(error instanceof Error ? error.message : t('loadFailed', lang));
    } finally {
      setCancellingOrderId(null);
    }
  }

  // PROFILE
  async function loadProfile(): Promise<void> {
    const telegramUser = tg.initDataUnsafe?.user;
    const userId = telegramUser?.id || user?.id;
    if (userId && userId !== 111111) {
      try {
        const response = await fetch(`${API_BASE}/api/user/profile`, { headers: authHeaders() });
        if (!response.ok) throw new Error(`Profil API xatosi (${response.status})`);
        const data: {
          loyalty_points?: number;
          total_orders?: number;
          total_spent?: number;
          phone_verified?: boolean;
          phone_number?: string | null;
          cash_restricted?: boolean;
          cash_restricted_reason?: string | null;
        } = await response.json();
        setProfile({
          points: data.loyalty_points || 0,
          orders: data.total_orders || 0,
          spent: data.total_spent || 0
        });
        setUserPoints(data.loyalty_points || 0);
        setPhoneVerified(data.phone_verified === true);
        setPhoneNumber(data.phone_verified ? data.phone_number || null : null);
        setCashRestricted(Boolean(data.cash_restricted));
        setCashRestrictedReason(data.cash_restricted_reason || null);
        if (data.phone_number) {
          const formatted = formatUzPhone(data.phone_number);
          setCustomerPhone(prev => prev || formatted);
          safeStorageSet('foodcity-customer-phone', formatted);
        }
      } catch (error) {
        console.error('Profile load failed:', error);
      }
    }
  }

  function handlePhoneChange(e: React.ChangeEvent<HTMLInputElement>): void {
    const formatted = formatUzPhone(e.target.value);
    setCustomerPhone(formatted);
    safeStorageSet('foodcity-customer-phone', formatted);
    if (phoneError) setPhoneError('');
  }

  function changeLang(e: React.ChangeEvent<HTMLSelectElement>): void {
    const selected = e.currentTarget.value;
    if (selected !== 'uz' && selected !== 'ru' && selected !== 'en') return;
    safeStorageSet('lang', selected);
    window.location.reload();
  }

  function selectAvatar(id: string): void {
    saveAvatar(id);
    safeStorageSet('foodcity-profile-photo', 'avatar');
    setUseTelegramPhoto(false);
    setAvatarId(id);
    tg.HapticFeedback.selectionChanged();
    setTimeout(() => setAvatarModalOpen(false), 500);
    showToast(t('avatarSaved', lang));
  }

  // FILTERED MENU
  const filteredMenu = useMemo(() => menuItems.filter(i => {
    if (currentCat !== 'all' && i.category_id !== currentCat) return false;
    const itemName = ((i[`name_${lang}`] as string | undefined) || i.name_uz || '').toLowerCase();
    if (search && !itemName.includes(search.toLowerCase())) return false;
    return true;
  }), [menuItems, currentCat, search]);

  const telegramUser = tg.initDataUnsafe?.user;
  const fullName = telegramUser
    ? ([telegramUser.first_name, telegramUser.last_name].filter(Boolean).join(' ') || telegramUser.username || 'Foydalanuvchi')
    : user.first_name;

  const trackingSteps: OrderStatus[] = ['new', 'confirmed', 'cooking', 'delivering', 'delivered'];
  const stepLabels: Record<string, { icon: React.ReactNode; label: string; time: string }> = {
    new: { icon: <Clock size={18} color="#fff" aria-hidden="true" />, label: t('stepNew', lang), time: '' },
    confirmed: { icon: <CheckCircle2 size={18} color="#fff" aria-hidden="true" />, label: t('stepConfirmed', lang), time: '' },
    cooking: { icon: <ChefHat size={18} color="#fff" aria-hidden="true" />, label: t('stepCooking', lang), time: '~25 daqiqa' },
    delivering: {
      icon: trackingFulfillmentMode === 'pickup' ? <Store size={18} color="#fff" aria-hidden="true" /> : <Bike size={18} color="#fff" aria-hidden="true" />,
      label: trackingFulfillmentMode === 'pickup' ? t('readyForPickup', lang) : t('stepDelivering', lang),
      time: trackingFulfillmentMode === 'pickup' ? '' : '~10-15 daqiqa',
    },
    delivered: { icon: <PackageCheck size={18} color="#fff" aria-hidden="true" />, label: t('stepDelivered', lang), time: '' }
  };
  const currentStepIdx = trackingStatus ? trackingSteps.indexOf(trackingStatus) : -1;
  const stories = promotions.filter(promotion => promotion.kind === 'story');
  const banners = promotions.filter(promotion => promotion.kind === 'banner');
  const visibleBanner = banners.length ? banners[activeBannerIndex % banners.length] : null;
  const changeBanner = (index: number, direction: 'next' | 'previous') => {
    setBannerDirection(direction);
    setActiveBannerIndex((index + banners.length) % banners.length);
  };
  const localizedPromotion = (promotion: Promotion, field: 'title' | 'subtitle'): string => {
    const value = promotion[`${field}_${lang}` as 'title_uz' | 'title_ru' | 'title_en' | 'subtitle_uz' | 'subtitle_ru' | 'subtitle_en'];
    return value || promotion[`${field}_uz` as 'title_uz' | 'title_ru' | 'title_en' | 'subtitle_uz' | 'subtitle_ru' | 'subtitle_en'] || '';
  };

  useEffect(() => {
    if (banners.length < 2) return;
    const timer = setInterval(() => {
      setBannerDirection('next');
      setActiveBannerIndex(index => (index + 1) % banners.length);
    }, 3000);
    return () => clearInterval(timer);
  }, [banners.length]);

  useEffect(() => {
    if (activeBannerIndex >= banners.length) setActiveBannerIndex(0);
  }, [activeBannerIndex, banners.length]);

  useEffect(() => {
    if (selectedStoryIndex === null) return;
    const timer = setTimeout(() => {
      setSelectedStoryIndex(index => {
        if (index === null || index + 1 >= stories.length) return null;
        return index + 1;
      });
    }, 5000);
    return () => clearTimeout(timer);
  }, [selectedStoryIndex, stories.length]);

  useEffect(() => {
    if (!selectedProduct && selectedStoryIndex === null && !showMenuDrawer) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setSelectedProduct(null);
        setSelectedStoryIndex(null);
        setShowMenuDrawer(false);
      }
    };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [selectedProduct, selectedStoryIndex, showMenuDrawer]);

  const orderStatusMap: Record<string, { label: string; color: string }> = {
    'new': { label: t('statusNew', lang), color: '#F4A900' },
    'confirmed': { label: t('statusConfirmed', lang), color: '#16794B' },
    'cooking': { label: t('statusCooking', lang), color: '#D94E1F' },
    'delivering': { label: t('statusDelivering', lang), color: '#2563EB' },
    'delivered': { label: t('statusDelivered', lang), color: '#16794B' },
    'cancelled': { label: t('statusCancelled', lang), color: '#D9262C' }
  };

  function renderCardAction(i: MenuItem) {
    const qty = cart[i.id]?.qty || 0;
    if (!i.is_available) {
      return <div style={{ color: 'var(--primary)', fontSize: 11, fontWeight: 900 }}>{t('unavailableShort', lang)}</div>;
    }
    if (qty === 0) {
      return <button className="btn-add" onClick={event => { event.stopPropagation(); addCart(i.id); }}>+</button>;
    }
    return (
      <div className="qty-controls" onClick={event => event.stopPropagation()}>
        <button className="qty-btn" onClick={() => updateQty(i.id, -1)}>-</button>
        <span className="qty-num">{qty}</span>
        <button className="qty-btn" onClick={() => updateQty(i.id, 1)}>+</button>
      </div>
    );
  }

  return (
    <>
      {splashVisible && (
        <div id="splash" style={{ opacity: splashFading ? 0 : 1 }}>
          <img
            src="/images/gusto-logo.webp"
            alt="GUSTO BY EGO — Street Food"
            style={{ width: 112, height: 112, borderRadius: 24, objectFit: 'contain', background: '#FFFFFF', padding: 6, marginBottom: 14, boxShadow: '0 10px 28px rgba(22,18,17,0.12)' }}
          />
          <div className="splash-logo">GUSTO</div>
          <div className="splash-tagline">BY EGO • STREET FOOD</div>
          <div className="loader"><div className="dot"></div><div className="dot"></div><div className="dot"></div></div>
        </div>
      )}

      <div className={`toast${toast.show ? ' show' : ''}`}>{toast.msg}</div>

      {showMenuDrawer && (
        <div className="app-drawer-backdrop" onClick={() => setShowMenuDrawer(false)}>
          <section className="app-drawer" role="dialog" aria-modal="true" aria-label="Ilova menyusi"
            onClick={event => event.stopPropagation()}>
            <header className="app-drawer-header">
              <h2>{t('drawerTitle', lang)}</h2>
              <button onClick={() => setShowMenuDrawer(false)} aria-label="Menyuni yopish"><X size={24} /></button>
            </header>
            <nav className="app-drawer-links">
              <button onClick={() => { nav('menu'); setShowMenuDrawer(false); }}><Home /><span>{t('home', lang)}</span></button>
              <button onClick={() => {
                setShowMenuDrawer(false);
                document.querySelector('.hero-banner')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
              }}><Tag /><span>{t('promotions', lang)}</span></button>
              <button onClick={() => { nav('orders'); setShowMenuDrawer(false); }}><Bell /><span>{t('myOrders', lang)}</span></button>
              <button onClick={() => { nav('cart'); setShowMenuDrawer(false); }}><Truck /><span>{t('deliveryCart', lang)}</span></button>
              <button onClick={() => { nav('contact'); setShowMenuDrawer(false); }}><Mail /><span>{t('contact', lang)}</span></button>
              <button onClick={() => { nav('profile'); setShowMenuDrawer(false); }}><Info /><span>{t('profileSettings', lang)}</span></button>
              <div className="drawer-setting-row">
                <Languages />
                <span>{t('language', lang)}</span>
                <select value={lang} onChange={changeLang} aria-label="Ilova tili">
                  <option value="uz">O‘zbekcha</option>
                  <option value="ru">Русский</option>
                  <option value="en">English</option>
                </select>
              </div>
              <div className="drawer-setting-row drawer-theme-row">
                {theme === 'dark' ? <Sun /> : <Moon />}
                <span>{t('appearance', lang)}</span>
                <button type="button" className="drawer-theme-toggle" onClick={() => setTheme(current => current === 'dark' ? 'light' : 'dark')}>
                  {t(theme === 'dark' ? 'lightMode' : 'darkMode', lang)}
                </button>
              </div>
              <div className="drawer-setting-row drawer-contact"><Headset /><a href="tel:+998946719009">+998 94 671-90-09</a></div>
            </nav>
          </section>
        </div>
      )}

      {/* MENU PAGE */}
      <div id="page-menu" className={`page menu-page${page === 'menu' ? ' active' : ''}`}>
        <div className="header">
          <div className="header-top">
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <button className="header-profile-btn" type="button" onClick={() => nav('profile')} aria-label="Profilni ochish">
                {telegramPhoto
                  ? <img src={telegramPhoto} alt="" referrerPolicy="no-referrer" />
                  : <span className="header-avatar-emoji" style={{ background: avatar.bg, width: '100%', height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', borderRadius: '50%' }}><AvatarGlyph icon={avatar.icon} size={18} /></span>}
              </button>
              <div className="brand" style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                <svg width="24" height="24" viewBox="0 0 32 32" fill="none" aria-hidden="true">
                  <rect width="32" height="32" rx="8" fill="#161211" />
                  <path d="M16.2 4.5C17.4 8.3 20.5 10.2 21.1 14C21.6 17.3 19.7 20.4 16.3 21.2C12.7 20.5 10.7 17.5 11.2 14C11.5 12.2 12.4 10.7 13.3 9.6C13.1 11.2 13.8 12.5 14.9 12.9C14.4 10.2 15 6.9 16.2 4.5Z" fill="#D9262C" />
                  <path d="M7.5 23.5H24.5C23.2 26.5 19.9 28.2 16 28.2C12.1 28.2 8.8 26.5 7.5 23.5Z" fill="#A60D12" />
                </svg>
                <span>GUSTO</span>
              </div>
            </div>
            <div className="header-actions">
              <button className={`cart-icon-btn${cartBump ? ' bump' : ''}`} type="button" onClick={() => nav('cart')} aria-label={`Savatchani ochish${cartCount > 0 ? `, ${cartCount} mahsulot` : ''}`}>
                <ShoppingCart aria-hidden="true" />
                {cartCount > 0 && (
                <span className="badge">{cartCount}</span>
              )}
              </button>
              <button className="menu-profile-btn" type="button" onClick={() => setShowMenuDrawer(true)} aria-label="Ilova menyusini ochish"><MenuIcon aria-hidden="true" /></button>
            </div>
          </div>
          <FulfillmentSelector mode={fulfillmentMode} onChange={setFulfillmentMode} />
        </div>

        {stories.length > 0 && (
          <section className="stories-section" aria-label="Stories">
            <div className="section-kicker">YANGILIKLAR</div>
            <div className="stories-row">
              {stories.map((story, index) => (
                <button className="story-item" key={story.id} onClick={() => setSelectedStoryIndex(index)}>
                  <span className="story-ring"><img src={story.image_url} alt="" loading="lazy" /></span>
                  <span>{localizedPromotion(story, 'title')}</span>
                </button>
              ))}
            </div>
          </section>
        )}

        {visibleBanner ? (
          <section className="hero-banner" aria-label="Aksiyalar">
            <button key={visibleBanner.id} className={`hero-banner-image slide-${bannerDirection}`}
              onTouchStart={event => { bannerTouchStart.current = event.changedTouches[0]?.clientX ?? null; }}
              onTouchEnd={event => {
                const startX = bannerTouchStart.current;
                bannerTouchStart.current = null;
                if (startX === null || banners.length < 2) return;
                const deltaX = event.changedTouches[0]?.clientX - startX;
                if (deltaX < -45) {
                  event.preventDefault();
                  changeBanner(activeBannerIndex + 1, 'next');
                } else if (deltaX > 45) {
                  event.preventDefault();
                  changeBanner(activeBannerIndex - 1, 'previous');
                }
              }}
              onClick={() => {
                const rawLink = (visibleBanner.link_url || '').trim();
                if (/^tg:\/\//i.test(rawLink)) {
                  if (tg?.openTelegramLink) tg.openTelegramLink(rawLink);
                  return;
                }
                const safeLink = sanitizeHttpUrl(rawLink, true);
                if (!safeLink) return;
                if (/^https:\/\/t\.me\//i.test(safeLink) && tg?.openTelegramLink) {
                  tg.openTelegramLink(safeLink);
                } else {
                  window.open(safeLink, '_blank', 'noopener,noreferrer');
                }
              }} style={{ backgroundImage: safeCssUrl(visibleBanner.image_url) }}
              aria-label={localizedPromotion(visibleBanner, 'title')}>
              {(localizedPromotion(visibleBanner, 'title') || localizedPromotion(visibleBanner, 'subtitle')) && (
                <span className="banner-caption">
                  <strong>{localizedPromotion(visibleBanner, 'title')}</strong>
                  <small>{localizedPromotion(visibleBanner, 'subtitle')}</small>
                </span>
              )}
            </button>
            {banners.length > 1 && (
              <div className="banner-dots" aria-label="Banner tanlash">
                {banners.map((banner, index) => (
                  <button key={banner.id} className={index === activeBannerIndex % banners.length ? 'active' : ''}
                    onClick={() => changeBanner(index, index > activeBannerIndex ? 'next' : 'previous')}
                    aria-label={`${index + 1}-banner`} aria-current={index === activeBannerIndex % banners.length ? 'true' : undefined} />
                ))}
              </div>
            )}
          </section>
        ) : null}

        <div className="search-container" style={stories.length > 0 && !visibleBanner ? { marginTop: 8 } : undefined}>
          <span className="search-icon" aria-hidden="true"><Search size={17} /></span>
          <input type="text" className="search-bar" placeholder={strings[lang].search}
            value={search} onChange={e => setSearch(e.target.value)} />
        </div>

        <div className="tabs">
          <div className={`tab${currentCat === 'all' ? ' active' : ''}`} onClick={() => setCat('all')}>{t('allCategories', lang)}</div>
          {categories.map(c => (
            <div key={c.id} className={`tab${currentCat === c.id ? ' active' : ''}`} onClick={() => setCat(c.id)}>
              {(c[`name_${lang}`] as string | undefined) || c.name_uz}
            </div>
          ))}
        </div>

        <section className="menu-results">
          <h2>{currentCat === 'all' ? t('menuTitle', lang) : (categories.find(category => category.id === currentCat)?.[`name_${lang}` as 'name_uz' | 'name_ru' | 'name_en'] || categories.find(category => category.id === currentCat)?.name_uz)}</h2>
          {menuError ? (
            <div className="menu-load-state error-state" role="alert">
              <strong>{t('menuUnavailable', lang)}</strong>
              <span>{menuError}</span>
              <button onClick={() => void loadMenu()}>{t('retry', lang)}</button>
            </div>
          ) : menuLoading ? (
            <div className="menu-load-state">{t('menuLoading', lang)}</div>
          ) : filteredMenu.length === 0 ? (
            <div className="menu-load-state">{t('emptyCategory', lang)}</div>
          ) : null}
          <div className="menu-grid" style={{ paddingBottom: cartCount > 0 ? 150 : 90 }}>
          {!menuError && !menuLoading && filteredMenu.map(i => (
            <div className="card" key={i.id} onClick={() => setSelectedProduct(i)}>
              <button className="card-media" onClick={() => setSelectedProduct(i)} aria-label={`${nameFor(i)} tafsilotlarini ochish`}>
                <div className="card-top">
                  {i.image_url
                    ? <img src={i.image_url} className="card-img" alt="" loading="lazy" />
                    : <div className="card-placeholder" style={{ background: gradFor(i) }}><UtensilsCrossed size={34} color="#fff" aria-hidden="true" /></div>}
                  {i.badge && <div className="card-badge">{i.badge.replace(/\p{Extended_Pictographic}/gu, '').trim() || i.badge}</div>}
                </div>
              </button>
              <button className="card-fav" aria-label={wishlist.includes(i.id) ? 'Saqlanganlardan olib tashlash' : 'Saqlanganlarga qo‘shish'}
                onClick={event => { event.stopPropagation(); toggleFav(i.id); }}>
                <Heart
                  size={17}
                  strokeWidth={2.2}
                  fill={wishlist.includes(i.id) ? 'var(--primary)' : 'none'}
                  color={wishlist.includes(i.id) ? 'var(--primary)' : '#FFFFFF'}
                  aria-hidden="true"
                />
              </button>
              <div className="card-body">
                <button className="card-info" onClick={() => setSelectedProduct(i)} aria-label={`${nameFor(i)} tafsilotlarini ochish`}>
                  <div className="card-title">{nameFor(i)}</div>
                  <div className="card-desc">{(i[`description_${lang}`] as string | undefined) || ''}</div>
                </button>
                <div className="card-footer">
                  <div className="card-price">{i.price.toLocaleString()} so'm</div>
                  {renderCardAction(i)}
                </div>
              </div>
            </div>
          ))}
          </div>
        </section>
      </div>

      {/* CART PAGE */}
      <div id="page-cart" className={`page${page === 'cart' ? ' active' : ''}`} style={{ paddingBottom: 160 }}>
        <div className="header" style={{ marginBottom: 20, paddingBottom: 20 }}>
          <div className="header-top">
            <div className="brand" onClick={() => nav('menu')} style={{ cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 10 }}>
              <ArrowLeft size={20} aria-hidden="true" />
              <ShoppingBag size={20} aria-hidden="true" />
              <span>{t('cartTitle', lang)}</span>
            </div>
          </div>
        </div>

        <FulfillmentSelector mode={fulfillmentMode} onChange={setFulfillmentMode} variant="cart" />
        <div className="cart-list">
          {cartValues.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '72px 20px', color: 'var(--text2)', fontWeight: 700, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
              <ShoppingBag size={40} strokeWidth={1.6} aria-hidden="true" />
              <span>{t('emptyCart', lang)}</span>
            </div>
          ) : cartValues.map(c => (
            <div className="cart-item" key={c.item.id}>
              {c.item.image_url
                ? <img src={c.item.image_url} className="cart-item-img" alt="" />
                : <div className="cart-item-placeholder" style={{ background: gradFor(c.item) }}><UtensilsCrossed size={24} color="#fff" aria-hidden="true" /></div>}
              <div className="cart-item-info">
                <div className="cart-item-title">{nameFor(c.item)}</div>
                <div className="cart-item-price">{c.item.price.toLocaleString()} so'm</div>
              </div>
              <div className="qty-controls">
                <button className="qty-btn" onClick={() => updateQty(c.item.id, -1)}>-</button>
                <span className="qty-num">{c.qty}</span>
                <button className="qty-btn" onClick={() => updateQty(c.item.id, 1)}>+</button>
              </div>
            </div>
          ))}
        </div>

        {cartValues.length > 0 && (
          <div id="cart-summary">
            <div className="cart-divider"></div>

            <div className="promo-row">
              <input type="text" className="promo-input" placeholder={t('promoCode', lang)}
                value={couponCode} onChange={e => setCouponCode(e.target.value)} />
              <button className="promo-btn" onClick={applyCoupon}>{t('apply', lang)}</button>
            </div>
            <p style={{ fontSize: 12, marginTop: -15, marginBottom: 15, color: couponMsg.color || undefined }}>{couponMsg.text}</p>

            {userPoints > 0 && (
              <div style={{ background: 'rgba(244,169,0,0.12)', border: '1px solid rgba(244,169,0,0.28)', padding: 12, borderRadius: 16, marginBottom: 20 }}>
                <p style={{ fontSize: 14, marginBottom: 8, display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 700 }}>
                  <Coins size={16} color="var(--accent-text)" aria-hidden="true" />
                  <span>{t('balance', lang)}: {userPoints} {t('pointsLabel', lang)}</span>
                </p>
                <label style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 14, fontWeight: 700 }}>
                  <input type="checkbox" checked={usePoints} onChange={e => setUsePoints(e.target.checked)} /> {t('redeemPoints', lang)}
                </label>
              </div>
            )}

            <div className="phone-section">
              <div className="address-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <Phone size={14} aria-hidden="true" />
                <span>{t('contactPhone', lang)} *</span>
              </div>
              <div className="phone-input-wrapper">
                <span className="phone-flag-prefix" style={{ fontSize: 12, fontWeight: 900, letterSpacing: '0.04em', color: 'var(--text2)' }}>UZ</span>
                <input
                  id="phone-input"
                  type="tel"
                  inputMode="numeric"
                  className={`promo-input phone-input${phoneError ? ' error' : ''}`}
                  placeholder="+998 (90) 123-45-67"
                  value={customerPhone}
                  onChange={handlePhoneChange}
                  maxLength={19}
                />
              </div>
              {phoneError ? (
                <p className="phone-error-msg">{phoneError}</p>
              ) : (
                <p className="phone-help-msg">{t('phoneHelp', lang)}</p>
              )}
            </div>

            {fulfillmentMode === 'delivery' ? (
              <div className="address-section">
                <div className="address-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <MapPin size={14} aria-hidden="true" />
                  <span>{t('deliveryAddress', lang)} *</span>
                </div>
                <button className="btn-location" onClick={requestLocation} style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 8 }}>
                  <MapPin size={16} aria-hidden="true" />
                  <span>{t('shareLocation', lang)}</span>
                </button>
                <input type="text" id="address-input" className="promo-input" placeholder={t('addressPlaceholder', lang)}
                  value={address} disabled={addressDisabled} onChange={e => setAddress(e.target.value)} />
              </div>
            ) : (
              <div className="pickup-confirmation"><Store aria-hidden="true" /><span>{t('pickupDetails', lang)}</span></div>
            )}

            <div className="payment-section">
              <div className="address-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <CreditCard size={14} aria-hidden="true" />
                <span>{t('paymentMethod', lang)}</span>
              </div>
              <div className="payment-options">
                {availablePaymentMethods.click && (
                  <button type="button"
                    className={`payment-option click-opt${paymentMethod === 'click' ? ' active' : ''}`}
                    onClick={() => setPaymentMethod('click')}>
                    <span className="payment-option-check"><Check size={12} strokeWidth={3} aria-hidden="true" /></span>
                    <span className="payment-option-icon">
                      <ClickLogo size={36} />
                    </span>
                    <span className="payment-option-title">{t('clickPay', lang)}</span>
                    <span className="payment-option-sub">{t('clickPaySub', lang)}</span>
                  </button>
                )}
                {availablePaymentMethods.payme && (
                  <button type="button"
                    className={`payment-option payme-opt${paymentMethod === 'payme' ? ' active' : ''}`}
                    onClick={() => setPaymentMethod('payme')}>
                    <span className="payment-option-check"><Check size={12} strokeWidth={3} aria-hidden="true" /></span>
                    <span className="payment-option-icon">
                      <PaymeLogo size={36} />
                    </span>
                    <span className="payment-option-title">{t('paymePay', lang)}</span>
                    <span className="payment-option-sub">{t('paymePaySub', lang)}</span>
                  </button>
                )}
                <button type="button"
                  disabled={!canUseCash}
                  aria-disabled={!canUseCash}
                  className={`payment-option cash-opt${paymentMethod === 'cash' && canUseCash ? ' active' : ''}${!canUseCash ? ' is-disabled' : ''}`}
                  onClick={() => { if (canUseCash) setPaymentMethod('cash'); }}>
                  <span className="payment-option-check"><Check size={12} strokeWidth={3} aria-hidden="true" /></span>
                  <span className="payment-option-icon">
                    <CashLogo size={36} />
                  </span>
                  <span className="payment-option-title">{t('cash', lang)}</span>
                  <span className="payment-option-sub">{cashRestricted ? t('cashRestrictedSub', lang) : t('cashDelivery', lang)}</span>
                </button>
              </div>
              {cashRestricted && (
                <div className="payment-restricted-alert" role="alert">
                  <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} aria-hidden="true" />
                  <span>{cashRestrictedReason || t('cashRestrictedBanner', lang)}</span>
                </div>
              )}
              {(paymentMethod === 'click' || paymentMethod === 'payme') && (
                <div style={{ marginTop: 10, padding: '10px 14px', borderRadius: 12, background: 'var(--chip-bg)', border: '1px solid var(--border)', fontSize: 12, color: 'var(--text2)', display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Zap size={14} color="var(--primary)" style={{ flexShrink: 0 }} aria-hidden="true" />
                  <span>{t('quickOnlineHint', lang).replace('{provider}', paymentMethod === 'click' ? 'Click' : 'Payme')}</span>
                </div>
              )}
            </div>

            <div style={{ marginBottom: 20 }}>
              <input type="text" className="promo-input" style={{ width: '100%' }} placeholder={t('orderNote', lang)}
                value={note} onChange={e => setNote(e.target.value)} />
            </div>

            <div className="summary-card-new">
              <div className="summary-row"><span>{t('products', lang)}</span><span>{subtotal.toLocaleString()} so&apos;m</span></div>
              <div className="summary-row"><span>{fulfillmentMode === 'pickup' ? t('pickup', lang) : t('deliveryFee', lang)}</span><span>{deliveryFee.toLocaleString()} so&apos;m</span></div>
              {appliedCoupon && (
                <div className="summary-row" style={{ color: 'var(--success)' }}><span>{t('discountLabel', lang)}</span><span>-{discount.toLocaleString()} so&apos;m</span></div>
              )}
              {usePoints && pointsUsed > 0 && (
                <div className="summary-row" style={{ color: 'var(--accent)' }}><span>{t('pointsLabelShort', lang)}</span><span>-{pointsUsed.toLocaleString()} so&apos;m</span></div>
              )}
              <div className="summary-total">
                <span>{t('total', lang)}:</span>
                <span className="total-golden">{total.toLocaleString()} so&apos;m</span>
              </div>
            </div>

            {deliveryZoneError && (
              <div className="payment-restricted-alert" role="alert" style={{ marginBottom: 12 }}>
                <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} aria-hidden="true" />
                <span>{deliveryZoneError}</span>
              </div>
            )}

            <button className="btn-order" onClick={placeOrder} disabled={orderDisabled}>{ordering ? t('sending', lang) : t('placeOrder', lang)}</button>
          </div>
        )}
      </div>

      {/* ORDERS PAGE */}
      <div id="page-orders" className={`page${page === 'orders' ? ' active' : ''}`}>
        <h2 className="page-heading">{t('ordersTitle', lang)}</h2>
        <div id="orders-list">
          {orders === null && (
            <div className="orders-message" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
              <Loader2 size={28} color="var(--primary)" aria-hidden="true" />
              <span>{t('loading', lang)}</span>
            </div>
          )}
          {orders === 'no-auth' && (
            <div className="orders-message" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
              <AlertTriangle size={32} color="var(--accent-text)" aria-hidden="true" />
              <span>{t('telegramLogin', lang)}</span>
            </div>
          )}
          {orders === 'error' && (
            <div className="orders-message" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
              <Package size={44} strokeWidth={1.6} color="var(--text2)" aria-hidden="true" />
              <div className="orders-error">{t('loadFailed', lang)}</div>
              <button onClick={fetchOrders} className="orders-retry" style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                <RefreshCw size={15} aria-hidden="true" />
                <span>{t('retry', lang)}</span>
              </button>
            </div>
          )}
          {Array.isArray(orders) && orders.length === 0 && (
            <div className="orders-message empty-orders" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
              <Package size={52} strokeWidth={1.5} color="var(--text2)" aria-hidden="true" />
              <div className="empty-orders-title">{t('noOrders', lang)}</div>
              <div>{t('firstOrder', lang)}</div>
              <button onClick={() => nav('menu')} className="orders-retry" style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                <UtensilsCrossed size={15} aria-hidden="true" />
                <span>{t('menuCta', lang)}</span>
              </button>
            </div>
          )}
          {Array.isArray(orders) && orders.map(order => {
            const status = orderStatusMap[order.status] || { label: order.status, color: '#FFD4A3' };
            const date = new Date(order.created_at).toLocaleDateString('uz-UZ', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
            const items = Array.isArray(order.items) ? order.items : [];
            return (
              <div key={order.id} className="order-card" onClick={() => showOrderTracking(order.id)}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                  <span className="order-card-id">#{order.id}</span>
                  <span style={{ fontSize: 12, fontWeight: 700, color: status.color, background: status.color + '22', padding: '4px 10px', borderRadius: 50 }}>
                    {status.label}
                  </span>
                </div>
                <div style={{ marginBottom: 10 }}>
                  {items.map((i, idx) => (
                    <div key={idx} className="order-card-item">• {i[`name_${lang}` as 'name_uz' | 'name_ru' | 'name_en'] || i.name_uz || i.name_ru || i.name || 'Taom'} ×{i.qty || 1}</div>
                  ))}
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 10, borderTop: '1px solid rgba(255,255,255,0.05)', paddingTop: 10 }}>
                  <span className="order-card-date">{date}</span>
                  <span className="order-card-total">{(order.total || 0).toLocaleString()} so'm</span>
                  <span className="order-card-status">{t('orderStatus', lang)} →</span>
                </div>
                {order.status === 'new' && !(order.payment_status === 'paid' && order.payment_method !== 'cash') && (
                  <button className="order-cancel-button" type="button" disabled={cancellingOrderId === order.id}
                    onClick={event => { event.stopPropagation(); setCancelOrderId(order.id); }}>
                    {cancellingOrderId === order.id ? t('cancelling', lang) : t('cancelOrder', lang)}
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* WISHLIST PAGE */}
      <div id="page-wishlist" className={`page${page === 'wishlist' ? ' active' : ''}`}>
        <h2 className="page-heading" style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <Heart size={22} color="var(--primary)" fill="var(--primary)" aria-hidden="true" />
          <span>{t('wishlistTitle', lang)}</span>
        </h2>
        <div className="menu-grid">
          {menuItems.filter(i => wishlist.includes(i.id)).length === 0 && (
            <p style={{ gridColumn: '1/-1', textAlign: 'center', padding: 40, color: 'var(--text2)' }}>{t('emptyWishlist', lang)}</p>
          )}
          {menuItems.filter(i => wishlist.includes(i.id)).map(i => (
            <div className="card" key={i.id} onClick={() => setSelectedProduct(i)}>
              <div className="card-top" style={{ height: 100 }}>
                {(i.image_thumb_url || i.image_url)
                  ? <img src={i.image_thumb_url || i.image_url || ''} className="card-img" alt="" />
                  : <div className="card-placeholder" style={{ background: gradFor(i) }}><UtensilsCrossed size={28} color="#fff" aria-hidden="true" /></div>}
              </div>
              <div className="card-body">
                <div className="card-title">{nameFor(i)}</div>
                <div className="card-price">{i.price.toLocaleString()} so'm</div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* PROFILE PAGE */}
      <div id="page-profile" className={`page${page === 'profile' ? ' active' : ''}`}>
        <div style={{ textAlign: 'center', padding: '20px 0 12px' }}>
          <div id="profile-avatar-display" onClick={() => setAvatarModalOpen(true)}
            style={{ width: 90, height: 90, borderRadius: '50%', margin: '0 auto 12px', cursor: 'pointer', position: 'relative', background: avatar.bg, display: 'flex', alignItems: 'center', justifyContent: 'center', boxShadow: '0 6px 22px rgba(166,13,18,0.28)', border: '3px solid var(--primary)', transition: 'transform 0.2s' }}>
            {telegramPhoto
              ? <img className="telegram-profile-photo" src={telegramPhoto} alt={`${fullName} profili`} referrerPolicy="no-referrer" />
              : <AvatarGlyph icon={avatar.icon} size={38} />}
            <div style={{ position: 'absolute', bottom: 0, right: 0, width: 26, height: 26, borderRadius: '50%', background: 'var(--primary)', border: '2px solid var(--bg)', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#fff' }}>
              <Pencil size={12} aria-hidden="true" />
            </div>
          </div>
          <div style={{ fontSize: 20, fontWeight: 800, color: 'var(--text)' }}>{fullName}</div>
          <div style={{ color: 'var(--accent-text)', fontSize: 14, marginTop: 2 }}>{telegramUser?.username ? '@' + telegramUser.username : ''}</div>
          <div className="profile-phone">
            {phoneNumber
            ? <><span>{t('phoneShare', lang)}</span><strong>{phoneNumber}</strong><span className="phone-verified">{t('verifiedPhone', lang)}</span></>
              : phoneVerified
              ? <span className="phone-verified">{t('verifiedPhone', lang)}</span>
              : <><span>{t('phoneShare', lang)}</span><button type="button" onClick={() => tg.openTelegramLink(`https://t.me/${BOT_USERNAME}?start=share_phone`)}>{t('share', lang)}</button></>}
          </div>
        </div>

        <div className="summary-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 4 }}>
            <div style={{ textAlign: 'center', flex: 1 }}>
              <div style={{ fontSize: 12, color: 'var(--text2)' }}>{t('profileOrders', lang)}</div>
              <div style={{ fontSize: 18, fontWeight: 900, color: 'var(--text)' }}>{profile.orders}</div>
            </div>
            <div style={{ textAlign: 'center', flex: 1 }}>
              <div style={{ fontSize: 12, color: 'var(--text2)' }}>{t('spent', lang)}</div>
              <div style={{ fontSize: 18, fontWeight: 900, color: 'var(--text)' }}>{profile.spent.toLocaleString()} so'm</div>
            </div>
          </div>
          <p style={{ marginTop: 16, color: 'var(--accent-text)', fontWeight: 800, textAlign: 'center', display: 'inline-flex', width: '100%', justifyContent: 'center', alignItems: 'center', gap: 6 }}>
            <Coins size={16} aria-hidden="true" />
            <span>{profile.points} {t('pointsLabel', lang)}</span>
          </p>
          <div style={{ height: 1, background: 'var(--border)', margin: '20px 0' }}></div>
          <p style={{ fontWeight: 700, marginBottom: 12, color: 'var(--text)' }}>{t('selectLanguage', lang)}:</p>
          <select className="promo-input" style={{ width: '100%' }} defaultValue={lang} onChange={changeLang}>
            <option value="uz">O&apos;zbekcha</option>
            <option value="ru">Русский</option>
            <option value="en">English</option>
          </select>
          <div className="theme-setting">
            <div>
              <strong>{t(theme === 'dark' ? 'darkMode' : 'lightMode', lang)}</strong>
              <span>{t('switchTheme', lang)}</span>
            </div>
            <button type="button" className="theme-toggle" onClick={() => setTheme(current => current === 'dark' ? 'light' : 'dark')}
              aria-label={t(theme === 'dark' ? 'lightMode' : 'darkMode', lang)} aria-pressed={theme === 'dark'}>
              {theme === 'dark' ? <Sun aria-hidden="true" /> : <Moon aria-hidden="true" />}
              <span>{t(theme === 'dark' ? 'lightMode' : 'darkMode', lang)}</span>
            </button>
          </div>
        </div>
      </div>

      {/* SUCCESS PAGE */}
      {page === 'success' && (
        <div id="page-success" className="page active" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: '80vh', textAlign: 'center', padding: 32 }}>
          <div style={{ width: 92, height: 92, borderRadius: '50%', background: 'linear-gradient(135deg, #16794B, #22A06B)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: 24, animation: 'successPop 0.5s cubic-bezier(0.175, 0.885, 0.32, 1.275)' }}>
            <CheckCircle2 size={44} color="#FFFFFF" aria-hidden="true" />
          </div>
          <h2 style={{ fontSize: 24, fontWeight: 800, color: 'var(--text)', marginBottom: 8 }}>{t('successTitle', lang)}</h2>
          <p style={{ color: 'var(--text2)', fontSize: 15, marginBottom: 20 }}>{t('successSub', lang)}</p>
          <div style={{ background: 'var(--gradient)', borderRadius: 50, padding: '10px 28px', fontSize: 22, fontWeight: 800, color: '#fff', marginBottom: 16 }}>{successOrderNum}</div>
          <div style={{ background: 'var(--card-bg)', borderRadius: 12, padding: '12px 24px', marginBottom: 24, border: '1px solid var(--border)', display: 'inline-flex', alignItems: 'center', gap: 10 }}>
            <Clock size={20} color="var(--primary)" aria-hidden="true" />
            <span style={{ color: 'var(--text)', fontSize: 15, fontWeight: 700 }}>{t('etaEstimate', lang)}</span>
          </div>
          <div style={{ color: 'var(--accent-text)', fontSize: 14, fontWeight: 700, marginBottom: 28, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Gift size={16} aria-hidden="true" />
            <span>{successPoints || t('pointsCalculating', lang)}</span>
          </div>
          <button onClick={() => nav('orders')} style={{ width: '100%', padding: 16, borderRadius: 16, border: 'none', background: 'var(--gradient)', color: '#fff', fontSize: 16, fontWeight: 800, marginBottom: 12, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 8 }}>
            <Package size={18} aria-hidden="true" />
            <span>{t('viewMyOrders', lang)}</span>
          </button>
          <button onClick={() => nav('menu')} style={{ width: '100%', padding: 16, borderRadius: 16, background: 'var(--card-bg)', color: 'var(--text)', border: '1px solid var(--border)', fontSize: 16, fontWeight: 700, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 8 }}>
            <Home size={18} aria-hidden="true" />
            <span>{t('backToHome', lang)}</span>
          </button>
        </div>
      )}

      {/* TRACKING PAGE */}
      {page === 'tracking' && (
        <div id="page-tracking" className="page tracking-page active">
          <div className="tracking-header">
            <button type="button" className="tracking-back-button" aria-label={t('ordersTitle', lang)} onClick={() => nav('orders')}>
              <ArrowLeft size={18} aria-hidden="true" />
            </button>
            <h2 className="tracking-title">{t('trackingTitle', lang)}</h2>
          </div>

          <div className="card" style={{ borderRadius: 16, padding: 16, marginBottom: 16, border: '1px solid var(--border)' }}>
            <div style={{ color: 'var(--text2)', fontSize: 13 }}>{t('orderNumberLabel', lang)}</div>
            <div style={{ color: 'var(--primary)', fontSize: 22, fontWeight: 800 }}>#{trackingId}</div>
            <div>{trackingStatus === 'cancelled' && <span style={{ color: '#D9262C', fontWeight: 700 }}>{t('statusCancelled', lang)}</span>}</div>
          </div>

          {trackingPayment && (trackingStatus !== 'cancelled' || trackingPayment.status === 'cancelled' || trackingPayment.status === 'rejected') && (
            <div className="card" style={{ borderRadius: 16, padding: 16, marginBottom: 16, border: '1px solid var(--border)' }}>
              <div style={{ color: 'var(--text2)', fontSize: 13, marginBottom: 6, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <CreditCard size={14} aria-hidden="true" />
                <span>{t('paymentLabel', lang)}</span>
              </div>
              {trackingPayment.method === 'cash' ? (
                <div style={{ color: 'var(--text)', fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Banknote size={18} color="var(--success)" aria-hidden="true" />
                  <span>{t('cashTrackingNote', lang).replace('{total}', trackingPayment.total.toLocaleString())}</span>
                </div>
              ) : trackingPayment.status === 'paid' ? (
                <div className="payment-status-box paid">
                  <div style={{ color: '#16794B', fontWeight: 800, fontSize: 16, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <CheckCircle2 size={18} aria-hidden="true" />
                    {trackingPayment.method === 'click' ? <ClickLogo size={24} /> : <PaymeLogo size={24} />}
                    <span>{t('paidLabel', lang)} {trackingPayment.method === 'click' ? '(Click)' : trackingPayment.method === 'payme' ? '(Payme)' : ''}</span>
                  </div>
                  <div style={{ color: 'var(--text2)', fontSize: 12, marginTop: 4 }}>
                    {t('paidAmountLabel', lang)}: {trackingPayment.total.toLocaleString()} so&apos;m
                  </div>
                </div>
              ) : trackingPayment.status === 'rejected' || trackingPayment.status === 'cancelled' ? (
                <div className={`payment-status-box ${trackingPayment.status}`}>
                  <div style={{ color: '#D9262C', fontWeight: 800, fontSize: 15, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <AlertTriangle size={18} aria-hidden="true" />
                    {trackingPayment.method === 'click' ? <ClickLogo size={24} /> : <PaymeLogo size={24} />}
                    <span>{trackingPayment.status === 'rejected' ? t('paymentRejectedTitle', lang) : t('paymentCancelledTitle', lang)}</span>
                  </div>
                  <div style={{ color: 'var(--text2)', fontSize: 12, marginTop: 6 }}>
                    {t('paymentRejectedSub', lang)}
                  </div>
                </div>
              ) : (
                <div className="payment-status-box pending">
                  <div style={{ color: '#FFB800', fontWeight: 800, fontSize: 15, marginBottom: 6, display: 'flex', alignItems: 'center', gap: 8 }}>
                    {trackingPayment.method === 'click' ? <ClickLogo size={24} /> : <PaymeLogo size={24} />}
                    <span className="payment-pulse"></span>
                    {t('paymentPendingTitle', lang).replace('{provider}', trackingPayment.method === 'click' ? 'Click' : 'Payme')}
                  </div>
                  <div style={{ color: '#fff', fontSize: 14, fontWeight: 700, marginBottom: 8 }}>
                    {t('totalAmountLabel', lang)}: {trackingPayment.total.toLocaleString()} so&apos;m
                  </div>
                  <p style={{ color: 'var(--text2)', fontSize: 12, marginBottom: 8 }}>
                    {t('pressToPay', lang)}
                  </p>
                  <button
                    type="button"
                    disabled={payingNow}
                    className={`payment-cta-button ${trackingPayment.method === 'click' ? 'click-btn' : 'payme-btn'}`}
                    onClick={() => {
                      if (payingNow) return;
                      if (trackingPayment.paymentUrl) {
                        openPaymentUrl(trackingPayment.paymentUrl);
                      } else {
                        void fetchPaymentLink(trackingId || '', trackingPayment.method, true);
                      }
                    }}>
                    {payingNow ? (
                      <>
                        <Loader2 size={18} aria-hidden="true" />
                        <span>{t('loadingLink', lang)}</span>
                      </>
                    ) : trackingPayment.method === 'click' ? (
                      <>
                        <ClickLogo size={24} />
                        <span>{t('payWithProvider', lang).replace('{provider}', 'Click')}</span>
                      </>
                    ) : (
                      <>
                        <PaymeLogo size={24} />
                        <span>{t('payWithProvider', lang).replace('{provider}', 'Payme')}</span>
                      </>
                    )}
                  </button>
                </div>
              )}
            </div>
          )}

          <div className="card" style={{ borderRadius: 16, padding: 16, marginBottom: 16, border: '1px solid var(--border)' }}>
            <div>
              {trackingStatus && trackingStatus !== 'cancelled' && trackingSteps.map((step, idx) => {
                const s = stepLabels[step];
                const isDone = idx <= currentStepIdx;
                const isCurrent = idx === currentStepIdx;
                return (
                  <div key={step} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '12px 0', borderBottom: idx < trackingSteps.length - 1 ? '1px solid var(--border)' : undefined }}>
                    <div style={{
                      width: 42, height: 42, borderRadius: '50%', display: 'flex', alignItems: 'center', justifyContent: 'center',
                      background: isCurrent ? 'var(--gradient)' : isDone ? '#16794B' : 'var(--chip-bg)',
                      color: isCurrent || isDone ? '#fff' : 'var(--text2)',
                      boxShadow: isCurrent ? '0 0 18px rgba(166,13,18,0.35)' : 'none',
                      animation: isCurrent ? 'pulse 1.5s infinite' : undefined
                    }}>
                      {s.icon}
                    </div>
                    <div style={{ flex: 1 }}>
                      <div style={{ fontWeight: 700, color: isDone ? 'var(--text)' : 'var(--text2)' }}>{s.label}</div>
                      {s.time && isCurrent && <div style={{ fontSize: 12, color: 'var(--primary)' }}>{s.time}</div>}
                    </div>
                    {isDone && <Check size={18} color="#16794B" strokeWidth={2.5} aria-hidden="true" />}
                  </div>
                );
              })}
            </div>
          </div>

          {showRating && (
            <div className="card" style={{ borderRadius: 16, padding: 16, textAlign: 'center', border: '1px solid var(--border)' }}>
              <div style={{ color: 'var(--text)', fontWeight: 700, marginBottom: 12 }}>{t('rateService', lang)}</div>
              <div style={{ display: 'flex', justifyContent: 'center', gap: 10 }}>
                {[1, 2, 3, 4, 5].map(r => (
                  <button key={r} onClick={() => rateOrder(r)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#F4A900', padding: 4 }} aria-label={`${r}`}>
                    <Star size={28} fill="#F4A900" aria-hidden="true" />
                  </button>
                ))}
              </div>
            </div>
          )}

          <button onClick={() => nav('menu')}
            style={{ width: '100%', padding: 14, borderRadius: 14, background: 'var(--card-bg)', color: 'var(--text)', fontSize: 15, fontWeight: 700, cursor: 'pointer', border: '1px solid var(--border)', marginTop: 8, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 8 }}>
            <Home size={18} aria-hidden="true" />
            <span>{t('backToHome', lang)}</span>
          </button>
        </div>
      )}

      {/* CONTACT PAGE */}
      <div id="page-contact" className={`page${page === 'contact' ? ' active' : ''}`}>
        <h2 className="page-heading" style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <Phone size={20} color="var(--primary)" aria-hidden="true" />
          <span>{t('contactTitle', lang)}</span>
        </h2>
        <div className="contact-intro card">
          <div className="card-body">
            <div className="contact-brand">GUSTO • BY EGO</div>
            <p>{t('contactIntro', lang)}</p>
            <span className="contact-hours" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <Clock3 size={14} aria-hidden="true" />
              <span>{t('openingHours', lang)}</span>
            </span>
          </div>
        </div>
        <section className="contact-links" aria-label={t('contactTitle', lang)}>
          <a className="contact-link-card" href="tel:+998946719009">
            <span><Phone size={18} aria-hidden="true" /></span><span><strong>{t('orderByPhone', lang)}</strong><small>+998 94 671-90-09</small></span>
          </a>
          <a className="contact-link-card" href="tel:+998956729009">
            <span><Phone size={18} aria-hidden="true" /></span><span><strong>{t('orderByPhone', lang)}</strong><small>+998 95 672-90-09</small></span>
          </a>
          <a className="contact-link-card" href="https://www.instagram.com/fooodcity_official/" target="_blank" rel="noopener noreferrer">
            <span><Instagram size={18} aria-hidden="true" /></span><span><strong>{t('instagram', lang)}</strong><small>@fooodcity_official</small></span>
          </a>
          <a className="contact-link-card" href={`https://t.me/${BOT_USERNAME}`} target="_blank" rel="noopener noreferrer">
            <span><Send size={18} aria-hidden="true" /></span><span><strong>{t('telegram', lang)}</strong><small>@{BOT_USERNAME}</small></span>
          </a>
        </section>
        <section className="faq-section">
          <h3>{t('faq', lang)}</h3>
          <details><summary>{t('faqDeliveryQ', lang)}</summary><p>{t('faqDeliveryA', lang)}</p></details>
          <details><summary>{t('faqCancelQ', lang)}</summary><p>{t('faqCancelA', lang)}</p></details>
          <details><summary>{t('faqPaymentQ', lang)}</summary><p>{t('faqPaymentA', lang)}</p></details>
          <details><summary>{t('faqPickupQ', lang)}</summary><p>{t('faqPickupA', lang)}</p></details>
          <details><summary>{t('faqPhoneQ', lang)}</summary><p>{t('faqPhoneA', lang)}</p></details>
          <a href="tel:+998946719009">{t('faqMore', lang)}</a>
        </section>
      </div>

      {cancelOrderId && (
        <div className="cancel-confirm-backdrop" role="presentation"
          onClick={() => { if (!cancellingOrderId) setCancelOrderId(null); }}>
          <section className="cancel-confirm-card" role="dialog" aria-modal="true" aria-labelledby="cancel-confirm-title"
            onClick={event => event.stopPropagation()}>
            <h2 id="cancel-confirm-title">{t('confirmCancelTitle', lang)}</h2>
            <p>{t('confirmCancelBody', lang)}</p>
            {Array.isArray(orders) && orders.find(o => o.id === cancelOrderId)?.payment_method === 'cash' && (
              <p style={{ color: '#ffb800', fontSize: 13, marginTop: 8 }}>{t('confirmCancelCashWarning', lang)}</p>
            )}
            <div>
              <button type="button" className="cancel-keep-button" disabled={!!cancellingOrderId} onClick={() => setCancelOrderId(null)}>
                {t('keepOrder', lang)}
              </button>
              <button type="button" className="cancel-confirm-button" disabled={!!cancellingOrderId} onClick={() => void confirmOrderCancellation()}>
                {cancellingOrderId ? t('cancelling', lang) : t('confirmCancel', lang)}
              </button>
            </div>
          </section>
        </div>
      )}

      {selectedProduct && (
        <div className="product-sheet-backdrop" onClick={() => setSelectedProduct(null)}>
          <section className="product-sheet" role="dialog" aria-modal="true" aria-label={nameFor(selectedProduct)}
            onClick={event => event.stopPropagation()}>
            <div className="product-sheet-image">
              {selectedProduct.image_url
                ? <img src={selectedProduct.image_url} alt={nameFor(selectedProduct)} />
                : <div style={{ background: gradFor(selectedProduct), display: 'flex', alignItems: 'center', justifyContent: 'center' }}><UtensilsCrossed size={44} color="#fff" aria-hidden="true" /></div>}
              <button className="product-sheet-fav" onClick={() => toggleFav(selectedProduct.id)}
                aria-label={wishlist.includes(selectedProduct.id) ? 'Saqlanganlardan olib tashlash' : 'Saqlanganlarga qo‘shish'}>
                <Heart
                  size={18}
                  fill={wishlist.includes(selectedProduct.id) ? 'var(--primary)' : 'none'}
                  color="var(--primary)"
                  aria-hidden="true"
                />
              </button>
              <button className="product-sheet-close" onClick={() => setSelectedProduct(null)} aria-label="Yopish"><X size={18} aria-hidden="true" /></button>
            </div>
            <div className="product-sheet-content">
              <span className="product-sheet-category">{selectedProduct.categories?.[`name_${lang}` as 'name_uz' | 'name_ru' | 'name_en'] || selectedProduct.categories?.name_uz || 'GUSTO'}</span>
              <h2>{nameFor(selectedProduct)}</h2>
              <p>{(selectedProduct[`description_${lang}`] as string | undefined) || selectedProduct.description_uz || 'Yangi tayyorlangan, mazali taom.'}</p>
              {selectedProduct.is_available ? (
                <div className="product-sheet-bottom">
                  <div className="product-sheet-quantity">
                    <button onClick={() => updateQty(selectedProduct.id, -1)} disabled={!cart[selectedProduct.id]} aria-label="Miqdorni kamaytirish">−</button>
                    <span>{cart[selectedProduct.id]?.qty || 0}</span>
                    <button onClick={() => {
                      if (cart[selectedProduct.id]) updateQty(selectedProduct.id, 1);
                      else addCart(selectedProduct.id);
                    }} aria-label="Miqdorni oshirish">+</button>
                  </div>
                  <button className="product-sheet-add" onClick={() => {
                    if (!cart[selectedProduct.id]) addCart(selectedProduct.id);
                    setSelectedProduct(null);
                  }}>
                    Savatga · {((cart[selectedProduct.id]?.qty || 1) * selectedProduct.price).toLocaleString()} so‘m
                  </button>
                </div>
              ) : <div className="product-unavailable">Hozircha mavjud emas</div>}
            </div>
          </section>
        </div>
      )}

      {selectedStoryIndex !== null && stories[selectedStoryIndex] && (
        <div className="story-viewer" role="dialog" aria-modal="true" onClick={() => setSelectedStoryIndex(null)}>
          <div className="story-viewer-card" onClick={event => event.stopPropagation()}>
            <img src={stories[selectedStoryIndex].image_url} alt={localizedPromotion(stories[selectedStoryIndex], 'title')} />
            <div className="story-progress">
              {stories.map((story, index) => <span key={story.id} className={index <= selectedStoryIndex ? 'seen' : ''} />)}
            </div>
            <button className="story-viewer-close" onClick={() => setSelectedStoryIndex(null)} aria-label="Storyni yopish">×</button>
            {selectedStoryIndex > 0 && <button className="story-prev" onClick={() => setSelectedStoryIndex(index => index === null ? 0 : index - 1)} aria-label="Oldingi story">‹</button>}
            {selectedStoryIndex < stories.length - 1 && <button className="story-next" onClick={() => setSelectedStoryIndex(index => index === null ? 0 : index + 1)} aria-label="Keyingi story">›</button>}
            <div className="story-viewer-caption">
              <strong>{localizedPromotion(stories[selectedStoryIndex], 'title')}</strong>
              <span>{localizedPromotion(stories[selectedStoryIndex], 'subtitle')}</span>
            </div>
          </div>
        </div>
      )}

      {/* CART BAR */}
      {page === 'menu' && cartCount > 0 && (
        <div className="cart-bar" onClick={() => nav('cart')}>
          <div className="cart-bar-left" style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            <ShoppingBag size={18} aria-hidden="true" />
            <span>{cartCount} {t('cartProductsCount', lang)}</span>
          </div>
          <div className="cart-bar-mid">{t('viewCartBar', lang)}</div>
          <div className="cart-bar-right">{cartTotal.toLocaleString()} so&apos;m</div>
        </div>
      )}

      {/* NAVBAR */}
      <div className="navbar">
        {([
          { key: 'menu', icon: <Home size={20} strokeWidth={page === 'menu' ? 2.4 : 2} aria-hidden="true" />, label: t('navMenu', lang) },
          { key: 'orders', icon: <Package size={20} strokeWidth={page === 'orders' ? 2.4 : 2} aria-hidden="true" />, label: t('navOrders', lang) },
          { key: 'wishlist', icon: <Heart size={20} strokeWidth={page === 'wishlist' ? 2.4 : 2} aria-hidden="true" />, label: t('navSaved', lang) },
          { key: 'profile', icon: <User size={20} strokeWidth={page === 'profile' ? 2.4 : 2} aria-hidden="true" />, label: t('navProfile', lang) },
          { key: 'contact', icon: <Phone size={20} strokeWidth={page === 'contact' ? 2.4 : 2} aria-hidden="true" />, label: t('navContact', lang) }
        ] as { key: Page; icon: React.ReactNode; label: string }[]).map(n => (
          <div key={n.key} className={`nav-item${page === n.key ? ' active' : ''}`} onClick={() => nav(n.key)}>
            <i style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}>{n.icon}</i>
            <span>{n.label}</span>
            <div className="nav-dot"></div>
          </div>
        ))}
      </div>

      {/* AVATAR SELECTOR MODAL */}
      {avatarModalOpen && (
        <div id="avatar-modal" style={{ display: 'flex', position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(0,0,0,0.72)', backdropFilter: 'blur(4px)', alignItems: 'flex-end', justifyContent: 'center' }}
          onClick={e => { if (e.target === e.currentTarget) setAvatarModalOpen(false); }}>
          <div style={{ background: 'var(--card-bg)', borderTop: '1px solid var(--border)', borderRadius: '24px 24px 0 0', width: '100%', maxHeight: '85vh', overflowY: 'auto', padding: '20px 16px 40px' }}>
            <div style={{ width: 40, height: 4, background: 'var(--border)', borderRadius: 2, margin: '0 auto 20px' }}></div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
              <h3 style={{ color: 'var(--text)', fontSize: 18, fontWeight: 800, margin: 0, display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                <Sparkles size={18} color="var(--primary)" aria-hidden="true" />
                <span>{t('avatarModalTitle', lang)}</span>
              </h3>
              <button onClick={() => setAvatarModalOpen(false)} style={{ background: 'var(--chip-bg)', border: '1px solid var(--border)', color: 'var(--text)', width: 34, height: 34, borderRadius: 10, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }} aria-label="Yopish">
                <X size={16} aria-hidden="true" />
              </button>
            </div>
            <div>
              {tg.initDataUnsafe?.user?.photo_url && (
                <button type="button" className="telegram-photo-option" onClick={() => {
                  safeStorageRemove('foodcity-profile-photo');
                  setUseTelegramPhoto(true);
                  setAvatarModalOpen(false);
                }}>
                  <img src={tg.initDataUnsafe.user.photo_url} alt="" referrerPolicy="no-referrer" />
                  {t('useTelegramPhoto', lang)}
                </button>
              )}
              <div style={{ color: 'var(--text2)', fontSize: 12, fontWeight: 800, marginBottom: 10, textTransform: 'uppercase', letterSpacing: 1 }}>Klassik uslublar</div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5,1fr)', gap: 8, marginBottom: 20 }}>
                {AVATARS.filter(a => a.id.startsWith('m')).map(a => (
                  <AvatarCell key={a.id} avatar={a} selected={a.id === avatarId} onSelect={selectAvatar} />
                ))}
              </div>
              <div style={{ color: 'var(--text2)', fontSize: 12, fontWeight: 800, marginBottom: 10, textTransform: 'uppercase', letterSpacing: 1 }}>Zamonaviy uslublar</div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5,1fr)', gap: 8 }}>
                {AVATARS.filter(a => a.id.startsWith('f')).map(a => (
                  <AvatarCell key={a.id} avatar={a} selected={a.id === avatarId} onSelect={selectAvatar} />
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

function AvatarCell({ avatar, selected, onSelect }: { avatar: Avatar; selected: boolean; onSelect: (id: string) => void }) {
  return (
    <div className="avatar-grid-item" onClick={() => onSelect(avatar.id)}
      style={{ background: selected ? 'rgba(166,13,18,0.14)' : 'var(--chip-bg)', border: `2px solid ${selected ? 'var(--primary)' : 'transparent'}` }}>
      <div style={{ width: 48, height: 48, borderRadius: '50%', margin: '0 auto 4px', background: avatar.bg, display: 'flex', alignItems: 'center', justifyContent: 'center', boxShadow: selected ? '0 0 12px rgba(166,13,18,0.4)' : undefined }}>
        <AvatarGlyph icon={avatar.icon} size={22} />
      </div>
      <div style={{ fontSize: 10, color: 'var(--text2)', fontWeight: 600, lineHeight: 1.2 }}>{avatar.label}</div>
    </div>
  );
}

function FulfillmentSelector({ mode, onChange, variant }: {
  mode: FulfillmentMode;
  onChange: (mode: FulfillmentMode) => void;
  variant?: 'cart';
}) {
  return (
    <div className={`fulfillment-selector${variant === 'cart' ? ' cart-page-fulfillment' : ''}`} role="group" aria-label={t('delivery', lang)}>
      <button type="button" className={mode === 'delivery' ? 'active' : ''} aria-pressed={mode === 'delivery'} onClick={() => onChange('delivery')}>
        <Bike aria-hidden="true" /><span>{t('delivery', lang)}</span>
      </button>
      <button type="button" className={mode === 'pickup' ? 'active' : ''} aria-pressed={mode === 'pickup'} onClick={() => onChange('pickup')}>
        <Store aria-hidden="true" /><span>{t('pickup', lang)}</span>
      </button>
    </div>
  );
}
