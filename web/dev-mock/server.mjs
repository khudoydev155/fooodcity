/**
 * DEVELOPMENT-ONLY MOCK BACKEND SERVER (Food City)
 *
 * Strictly for local visual previews (`npm run dev:mock`).
 * NEVER run in production, NEVER connects to Supabase or Telegram,
 * and contains ONLY dummy placeholder contacts and fake mock orders.
 */
import crypto from 'node:crypto';
import http from 'node:http';

if (process.env.NODE_ENV === 'production') {
  throw new Error('web/dev-mock/server.mjs must NEVER run with NODE_ENV=production');
}

const PORT = Number(process.env.MOCK_PORT || 8010);
const HOST = '127.0.0.1';
const WEB_ORIGIN = (process.env.WEB_APP_URL || 'http://localhost:3000').replace(/\/+$/, '');

// Categories directly matching supabase/seed.sql
const CATEGORIES = [
  { id: '11111111-1111-1111-1111-111111111111', name_uz: 'Burgerlar', name_ru: 'Бургеры', name_en: 'Burgers', emoji: '🍔', sort_order: 1, is_active: true },
  { id: '22222222-2222-2222-2222-222222222222', name_uz: 'Pizzalar', name_ru: 'Пиццы', name_en: 'Pizzas', emoji: '🍕', sort_order: 2, is_active: true },
  { id: '33333333-3333-3333-3333-333333333333', name_uz: 'Sneklar', name_ru: 'Снеки', name_en: 'Snacks', emoji: '🍟', sort_order: 3, is_active: true },
  { id: '44444444-4444-4444-4444-444444444444', name_uz: 'Ichimliklar', name_ru: 'Напитки', name_en: 'Drinks', emoji: '🥤', sort_order: 4, is_active: true },
  { id: '55555555-5555-5555-5555-555555555555', name_uz: 'Kombolar', name_ru: 'Комбо', name_en: 'Combos', emoji: '🍱', sort_order: 5, is_active: true },
];

