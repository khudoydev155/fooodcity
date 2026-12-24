import type { Locale } from './i18n';

export interface CheckoutMessages {
  title: string;
  subtitle: string;
  proceedFromCart: string;
  emptyCartTitle: string;
  emptyCartBody: string;
  emptyCartCta: string;
  storeClosedTitle: string;
  storeClosedFallback: string;
  fulfillmentTitle: string;
  delivery: string;
  pickup: string;
  pickupInfoPrefix: string;
  addressLabel: string;
  addressPlaceholder: string;
  addressMinError: string;
  openMapBtn: string;
  hideMapBtn: string;
  useMyLocationBtn: string;
  geolocatingLabel: string;
  geoUnsupportedError: string;
  geoDeniedError: string;
  zoneBlockedError: string;
  mapHint: string;
  mapAriaLabel: string;
  resolvingAddress: string;
  commentLabel: string;
  commentPlaceholder: string;
  promoLabel: string;
  promoPlaceholder: string;
  applyPromoBtn: string;
  clearPromoBtn: string;
  promoApplied: string;
  unappliedPromoWarning: string;
  minOrderErrorPrefix: string;
  pendingOrderTitle: string;
  pendingOrderBody: string;
  pendingOrderBtn: string;
  dismissBtn: string;
  loyaltyTitle: string;
  loyaltySubtitle: string;
  loyaltyAvailablePrefix: string;
  loyaltyLoginHint: string;
  paymentTitle: string;
  paymentMethods: {
    cash: string;
    cashSub: string;
    cashRestrictedSub: string;
    cashRestrictedBanner: string;
    click: string;
    clickSub: string;
    payme: string;
    paymeSub: string;
  };
  summaryTitle: string;
  quotingLabel: string;
  subtotalLabel: string;
  deliveryFeeLabel: string;
  promoDiscountLabel: string;
  loyaltyDiscountLabel: string;
  earnedPointsLabel: string;
  totalLabel: string;
  placeOrderBtn: string;
  placingOrderBtn: string;
  verifyRequiredHint: string;
  conflictTitle: string;
  genericOrderError: string;
  auth: {
    title: string;
    subtitle: string;
    phoneLabel: string;
    phoneError: string;
    nameLabel: string;
    namePlaceholder: string;
    turnstilePrompt: string;
    startBtn: string;
    retryBtn: string;
    botLinkBtn: string;
    cancelBtn: string;
    qrHint: string;
    mobileLinkHint: string;
    waitingStatus: string;
    botStartedStatus: string;
    expiredError: string;
    cancelledNotice: string;
    startError: string;
    verifiedBadge: string;
    switchAccount: string;
  };
  tracking: {
    title: string;
    subtitle: string;
    loading: string;
    notFoundTitle: string;
    notFoundBody: string;
    refreshBtn: string;
    pausedHint: string;
    fulfillmentLabel: string;
    fulfillmentDelivery: string;
    fulfillmentPickup: string;
    paymentMethodLabel: string;
    paymentStatusLabel: string;
    payNowBtn: string;
    cancelOrderBtn: string;
    cancelConfirmBtn: string;
    keepOrderBtn: string;
    cancellingBtn: string;
    itemsTitle: string;
    subtotalLabel: string;
    deliveryFeeLabel: string;
    discountLabel: string;
    totalLabel: string;
    addressLabel: string;
    phoneLabel: string;
    noteLabel: string;
    tokenPrivacyNotice: string;
    backToMenu: string;
    stages: {
      new: string;
      confirmed: string;
      cooking: string;
      delivering: string;
      delivered: string;
      cancelled: string;
    };
    paymentStates: {
      pending: string;
      paid: string;
      rejected: string;
      failed: string;
      cancelled: string;
    };
    pollWarning: string;
    rateTitle: string;
    rateThanks: string;
    rateError: string;
  };
  ordersHistory: {
    title: string;
    subtitle: string;
    loading: string;
    authHint: string;
    emptyTitle: string;
    emptyBody: string;
    emptyCta: string;
    viewOrderBtn: string;
    error: string;
  };
}