// Items derived from supabase/seed.sql + local converted WebP dish photos where suited
const MENU_ITEMS = [
  {
    id: 'a1000001-0000-0000-0000-000000000001',
    category_id: '11111111-1111-1111-1111-111111111111',
    name_uz: 'Klassik Burger',
    name_ru: 'Классический Бургер',
    name_en: 'Classic Burger',
    description_uz: "Mol go'shti, pishloq, pomidor, maxsus sous",
    description_ru: 'Говядина, сыр, помидор, фирменный соус',
    description_en: 'Beef patty, cheese, tomato, signature sauce',
    price: 25000,
    image_url: '/images/tombik_doner.webp',
    emoji: '🍔',
    badge: '🔥 Hit',
    is_available: true,
    sort_order: 1,
    total_ordered: 185,
  },
  {
    id: 'a1000001-0000-0000-0000-000000000002',
    category_id: '11111111-1111-1111-1111-111111111111',
    name_uz: "Qo'shaloq Burger",
    name_ru: 'Двойной Бургер',
    name_en: 'Double Burger',
    description_uz: "Ikki karra mol go'shti, pishloq",
    description_ru: 'Двойная говядина, сыр',
    description_en: 'Double beef patty, cheese',
    price: 35000,
    image_url: '/images/iskandar_kabob.webp',
    emoji: '🍔',
    badge: null,
    is_available: true,
    sort_order: 2,
    total_ordered: 142,
  },
  {
    id: 'a1000001-0000-0000-0000-000000000003',
    category_id: '11111111-1111-1111-1111-111111111111',
    name_uz: 'Tovuqli Burger',
    name_ru: 'Куриный Бургер',
    name_en: 'Chicken Burger',
    description_uz: 'Qarsildoq tovuq filesi, aysberg, sous',
    description_ru: 'Хрустящее куриное филе, айсберг, соус',
    description_en: 'Crispy chicken fillet, iceberg, sauce',
    price: 22000,
    image_url: '/images/lavash.webp',
    emoji: '🍗',
    badge: null,
    is_available: true,
    sort_order: 3,
    total_ordered: 96,
  },
  {
    id: 'a2000002-0000-0000-0000-000000000001',
    category_id: '22222222-2222-2222-2222-222222222222',
    name_uz: 'Margarita',
    name_ru: 'Маргарита',
    name_en: 'Margherita',
    description_uz: "Mozzarella pishlog'i, tomat sousi",
    description_ru: 'Сыр моцарелла, томатный соус',
    description_en: 'Mozzarella cheese, tomato sauce',
    price: 45000,
    image_url: '/images/kushbashi_pide.webp',
    emoji: '🍕',
    badge: null,
    is_available: true,
    sort_order: 1,
    total_ordered: 120,
  },
  {
    id: 'a2000002-0000-0000-0000-000000000002',
    category_id: '22222222-2222-2222-2222-222222222222',
    name_uz: 'Pepperoni',
    name_ru: 'Пепперони',
    name_en: 'Pepperoni',
    description_uz: 'Pepperoni kolbasasi, mozzarella',
    description_ru: 'Колбаса пепперони, моцарелла',
    description_en: 'Pepperoni sausage, mozzarella',
    price: 55000,
    image_url: '/images/kushbashi_pide.webp',
    emoji: '🍕',
    badge: '🔥 Hit',
    is_available: true,
    sort_order: 2,
    total_ordered: 210,
  },
  {
    id: 'a2000002-0000-0000-0000-000000000003',
    category_id: '22222222-2222-2222-2222-222222222222',
    name_uz: 'Tovuqli Pizza',
    name_ru: 'Куриная Пицца',
    name_en: 'Chicken Pizza',
    description_uz: "Tovuq go'shti, qo'ziqorin, pishloq",
    description_ru: 'Курица, грибы, сыр',
    description_en: 'Chicken, mushrooms, cheese',
    price: 50000,
    image_url: '/images/kushbashi_pide.webp',
    emoji: '🍕',
    badge: '⭐ New',
    is_available: true,
    sort_order: 3,
    total_ordered: 88,
  },
  {
    id: 'a3000003-0000-0000-0000-000000000001',
    category_id: '33333333-3333-3333-3333-333333333333',
    name_uz: 'Kartoshka Fri',
    name_ru: 'Картофель Фри',
    name_en: 'French Fries',
    description_uz: 'Qarsildoq kartoshka',
    description_ru: 'Хрустящий картофель',
    description_en: 'Crispy fries',
    price: 15000,
    image_url: '/images/royal_hotdog.webp',
    emoji: '🍟',
    badge: null,
    is_available: true,
    sort_order: 1,
    total_ordered: 175,
  },
  {
    id: 'a3000003-0000-0000-0000-000000000002',
    category_id: '33333333-3333-3333-3333-333333333333',
    name_uz: 'Naggetslar',
    name_ru: 'Наггетсы',
    name_en: 'Nuggets',
    description_uz: 'Tovuq naggetslari (6 dona)',
    description_ru: 'Куриные наггетсы (6 шт)',
    description_en: 'Chicken nuggets (6 pcs)',
    price: 18000,
    image_url: null,
    emoji: '🍗',
    badge: null,
    is_available: true,
    sort_order: 2,
    total_ordered: 64,
  },
  {
    id: 'a3000003-0000-0000-0000-000000000003',
    category_id: '33333333-3333-3333-3333-333333333333',
    name_uz: 'Pishloqli tayoqchalar',
    name_ru: 'Сырные палочки',
    name_en: 'Cheese Sticks',
    description_uz: 'Eruvchan pishloqli tayoqchalar',
    description_ru: 'Палочки с плавленым сыром',
    description_en: 'Melted cheese sticks',
    price: 22000,
    image_url: null,
    emoji: '🧀',
    badge: null,
    is_available: false,
    sort_order: 3,
    total_ordered: 30,
  },
  {
    id: 'a4000004-0000-0000-0000-000000000001',
    category_id: '44444444-4444-4444-4444-444444444444',
    name_uz: 'Coca Cola 0.5L',
    name_ru: 'Кока-Кола 0.5л',
    name_en: 'Coca Cola 0.5L',
    description_uz: 'Muzdek kola',
    description_ru: 'Холодная кола',
    description_en: 'Ice cold cola',
    price: 8000,
    image_url: null,
    emoji: '🥤',
    badge: null,
    is_available: true,
    sort_order: 1,
    total_ordered: 150,
  },
  {
    id: 'a4000004-0000-0000-0000-000000000002',
    category_id: '44444444-4444-4444-4444-444444444444',
    name_uz: 'Fanta 0.5L',
    name_ru: 'Фанта 0.5л',
    name_en: 'Fanta 0.5L',
    description_uz: 'Apelsinli fanta',
    description_ru: 'Апельсиновая фанта',
    description_en: 'Orange fanta',
    price: 8000,
    image_url: null,
    emoji: '🥤',
    badge: null,
    is_available: true,
    sort_order: 2,
    total_ordered: 90,
  },
  {
    id: 'a4000004-0000-0000-0000-000000000003',
    category_id: '44444444-4444-4444-4444-444444444444',
    name_uz: 'Sprite 0.5L',
    name_ru: 'Спрайт 0.5л',
    name_en: 'Sprite 0.5L',
    description_uz: 'Limonli sprite',
    description_ru: 'Лимонный спрайт',
    description_en: 'Lemon sprite',
    price: 8000,
    image_url: null,
    emoji: '🥤',
    badge: null,
    is_available: true,
    sort_order: 3,
    total_ordered: 72,
  },
  {
    id: 'a5000005-0000-0000-0000-000000000001',
    category_id: '55555555-5555-5555-5555-555555555555',
    name_uz: 'Klassik Kombo',
    name_ru: 'Классическое Комбо',
    name_en: 'Classic Combo',
    description_uz: 'Burger, Fri, Kola',
    description_ru: 'Бургер, Фри, Кола',
    description_en: 'Burger, Fries, Cola',
    price: 45000,
    image_url: '/images/royal_hotdog.webp',
    emoji: '🍱',
    badge: null,
    is_available: true,
    sort_order: 1,
    total_ordered: 165,
  },
  {
    id: 'a5000005-0000-0000-0000-000000000002',
    category_id: '55555555-5555-5555-5555-555555555555',
    name_uz: 'Pizza Kombo',
    name_ru: 'Пицца Комбо',
    name_en: 'Pizza Combo',
    description_uz: 'Margarita, 2x Kola',
    description_ru: 'Маргарита, 2х Кола',
    description_en: 'Margherita, 2x Cola',
    price: 58000,
    image_url: '/images/kushbashi_pide.webp',
    emoji: '🍱',
    badge: '🔥 Hit',
    is_available: true,
    sort_order: 2,
    total_ordered: 198,
  },
  {
    id: 'a5000005-0000-0000-0000-000000000003',
    category_id: '55555555-5555-5555-5555-555555555555',
    name_uz: 'Katta Kombo',
    name_ru: 'Большое Комбо',
    name_en: 'Big Combo',
    description_uz: '2x Burger, 2x Fri, 2x Kola',
    description_ru: '2х Бургер, 2х Фри, 2х Кола',
    description_en: '2x Burger, 2x Fries, 2x Cola',
    price: 85000,
    image_url: '/images/iskandar_kabob.webp',
    emoji: '🍱',
    badge: null,
    is_available: true,
    sort_order: 3,
    total_ordered: 112,
  },
];

const PROMOTIONS = [
  {
    id: 'promo-mock-1',
    kind: 'banner',
    title_uz: 'Katta Kombo bilan do‘stlaringizni mehmon qiling (DEV MOCK)',
    title_ru: 'Большое комбо для компании (DEV MOCK)',
    title_en: 'Share Big Combo with friends (DEV MOCK)',
    subtitle_uz: 'DEMO10 promokodi bilan 10% chegirma (faqat dev mock)',
    subtitle_ru: 'Скидка 10% по промокоду DEMO10 (dev mock)',
    subtitle_en: 'Get 10% off with code DEMO10 (dev mock only)',
    image_url: '/images/lavash.webp',
    link_url: '/uz/menu',
    sort_order: 1,
    is_active: true,
  },
  {
    id: 'promo-mock-2',
    kind: 'story',
    title_uz: 'Issiq Pepperoni va Pide menyusi (DEV MOCK)',
    title_ru: 'Горячая Пепперони и пиде (DEV MOCK)',
    title_en: 'Fresh out of the oven Pizza & Pide (DEV MOCK)',
    subtitle_uz: 'Buyurtma tushganda yangi pishiriladi',
    subtitle_ru: 'Выпекается свежим сразу после заказа',
    subtitle_en: 'Baked fresh to order every time',
    image_url: '/images/kushbashi_pide.webp',
    link_url: '/uz/menu?category=22222222-2222-2222-2222-222222222222',
    sort_order: 2,
    is_active: true,
  },
];