export const CHECKOUT_DICTIONARY: Record<Locale, CheckoutMessages> = {
  uz: {
    title: 'Buyurtmani rasmiylashtirish',
    subtitle: "Yetkazib berish turini tanlang, telefonni tasdiqlang va yakuniy hisobni tekshiring.",
    proceedFromCart: 'Rasmiylashtirishga o‘tish',
    emptyCartTitle: 'Savatchangiz bo‘sh',
    emptyCartBody: "Buyurtma berish uchun avval menyudan taom qo'shing.",
    emptyCartCta: 'Menyuga o‘tish',
    storeClosedTitle: 'Hozircha buyurtmalar qabul qilinmayapti',
    storeClosedFallback: "Do'kon vaqtincha yopiq. Iltimos, birozdan so'ng qayta urinib ko'ring.",
    fulfillmentTitle: 'Qabul qilish usuli',
    delivery: 'Yetkazib berish',
    pickup: 'Olib ketish',
    pickupInfoPrefix: 'Filialdan olib ketish',
    addressLabel: 'Yetkazib berish manzili',
    addressPlaceholder: "Ko'cha, uy raqami, mo'ljal...",
    addressMinError: "Manzilni kamida 6 ta belgi bilan aniq kiriting.",
    openMapBtn: 'Xaritadan belgilash',
    hideMapBtn: 'Xaritani yopish',
    useMyLocationBtn: 'Mening joylashuvim',
    geolocatingLabel: 'Aniqlanmoqda...',
    geoUnsupportedError: "Brauzer geolokatsiyani qo'llab-quvvatlamaydi.",
    geoDeniedError: "Joylashuvga ruxsat berilmadi. Manzilni qo'lda kiriting.",
    zoneBlockedError: "Ushbu hududga hozircha yetkazib berish mavjud emas.",
    mapHint: 'Xaritaga bosing yoki belgini suring',
    mapAriaLabel: 'Yetkazib berish manzili xaritasi',
    resolvingAddress: 'Manzil aniqlanmoqda...',
    commentLabel: 'Buyurtma izohi (ixtiyoriy)',
    commentPlaceholder: 'Kuryer yoki oshxona uchun qo‘shimcha izoh...',
    promoLabel: 'Promokod',
    promoPlaceholder: 'PROMO2026',
    applyPromoBtn: "Qo'llash",
    clearPromoBtn: 'Tozalash',
    promoApplied: 'Promokod qo‘llandi',
    unappliedPromoWarning: 'Promokodni qo‘llash uchun "Qo\'llash" tugmasini bosing.',
    minOrderErrorPrefix: 'Minimal buyurtma summasi',
    pendingOrderTitle: 'Tugallanmagan onlayn to‘lovli buyurtmangiz bor',
    pendingOrderBody: 'Oldingi buyurtmangiz holatini kuzating yoki to‘lovni yakunlang.',
    pendingOrderBtn: 'Buyurtmaga qaytish',
    dismissBtn: 'Yopish',
    loyaltyTitle: 'Bonus ballardan foydalanish',
    loyaltySubtitle: 'Server jami summaning 30% igacha chegirma hisoblaydi',
    loyaltyAvailablePrefix: 'Sizda mavjud',
    loyaltyLoginHint: 'Ballarni ishlatish uchun telefonni tasdiqlang',
    paymentTitle: 'To‘lov usuli',
    paymentMethods: {
      cash: 'Naqd pul',
      cashSub: 'Qabul qilinganda to‘lov',
      cashRestrictedSub: 'Vaqtincha yopiq',
      cashRestrictedBanner:
        'Avvalgi naqd to‘lovli buyurtma bekor qilingani sababli naqd to‘lov cheklangan. Click yoki Payme orqali to‘lang.',
      click: 'Click',
      clickSub: 'Tezkor onlayn to‘lov',
      payme: 'Payme',
      paymeSub: 'Tezkor onlayn to‘lov',
    },
    summaryTitle: 'Buyurtma hisobi (server)',
    quotingLabel: 'Narx hisoblanmoqda...',
    subtotalLabel: 'Mahsulotlar',
    deliveryFeeLabel: 'Yetkazib berish',
    promoDiscountLabel: 'Promokod chegirmasi',
    loyaltyDiscountLabel: 'Bonus ballar',
    earnedPointsLabel: "Yig'iladigan ball",
    totalLabel: 'Yakuniy summa',
    placeOrderBtn: 'Buyurtma berish',
    placingOrderBtn: 'Yuborilmoqda...',
    verifyRequiredHint: 'Buyurtma berish uchun avval telefon raqamingizni tasdiqlang.',
    conflictTitle: "Savatchadagi ayrim taomlar narxi yoki mavjudligi o'zgardi. Iltimos, qayta tekshiring.",
    genericOrderError: "Buyurtmani yuborib bo'lmadi. Qayta urinib ko'ring.",
    auth: {
      title: 'Telefon raqamini Telegram orqali tasdiqlash',
      subtitle:
        "Raqamingizni kiriting, Telegram botni oching va kontakt ulashish tugmasini bosing.",
      phoneLabel: 'Telefon raqami',
      phoneError: "Amaldagi O'zbekiston raqamini kiriting (+998 XX XXX XX XX).",
      nameLabel: 'Ismingiz',
      namePlaceholder: 'Ismingiz (ixtiyoriy)',
      turnstilePrompt: 'Iltimos, xavfsizlik tekshiruvini yakunlang.',
      startBtn: 'Telegram orqali tasdiqlash',
      retryBtn: 'Qaytadan urinish',
      botLinkBtn: 'Telegram botni ochish',
      cancelBtn: 'Bekor qilish',
      qrHint: 'Telefoningizda QR kodni skanerlang yoki havolani oching',
      mobileLinkHint: 'Telegram botni oching va kontaktingizni ulashing',
      waitingStatus: 'Telegram tasdig‘i kutilmoqda...',
      botStartedStatus: 'Bot ochildi — iltimos kontaktingizni ulashing...',
      expiredError: 'Tasdiqlash kodi muddati tugadi. Qaytadan boshlang.',
      cancelledNotice: 'Tasdiqlash bekor qilindi.',
      startError: "Tasdiqlashni boshlab bo'lmadi. Keyinroq urinib ko'ring.",
      verifiedBadge: 'Telefon tasdiqlangan',
      switchAccount: 'Boshqa raqam',
    },
    tracking: {
      title: 'Buyurtma holati',
      subtitle: 'Buyurtma bosqichlari avtomatik yangilanib boradi.',
      loading: "Buyurtma ma'lumotlari yuklanmoqda...",
      notFoundTitle: 'Buyurtma topilmadi yoki ruxsat yo‘q',
      notFoundBody:
        "Havoladagi kuzatuv tokenini tekshiring yoki buyurtma berilgan raqam bilan kiring.",
      refreshBtn: 'Yangilash',
      pausedHint: 'Sahifa yashirilganda yangilanish pauza qilinadi',
      fulfillmentLabel: 'Yetkazish turi',
      fulfillmentDelivery: 'Kuryer orqali yetkazish',
      fulfillmentPickup: 'Olib ketish',
      paymentMethodLabel: 'To‘lov usuli',
      paymentStatusLabel: 'To‘lov holati',
      payNowBtn: 'Hozir to‘lash',
      cancelOrderBtn: 'Buyurtmani bekor qilish',
      cancelConfirmBtn: 'Ha, bekor qilish',
      keepOrderBtn: 'Qoldirish',
      cancellingBtn: 'Bekor qilinmoqda...',
      itemsTitle: 'Buyurtma tarkibi',
      subtotalLabel: 'Mahsulotlar',
      deliveryFeeLabel: 'Yetkazib berish',
      discountLabel: 'Chegirma',
      totalLabel: 'Jami',
      addressLabel: 'Manzil',
      phoneLabel: 'Telefon',
      noteLabel: 'Izoh',
      tokenPrivacyNotice:
        "Maxfiylik uchun faqat kuzatuv havolasi orqali shaxsiy ma'lumotlar (manzil va telefon) ko'rsatilmaydi.",
      backToMenu: 'Menyuga qaytish',
      stages: {
        new: 'Qabul qilindi',
        confirmed: 'Tasdiqlandi',
        cooking: 'Tayyorlanmoqda',
        delivering: "Kuryer yo'lda",
        delivered: 'Yetkazildi',
        cancelled: 'Bekor qilindi',
      },
      paymentStates: {
        pending: 'Kutilmoqda',
        paid: "To'langan",
        rejected: 'Rad etilgan',
        failed: "To'lov xatosi",
        cancelled: 'Bekor qilingan',
      },
      pollWarning: 'Ulanish sekin — oxirgi saqlangan buyurtma holati ko‘rsatilmoqda.',
      rateTitle: 'Buyurtmani baholang',
      rateThanks: 'Bahoyingiz uchun rahmat!',
      rateError: 'Bahoni saqlab bo‘lmadi, qayta urinib ko‘ring.',
    },
    ordersHistory: {
      title: 'Buyurtmalarim',
      subtitle: 'Veb-sayt va Telegram orqali berilgan buyurtmalar tarixi.',
      loading: 'Buyurtmalar yuklanmoqda...',
      authHint: 'Buyurtmalar tarixini ko‘rish uchun telefon raqamingizni Telegram orqali tasdiqlang.',
      emptyTitle: 'Hali buyurtmalar yo‘q',
      emptyBody: 'Birinchi mazali buyurtmangizni menyudan tanlang.',
      emptyCta: 'Menyuni ochish',
      viewOrderBtn: 'Holatni ko‘rish',
      error: 'Buyurtmalar ro‘yxatini yuklab bo‘lmadi.',
    },
  },
  ru: {
    title: 'Оформление заказа',
    subtitle: 'Выберите доставку или самовывоз, подтвердите телефон и проверьте расчёт.',
    proceedFromCart: 'Перейти к оформлению',
    emptyCartTitle: 'Корзина пуста',
    emptyCartBody: 'Добавьте блюда из меню перед переходом к оформлению заказа.',
    emptyCartCta: 'Открыть меню',
    storeClosedTitle: 'Приём заказов временно приостановлен',
    storeClosedFallback: 'Заведение сейчас закрыто. Пожалуйста, попробуйте позже.',
    fulfillmentTitle: 'Способ получения',
    delivery: 'Доставка',
    pickup: 'Самовывоз',
    pickupInfoPrefix: 'Самовывоз из филиала',
    addressLabel: 'Адрес доставки',
    addressPlaceholder: 'Улица, дом, квартира, ориентир...',
    addressMinError: 'Укажите точный адрес (минимум 6 символов).',
    openMapBtn: 'Выбрать на карте',
    hideMapBtn: 'Скрыть карту',
    useMyLocationBtn: 'Моё местоположение',
    geolocatingLabel: 'Определение...',
    geoUnsupportedError: 'Геолокация не поддерживается вашим браузером.',
    geoDeniedError: 'Доступ к геолокации отклонён. Введите адрес вручную.',
    zoneBlockedError: 'Доставка по этому адресу пока недоступна.',
    mapHint: 'Нажмите на карту или перетащите метку',
    mapAriaLabel: 'Карта выбора адреса доставки',
    resolvingAddress: 'Определяем адрес...',
    commentLabel: 'Комментарий к заказу (необязательно)',
    commentPlaceholder: 'Пожелания для кухни или курьера...',
    promoLabel: 'Промокод',
    promoPlaceholder: 'PROMO2026',
    applyPromoBtn: 'Применить',
    clearPromoBtn: 'Сбросить',
    promoApplied: 'Промокод применён',
    unappliedPromoWarning: 'Нажмите «Применить», чтобы активировать введённый промокод.',
    minOrderErrorPrefix: 'Минимальная сумма заказа',
    pendingOrderTitle: 'Есть незавершённый онлайн-заказ',
    pendingOrderBody: 'Вы можете вернуться к оплате или отслеживанию предыдущего заказа.',
    pendingOrderBtn: 'Перейти к заказу',
    dismissBtn: 'Скрыть',
    loyaltyTitle: 'Списать бонусные баллы',
    loyaltySubtitle: 'Сервер автоматически применит скидку до 30% от суммы блюд',
    loyaltyAvailablePrefix: 'Доступно баллов',
    loyaltyLoginHint: 'Подтвердите телефон для использования баллов',
    paymentTitle: 'Способ оплаты',
    paymentMethods: {
      cash: 'Наличные',
      cashSub: 'Оплата при получении',
      cashRestrictedSub: 'Временно отключено',
      cashRestrictedBanner:
        'Оплата наличными ограничена из-за отмены предыдущего наличного заказа. Пожалуйста, выберите Click или Payme.',
      click: 'Click',
      clickSub: 'Онлайн-оплата',
      payme: 'Payme',
      paymeSub: 'Онлайн-оплата',
    },
    summaryTitle: 'Расчёт заказа (сервер)',
    quotingLabel: 'Обновляем расчёт...',
    subtotalLabel: 'Блюда',
    deliveryFeeLabel: 'Доставка',
    promoDiscountLabel: 'Скидка по промокоду',
    loyaltyDiscountLabel: 'Бонусные баллы',
    earnedPointsLabel: 'Будет начислено баллов',
    totalLabel: 'Итого к оплате',
    placeOrderBtn: 'Оформить заказ',
    placingOrderBtn: 'Отправка заказа...',
    verifyRequiredHint: 'Сначала подтвердите ваш номер телефона через Telegram.',
    conflictTitle: 'Цены или наличие блюд в корзине изменились. Проверьте обновлённый список.',
    genericOrderError: 'Не удалось оформить заказ. Попробуйте ещё раз.',
    auth: {
      title: 'Подтверждение номера через Telegram',
      subtitle: 'Введите номер телефона, перейдите в бота и нажмите кнопку отправки контакта.',
      phoneLabel: 'Номер телефона',
      phoneError: 'Введите корректный номер Узбекистана (+998 XX XXX XX XX).',
      nameLabel: 'Ваше имя',
      namePlaceholder: 'Имя (необязательно)',
      turnstilePrompt: 'Пройдите проверку безопасности.',
      startBtn: 'Подтвердить через Telegram',
      retryBtn: 'Повторить попытку',
      botLinkBtn: 'Открыть Telegram-бот',
      cancelBtn: 'Отмена',
      qrHint: 'Отсканируйте QR-код на телефоне или откройте ссылку',
      mobileLinkHint: 'Откройте Telegram-бот и отправьте ваш контакт',
      waitingStatus: 'Ожидаем подтверждение в Telegram...',
      botStartedStatus: 'Бот открыт — отправьте ваш контакт...',
      expiredError: 'Время подтверждения истекло. Запросите новую ссылку.',
      cancelledNotice: 'Подтверждение отменено.',
      startError: 'Не удалось запустить подтверждение. Попробуйте позже.',
      verifiedBadge: 'Телефон подтверждён',
      switchAccount: 'Сменить номер',
    },
    tracking: {
      title: 'Отслеживание заказа',
      subtitle: 'Статус обновляется автоматически.',
      loading: 'Загружаем статус заказа...',
      notFoundTitle: 'Заказ не найден или доступ запрещён',
      notFoundBody: 'Проверьте токен в ссылке отслеживания или авторизуйтесь с тем же номером.',
      refreshBtn: 'Обновить',
      pausedHint: 'Автообновление на паузе, пока вкладка скрыта',
      fulfillmentLabel: 'Получение',
      fulfillmentDelivery: 'Доставка курьером',
      fulfillmentPickup: 'Самовывоз',
      paymentMethodLabel: 'Способ оплаты',
      paymentStatusLabel: 'Статус оплаты',
      payNowBtn: 'Оплатить онлайн',
      cancelOrderBtn: 'Отменить заказ',
      cancelConfirmBtn: 'Да, отменить',
      keepOrderBtn: 'Оставить',
      cancellingBtn: 'Отмена...',
      itemsTitle: 'Состав заказа',
      subtotalLabel: 'Блюда',
      deliveryFeeLabel: 'Доставка',
      discountLabel: 'Скидка',
      totalLabel: 'Итого',
      addressLabel: 'Адрес',
      phoneLabel: 'Телефон',
      noteLabel: 'Комментарий',
      tokenPrivacyNotice:
        'Для защиты данных при доступе по токену личные данные (адрес и телефон) скрыты.',
      backToMenu: 'Вернуться в меню',
      stages: {
        new: 'Принят',
        confirmed: 'Подтверждён',
        cooking: 'Готовится',
        delivering: 'В пути',
        delivered: 'Доставлен',
        cancelled: 'Отменён',
      },
      paymentStates: {
        pending: 'Ожидает оплаты',
        paid: 'Оплачен',
        rejected: 'Отклонён',
        failed: 'Ошибка оплаты',
        cancelled: 'Отменён',
      },
      pollWarning: 'Проблемы со связью — показан последний сохранённый статус заказа.',
      rateTitle: 'Оцените заказ',
      rateThanks: 'Спасибо за вашу оценку!',
      rateError: 'Не удалось сохранить оценку. Попробуйте снова.',
    },
    ordersHistory: {
      title: 'Мои заказы',
      subtitle: 'История ваших заказов через сайт и Telegram.',
      loading: 'Загружаем заказы...',
      authHint: 'Подтвердите номер телефона через Telegram, чтобы увидеть историю заказов.',
      emptyTitle: 'Заказов пока нет',
      emptyBody: 'Выберите блюда из меню и оформите первый заказ.',
      emptyCta: 'Открыть меню',
      viewOrderBtn: 'Подробнее',
      error: 'Не удалось загрузить историю заказов.',
    },
  },
  en: {
    title: 'Checkout',
    subtitle: 'Choose delivery or pickup, verify your phone via Telegram, and review server totals.',
    proceedFromCart: 'Proceed to checkout',
    emptyCartTitle: 'Your cart is empty',
    emptyCartBody: 'Add dishes from the menu before checking out.',
    emptyCartCta: 'Browse menu',
    storeClosedTitle: 'Store is currently closed',
    storeClosedFallback: 'Ordering is temporarily paused. Please try again later.',
    fulfillmentTitle: 'Fulfillment',
    delivery: 'Delivery',
    pickup: 'Pickup',
    pickupInfoPrefix: 'Branch pickup',
    addressLabel: 'Delivery address',
    addressPlaceholder: 'Street, building, apartment, landmark...',
    addressMinError: 'Please enter a full delivery address (at least 6 characters).',
    openMapBtn: 'Pick on map',
    hideMapBtn: 'Hide map',
    useMyLocationBtn: 'Use my location',
    geolocatingLabel: 'Locating...',
    geoUnsupportedError: 'Geolocation is not supported in your browser.',
    geoDeniedError: 'Location permission denied. Please enter your address manually.',
    zoneBlockedError: 'Delivery is not available in this area.',
    mapHint: 'Tap the map or drag the pin',
    mapAriaLabel: 'Delivery address map',
    resolvingAddress: 'Looking up address...',
    commentLabel: 'Order note (optional)',
    commentPlaceholder: 'Delivery notes or kitchen instructions...',
    promoLabel: 'Promo code',
    promoPlaceholder: 'PROMO2026',
    applyPromoBtn: 'Apply',
    clearPromoBtn: 'Clear',
    promoApplied: 'Promo code applied',
    unappliedPromoWarning: 'Press Apply to activate the entered promo code.',
    minOrderErrorPrefix: 'Minimum order total',
    pendingOrderTitle: 'You have a pending online order',
    pendingOrderBody: 'Return to your previous order to complete payment or track status.',
    pendingOrderBtn: 'Open pending order',
    dismissBtn: 'Dismiss',
    loyaltyTitle: 'Use loyalty points',
    loyaltySubtitle: 'Server applies up to 30% of subtotal automatically',
    loyaltyAvailablePrefix: 'Available balance',
    loyaltyLoginHint: 'Verify your phone to redeem loyalty points',
    paymentTitle: 'Payment method',
    paymentMethods: {
      cash: 'Cash',
      cashSub: 'Pay on delivery or pickup',
      cashRestrictedSub: 'Temporarily disabled',
      cashRestrictedBanner:
        'Cash payment is restricted because a previous cash order was cancelled. Please pay via Click or Payme.',
      click: 'Click',
      clickSub: 'Fast online payment',
      payme: 'Payme',
      paymeSub: 'Fast online payment',
    },
    summaryTitle: 'Server Quote',
    quotingLabel: 'Calculating quote...',
    subtotalLabel: 'Items',
    deliveryFeeLabel: 'Delivery',
    promoDiscountLabel: 'Promo discount',
    loyaltyDiscountLabel: 'Loyalty discount',
    earnedPointsLabel: 'Points you will earn',
    totalLabel: 'Total',
    placeOrderBtn: 'Place order',
    placingOrderBtn: 'Submitting...',
    verifyRequiredHint: 'Please verify your phone via Telegram to place this order.',
    conflictTitle: 'Menu prices or availability changed. Please review your updated cart.',
    genericOrderError: 'Could not place order. Please retry.',
    auth: {
      title: 'Verify your phone via Telegram',
      subtitle: 'Enter your phone number, open the Telegram bot, and press Share Contact.',
      phoneLabel: 'Phone number',
      phoneError: 'Enter a valid Uzbekistan phone number (+998 XX XXX XX XX).',
      nameLabel: 'Your name',
      namePlaceholder: 'Name (optional)',
      turnstilePrompt: 'Please complete the security check.',
      startBtn: 'Verify via Telegram',
      retryBtn: 'Try again',
      botLinkBtn: 'Open Telegram Bot',
      cancelBtn: 'Cancel',
      qrHint: 'Scan this QR code on your phone or click the link',
      mobileLinkHint: 'Open the Telegram bot below and share your contact',
      waitingStatus: 'Waiting for Telegram confirmation...',
      botStartedStatus: 'Bot opened — please press Share Contact...',
      expiredError: 'Verification link expired. Please start again.',
      cancelledNotice: 'Verification cancelled.',
      startError: 'Could not start verification. Please try again.',
      verifiedBadge: 'Phone verified',
      switchAccount: 'Switch account',
    },
    tracking: {
      title: 'Order Tracking',
      subtitle: 'Live status refreshes automatically.',
      loading: 'Loading order status...',
      notFoundTitle: 'Order not found or access denied',
      notFoundBody: 'Check your tracking token or verify with the phone used to place this order.',
      refreshBtn: 'Refresh',
      pausedHint: 'Polling pauses while this tab is hidden',
      fulfillmentLabel: 'Fulfillment',
      fulfillmentDelivery: 'Courier delivery',
      fulfillmentPickup: 'Pickup',
      paymentMethodLabel: 'Payment method',
      paymentStatusLabel: 'Payment status',
      payNowBtn: 'Pay online now',
      cancelOrderBtn: 'Cancel order',
      cancelConfirmBtn: 'Yes, cancel order',
      keepOrderBtn: 'Keep order',
      cancellingBtn: 'Cancelling...',
      itemsTitle: 'Order items',
      subtotalLabel: 'Subtotal',
      deliveryFeeLabel: 'Delivery fee',
      discountLabel: 'Discount',
      totalLabel: 'Total',
      addressLabel: 'Address',
      phoneLabel: 'Phone',
      noteLabel: 'Note',
      tokenPrivacyNotice:
        'For privacy, token-only links hide personal details (address and phone number).',
      backToMenu: 'Back to menu',
      stages: {
        new: 'Received',
        confirmed: 'Confirmed',
        cooking: 'Preparing',
        delivering: 'On the way',
        delivered: 'Delivered',
        cancelled: 'Cancelled',
      },
      paymentStates: {
        pending: 'Pending',
        paid: 'Paid',
        rejected: 'Rejected',
        failed: 'Failed',
        cancelled: 'Cancelled',
      },
      pollWarning: 'Connection issue — showing last cached order status.',
      rateTitle: 'Rate your order',
      rateThanks: 'Thank you for rating!',
      rateError: 'Could not save rating, please try again.',
    },
    ordersHistory: {
      title: 'My Orders',
      subtitle: 'Your recent web and Telegram orders.',
      loading: 'Loading your orders...',
      authHint: 'Verify your phone via Telegram to view your order history.',
      emptyTitle: 'No orders yet',
      emptyBody: 'Explore the menu and place your first order.',
      emptyCta: 'Browse menu',
      viewOrderBtn: 'Track order',
      error: 'Could not load your orders.',
    },
  },
};

export function getCheckoutMessages(locale: Locale): CheckoutMessages {
  return CHECKOUT_DICTIONARY[locale] ?? CHECKOUT_DICTIONARY.uz;
}