const PUBLIC_CONFIG = {
  site_name: 'Food City',
  delivery: { mode: 'flat_fee', fee: 15000, currency: 'UZS' },
  loyalty: { earn_per_uzs: 1000, point_value_uzs: 10, max_discount_percent: 30 },
  contacts: {
    phones: ['+998 90 000 00 00', '+998 90 000 01 02'],
    instagram_handle: '@foodcity_dev_mock',
    instagram_url: 'https://instagram.com/foodcity_dev_mock',
    telegram_bot_handle: '@foodcity_dev_mock_bot',
    telegram_bot_url: 'https://t.me/foodcity_dev_mock_bot',
    opening_hours: '09:00 - 23:00 (DEV MOCK)',
  },
  branches: [
    {
      id: 'branch-mock-1',
      name_uz: 'Markaz filiali (DEV MOCK)',
      name_ru: 'Филиал Центр (DEV MOCK)',
      name_en: 'Center Branch (DEV MOCK)',
      address_uz: "Namuna ko'chasi 1-uy, Toshkent (DEV MOCK)",
      address_ru: 'ул. Примерная 1, Ташкент (DEV MOCK)',
      address_en: '1 Sample Street, Tashkent (DEV MOCK)',
      hours: '09:00 - 23:00',
      pickup_available: true,
      delivery_available: true,
    },
    {
      id: 'branch-mock-2',
      name_uz: 'Chilonzor filiali (DEV MOCK)',
      name_ru: 'Филиал Чиланзар (DEV MOCK)',
      name_en: 'Chilonzor Branch (DEV MOCK)',
      address_uz: 'Chilonzor 99-uy, Toshkent (DEV MOCK)',
      address_ru: 'Чиланзар 99, Ташкент (DEV MOCK)',
      address_en: '99 Chilonzor, Tashkent (DEV MOCK)',
      hours: '10:00 - 23:00',
      pickup_available: true,
      delivery_available: true,
    },
  ],
  is_active: true,
  disabled_message: '',
  payment_methods: { cash: true, click: true, payme: true },
  auth: {
    mode: 'telegram_bot_link',
    turnstile_enabled: false,
    turnstile_site_key: '',
  },
  _dev_mock: true,
};

const nonces = new Map();
const sessions = new Map();
const orders = new Map();
const idempotencyOrders = new Map();
let orderSeq = 1;

function sendJson(res, status, data, origin = '*') {
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    'Access-Control-Allow-Origin': origin,
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization, X-Poll-Secret, X-Tracking-Token, Idempotency-Key',
  });
  res.end(JSON.stringify(data));
}

function readBody(req) {
  return new Promise((resolve) => {
    let raw = '';
    req.on('data', (chunk) => {
      raw += chunk;
    });
    req.on('end', () => {
      if (!raw) return resolve({});
      try {
        resolve(JSON.parse(raw));
      } catch {
        resolve(null);
      }
    });
  });
}

function normalizePhone(raw) {
  const digits = String(raw || '').replace(/\D/g, '');
  if (digits.length === 9) return `+998${digits}`;
  if (digits.length === 12 && digits.startsWith('998')) return `+${digits}`;
  return null;
}

function computeMockQuote(body, user) {
  const reqItems = Array.isArray(body.items) ? body.items : [];
  const items = [];
  let subtotal = 0;
  for (const row of reqItems) {
    const found = MENU_ITEMS.find((m) => m.id === row.id);
    if (!found || !found.is_available) {
      return { error: 'Tanlangan taom hozircha mavjud emas (DEV MOCK)' };
    }
    const qty = Math.max(1, Math.min(20, Number(row.qty) || 1));
    items.push({
      id: found.id,
      category_id: found.category_id,
      name_uz: found.name_uz,
      name_ru: found.name_ru,
      name_en: found.name_en,
      price: found.price,
      qty,
      image_url: found.image_url,
      emoji: found.emoji,
    });
    subtotal += found.price * qty;
  }
  if (items.length === 0) {
    return { error: 'Savatcha bo‘sh (DEV MOCK)' };
  }

  const mode = body.fulfillment_mode === 'pickup' ? 'pickup' : 'delivery';
  const deliveryFee = mode === 'pickup' ? 0 : 15000;
  const rawCoupon = String(body.coupon_code || '').trim().toUpperCase();
  let couponDiscount = 0;
  let couponValid = false;
  let couponError = null;
  if (rawCoupon) {
    if (rawCoupon === 'DEMO10') {
      couponValid = true;
      couponDiscount = Math.round(subtotal * 0.1);
    } else {
      couponError = 'DEV MOCK: DEMO10 kodini sinab ko‘ring';
    }
  }

  const pointsAvailable = user ? user.loyalty_points : 0;
  const maxUzs = Math.floor(subtotal * 0.3);
  const maxPts = Math.floor(maxUzs / 10);
  const pointsUsed = body.use_points && user ? Math.min(pointsAvailable, maxPts) : 0;
  const pointsUsedUzs = pointsUsed * 10;
  const total = Math.max(0, subtotal - couponDiscount - pointsUsedUzs) + deliveryFee;

  return {
    _dev_mock: true,
    _notice: 'DEV MOCK QUOTE — NOT REAL BACKEND PRICING',
    items,
    subtotal,
    delivery_fee: deliveryFee,
    fulfillment_mode: mode,
    coupon_code: couponValid ? rawCoupon : null,
    coupon_discount: couponDiscount,
    coupon_valid: couponValid,
    coupon_error: couponError,
    points_available: pointsAvailable,
    points_max_redeemable: maxPts,
    points_used: pointsUsed,
    points_used_uzs: pointsUsedUzs,
    points_earned: Math.floor(subtotal / 1000),
    total,
  };
}

function getBearerUser(req) {
  const auth = String(req.headers.authorization || '');
  if (!auth.startsWith('Bearer ')) return null;
  const token = auth.slice(7).trim();
  return sessions.get(token) || null;
}

function getProgressiveStatus(order) {
  if (order.cancelled) return 'cancelled';
  const elapsedSec = (Date.now() - order.createdAtMs) / 1000;
  if (elapsedSec < 4) return 'new';
  if (elapsedSec < 8) return 'confirmed';
  if (elapsedSec < 12) return 'cooking';
  if (elapsedSec < 16) return 'delivering';
  return 'delivered';
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || '/', `http://${HOST}:${PORT}`);
  const origin = req.headers.origin || '*';

  if (req.method === 'OPTIONS') {
    res.writeHead(204, {
      'Access-Control-Allow-Origin': origin,
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type, Authorization, X-Poll-Secret, X-Tracking-Token, Idempotency-Key',
    });
    res.end();
    return;
  }

  if (req.method === 'GET' && url.pathname === '/health') {
    return sendJson(res, 200, { status: 'ok', _dev_mock: true }, origin);
  }

  if (req.method === 'GET' && url.pathname === '/api/public/config') {
    return sendJson(res, 200, PUBLIC_CONFIG, origin);
  }

  if (req.method === 'GET' && url.pathname === '/api/menu/categories') {
    return sendJson(res, 200, CATEGORIES, origin);
  }

  if (req.method === 'GET' && url.pathname === '/api/menu') {
    return sendJson(res, 200, MENU_ITEMS, origin);
  }

  if (req.method === 'GET' && url.pathname === '/api/promotions') {
    return sendJson(res, 200, PROMOTIONS, origin);
  }

  if (req.method === 'GET' && url.pathname === '/api/payments/methods') {
    return sendJson(res, 200, { ...PUBLIC_CONFIG.payment_methods, _dev_mock: true }, origin);
  }

  if (req.method === 'POST' && url.pathname === '/api/web/auth/start') {
    const body = await readBody(req);
    if (!body) return sendJson(res, 400, { error: 'Invalid JSON' }, origin);
    const phone = normalizePhone(body.phone) || '+998900000000';
    const nonce = crypto.randomBytes(6).toString('hex');
    const pollSecret = crypto.randomBytes(8).toString('hex');
    nonces.set(nonce, {
      nonce,
      pollSecret,
      phone,
      fullName: String(body.customer_name || '').trim() || 'Demo Guest (DEV MOCK)',
      polls: 0,
      createdAt: Date.now(),
      consumed: false,
    });
    return sendJson(res, 200, {
      _dev_mock: true,
      nonce,
      poll_secret: pollSecret,
      bot_url: `https://t.me/foodcity_dev_mock_bot?start=web_${nonce}`,
      expires_in: 300,
    }, origin);
  }

  if (req.method === 'GET' && url.pathname === '/api/web/auth/status') {
    const nonce = url.searchParams.get('nonce') || '';
    const pollSecret = String(req.headers['x-poll-secret'] || '');
    const rec = nonces.get(nonce);
    if (!rec || rec.pollSecret !== pollSecret) {
      return sendJson(res, 404, { status: 'error', error: 'Mock nonce not found' }, origin);
    }
    if (rec.consumed) {
      return sendJson(res, 410, { status: 'consumed', error: 'Mock nonce already consumed' }, origin);
    }
    rec.polls += 1;
    if (rec.polls === 1) {
      return sendJson(res, 200, { status: 'pending', _dev_mock: true }, origin);
    }
    if (rec.polls === 2 && Date.now() - rec.createdAt < 2500) {
      return sendJson(res, 200, { status: 'bot_started', _dev_mock: true }, origin);
    }
    rec.consumed = true;
    const token = `DEV_MOCK_JWT_${crypto.randomBytes(12).toString('hex')}`;
    const user = {
      id: 9990001,
      full_name: rec.fullName,
      phone: rec.phone,
      phone_verified: true,
      loyalty_points: 1500,
      total_orders: 3,
      total_spent: 185000,
      _dev_mock: true,
    };
    sessions.set(token, user);
    return sendJson(res, 200, { status: 'verified', token, user, _dev_mock: true }, origin);
  }

  if (req.method === 'GET' && url.pathname === '/api/web/user/profile') {
    const user = getBearerUser(req);
    if (!user) return sendJson(res, 401, { error: 'Unauthorized (DEV MOCK)' }, origin);
    return sendJson(res, 200, user, origin);
  }

  if (req.method === 'POST' && url.pathname === '/api/web/quote') {
    const body = await readBody(req);
    if (!body) return sendJson(res, 400, { error: 'Invalid JSON' }, origin);
    const user = getBearerUser(req);
    const quote = computeMockQuote(body, user);
    if (quote.error) return sendJson(res, 400, quote, origin);
    return sendJson(res, 200, quote, origin);
  }

  if (req.method === 'POST' && url.pathname === '/api/web/orders') {
    const user = getBearerUser(req);
    if (!user) return sendJson(res, 401, { error: 'Unauthorized (DEV MOCK)' }, origin);
    const body = await readBody(req);
    if (!body) return sendJson(res, 400, { error: 'Invalid JSON' }, origin);

    const idemKey = String(req.headers['idempotency-key'] || '').trim();
    if (idemKey && idempotencyOrders.has(`${user.id}:${idemKey}`)) {
      return sendJson(res, 200, idempotencyOrders.get(`${user.id}:${idemKey}`), origin);
    }

    const quote = computeMockQuote(body, user);
    if (quote.error) return sendJson(res, 400, { error: quote.error }, origin);

    const id = `261201-M${String(orderSeq++).padStart(3, '0')}`;
    const trackingToken = crypto.randomUUID();
    const pMethod = ['cash', 'click', 'payme'].includes(body.payment_method)
      ? body.payment_method
      : 'cash';
    const lang = ['uz', 'ru', 'en'].includes(body.language) ? body.language : 'uz';
    const saved = {
      id,
      userId: user.id,
      tracking_token: trackingToken,
      fulfillment_mode: quote.fulfillment_mode,
      items: quote.items,
      subtotal: quote.subtotal,
      delivery_fee: quote.delivery_fee,
      discount: quote.coupon_discount + quote.points_used_uzs,
      total: quote.total,
      payment_method: pMethod,
      payment_status: 'pending',
      rating: null,
      order_source: 'web',
      delivery_address: quote.fulfillment_mode === 'pickup' ? 'Olib ketish' : String(body.delivery_address || ''),
      customer_name: String(body.customer_name || user.full_name),
      customer_phone: user.phone,
      note: String(body.note || ''),
      created_at: new Date().toISOString(),
      createdAtMs: Date.now(),
      cancelled: false,
    };
    orders.set(id, saved);

    const returnUrl = `${WEB_ORIGIN}/${lang}/orders/${id}?token=${trackingToken}`;
    const paymentUrl =
      pMethod === 'click' || pMethod === 'payme'
        ? `http://${HOST}:${PORT}/mock-pay?order_id=${encodeURIComponent(id)}&provider=${pMethod}&return_url=${encodeURIComponent(returnUrl)}`
        : '';

    const resp = {
      _dev_mock: true,
      success: true,
      order: { id, tracking_token: trackingToken, order_source: 'web', total: quote.total },
      payment_url: paymentUrl,
    };
    if (idemKey) {
      idempotencyOrders.set(`${user.id}:${idemKey}`, resp);
    }
    return sendJson(res, 200, resp, origin);
  }

  // Local mock payment confirmation page (never real Click/Payme)
  if (req.method === 'GET' && url.pathname === '/mock-pay') {
    const orderId = url.searchParams.get('order_id') || '';
    const provider = url.searchParams.get('provider') || 'click';
    const returnUrl = url.searchParams.get('return_url') || `${WEB_ORIGIN}/uz`;
    const order = orders.get(orderId);
    if (order && url.searchParams.get('confirm') === '1') {
      order.payment_status = 'paid';
      res.writeHead(302, { Location: returnUrl });
      res.end();
      return;
    }
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end(`<!doctype html><html><body style="font-family:sans-serif;max-width:460px;margin:60px auto;padding:24px;border:1px solid #ddd;border-radius:16px">
      <p style="color:#F32227;font-weight:800;margin:0">DEV MOCK PAYMENT (${provider.toUpperCase()})</p>
      <h2>Order #${orderId}</h2>
      <p>This is a local development mock simulator. No real payment occurs.</p>
      <a href="/mock-pay?order_id=${encodeURIComponent(orderId)}&provider=${encodeURIComponent(provider)}&confirm=1&return_url=${encodeURIComponent(returnUrl)}"
         style="display:inline-block;padding:12px 20px;background:#00C853;color:#fff;font-weight:700;border-radius:10px;text-decoration:none">
         Simulate Paid & Return
      </a>
    </body></html>`);
    return;
  }

  const orderMatch = url.pathname.match(/^\/api\/web\/orders\/([^/]+)\/(status|payment-status|payment-link|cancel)$/);
  if (orderMatch) {
    const orderId = decodeURIComponent(orderMatch[1]);
    const action = orderMatch[2];
    const order = orders.get(orderId);
    if (!order) return sendJson(res, 404, { error: 'Buyurtma topilmadi (DEV MOCK)' }, origin);

    const user = getBearerUser(req);
    const isOwner = Boolean(user && user.id === order.userId);
    const tok = String(req.headers['x-tracking-token'] || url.searchParams.get('token') || '').trim();
    if (!isOwner && tok !== order.tracking_token) {
      return sendJson(res, tok ? 403 : 401, { error: 'Ruxsat yo‘q (DEV MOCK)' }, origin);
    }

    if (req.method === 'GET' && action === 'status') {
      const status = getProgressiveStatus(order);
      const body = {
        _dev_mock: true,
        id: order.id,
        status,
        fulfillment_mode: order.fulfillment_mode,
        items: order.items,
        subtotal: order.subtotal,
        delivery_fee: order.delivery_fee,
        discount: order.discount,
        total: order.total,
        payment_method: order.payment_method,
        payment_status: order.payment_status,
        rating: order.rating,
        order_source: order.order_source,
        created_at: order.created_at,
      };
      if (isOwner) {
        body.delivery_address = order.delivery_address;
        body.customer_name = order.customer_name;
        body.customer_phone = order.customer_phone;
        body.note = order.note;
      }
      return sendJson(res, 200, body, origin);
    }

    if (req.method === 'GET' && action === 'payment-status') {
      return sendJson(res, 200, {
        _dev_mock: true,
        order_id: order.id,
        payment_method: order.payment_method,
        payment_status: order.payment_status,
        total: order.total,
      }, origin);
    }

    if (req.method === 'GET' && action === 'payment-link') {
      const lang = url.searchParams.get('lang') || 'uz';
      const returnUrl = `${WEB_ORIGIN}/${lang}/orders/${order.id}?token=${order.tracking_token}`;
      return sendJson(res, 200, {
        _dev_mock: true,
        order_id: order.id,
        provider: order.payment_method,
        amount: order.total,
        payment_url: `http://${HOST}:${PORT}/mock-pay?order_id=${encodeURIComponent(order.id)}&provider=${order.payment_method}&return_url=${encodeURIComponent(returnUrl)}`,
      }, origin);
    }

    if (req.method === 'POST' && action === 'cancel') {
      if (getProgressiveStatus(order) !== 'new') {
        return sendJson(res, 409, { error: 'Faqat yangi buyurtmani bekor qilish mumkin (DEV MOCK)' }, origin);
      }
      order.cancelled = true;
      return sendJson(res, 200, { _dev_mock: true, success: true, order_id: order.id, status: 'cancelled' }, origin);
    }
  }

  return sendJson(res, 404, { error: 'Not found in DEV MOCK server' }, origin);
});

server.listen(PORT, HOST, () => {
  console.log(`[DEV MOCK] Food City mock API listening at http://${HOST}:${PORT}`);
});
