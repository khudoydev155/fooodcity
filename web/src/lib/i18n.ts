export const BRAND_NAME = 'GUSTO';

export function resolveBrandName(siteName?: string | null): string {
  const trimmed = (siteName || '').trim();
  if (!trimmed || /^f+o+d\s*city$/i.test(trimmed)) {
    return BRAND_NAME;
  }
  return trimmed;
}

export const SUPPORTED_LOCALES = ['uz', 'ru', 'en'] as const;
export type Locale = (typeof SUPPORTED_LOCALES)[number];
export const DEFAULT_LOCALE: Locale = 'uz';

export function isLocale(value: string): value is Locale {
  return SUPPORTED_LOCALES.includes(value as Locale);
}

export interface I18nMessages {
  localeName: string;
  localeShort: string;
  brandTagline: string;
  nav: {
    home: string;
    menu: string;
    cart: string;
    orders: string;
    promos: string;
    branches: string;
    about: string;
    contacts: string;
  };
  header: {
    skipToContent: string;
    cartLabel: string;
    languageLabel: string;
    darkTheme: string;
    lightTheme: string;
    menuToggle: string;
  };
  home: {
    heroBadge: string;
    heroTitle: string;
    heroSubtitle: string;
    orderNow: string;
    browseMenu: string;
    deliveryFrom: string;
    pickupReady: string;
    promosTitle: string;
    promosSubtitle: string;
    categoriesTitle: string;
    allDishes: string;
    popularTitle: string;
    popularSubtitle: string;
    viewFullMenu: string;
    catalogUnavailable: string;
    howToTitle: string;
    howToSubtitle: string;
    steps: Array<{
      number: string;
      title: string;
      description: string;
    }>;
    branchesTitle: string;
    branchesSubtitle: string;
    telegramTitle: string;
    telegramSubtitle: string;
    pickupLabel: string;
    hoursLabel: string;
  };
  pages: {
    promosTitle: string;
    promosSubtitle: string;
    promosEmpty: string;
    browseMenu: string;
    branchesTitle: string;
    branchesSubtitle: string;
    branchesEmpty: string;
    mapTitle: string;
    openMap: string;
    mapUnavailable: string;
    pickup: string;
    delivery: string;
    openNow: string;
    closedNow: string;
    aboutTitle: string;
    aboutIntro: string;
    aboutMenuTitle: string;
    aboutMenuBody: string;
    aboutOrderingTitle: string;
    aboutOrderingBody: string;
    contactsTitle: string;
    contactsSubtitle: string;
    phone: string;
    telegram: string;
    instagram: string;
    hours: string;
    payments: string;
    contactsUnavailable: string;
  };
  menu: {
    title: string;
    subtitle: string;
    searchPlaceholder: string;
    searchClear: string;
    allCategories: string;
    dishesCount: string;
    noResultsTitle: string;
    noResultsHint: string;
    resetFilters: string;
    catalogEmptyTitle: string;
    catalogEmptyHint: string;
    unavailable: string;
    addToCart: string;
    inCart: string;
    addMore: string;
    closeModal: string;
    quantity: string;
    freshPrepared: string;
  };
  cart: {
    title: string;
    subtitle: string;
    emptyTitle: string;
    emptyBody: string;
    emptyCta: string;
    itemsInCart: string;
    syncChecking: string;
    syncError: string;
    syncNoticeTitle: string;
    unavailableRemovedNotice: string;
    priceUpdatedNotice: string;
    unavailableTag: string;
    priceChangedTag: string;
    remove: string;
    clearAll: string;
    subtotalLabel: string;
    deliveryFeeLabel: string;
    estimatedTotalLabel: string;
    serverQuoteHint: string;
    loyaltyHintPrefix: string;
    checkoutBannerTitle: string;
    checkoutBannerBody: string;
    orderInTelegram: string;
    continueShopping: string;
    acceptedPayments: string;
  };
  footer: {
    description: string;
    contactsTitle: string;
    hoursTitle: string;
    branchesTitle: string;
    telegramBotCta: string;
    paymentsTitle: string;
    cashLabel: string;
    rights: string;
  };
  meta: {
    homeTitle: string;
    homeDescription: string;
    menuTitle: string;
    menuDescription: string;
    cartTitle: string;
    cartDescription: string;
    promosTitle: string;
    promosDescription: string;
    branchesTitle: string;
    branchesDescription: string;
    aboutTitle: string;
    aboutDescription: string;
    contactsTitle: string;
    contactsDescription: string;
  };
}

export const DICTIONARY: Record<Locale, I18nMessages> = {
  uz: {
    localeName: "O'zbekcha",
    localeShort: 'UZ',
    brandTagline: "BY EGO • Issiq va mazali street food",
    nav: {
      home: 'Bosh sahifa',
      menu: 'Menyu',
      cart: 'Savatcha',
      orders: 'Buyurtmalar',
      promos: 'Aksiyalar',
      branches: 'Filiallar',
      about: 'Biz haqimizda',
      contacts: 'Aloqa',
    },
    header: {
      skipToContent: "Asosiy kontentga o'tish",
      cartLabel: 'Savatcha',
      languageLabel: 'Tilni tanlash',
      darkTheme: 'Tungi rejim',
      lightTheme: 'Kunduzgi rejim',
      menuToggle: 'Navigatsiya',
    },
    home: {
      heroBadge: 'Tezkor yetkazib berish',
      heroTitle: 'Issiq taom. Tez buyurtma.',
      heroSubtitle:
        "GUSTO menyusidan taom tanlang va buyurtmani onlayn rasmiylashtiring.",
      orderNow: "Menyuni ko'rish",
      browseMenu: "Savatchaga o'tish",
      deliveryFrom: 'Yetkazib berish',
      pickupReady: 'Filialdan olib ketish',
      promosTitle: 'Aksiyalar va takliflar',
      promosSubtitle: "Bugungi maxsus chegirmalar va yangi taomlar",
      categoriesTitle: "Bo'limlar bo'yicha tanlang",
      allDishes: 'Barcha taomlar',
      popularTitle: 'Eng mashhur taomlar',
      popularSubtitle: "Mijozlar eng ko'p tanlayotgan issiq taomlar",
      viewFullMenu: "To'liq menyu",
      catalogUnavailable: "Menyu ma'lumotlari vaqtincha yuklanmadi. Birozdan so'ng qayta urinib ko'ring.",
      howToTitle: 'Qanday buyurtma beriladi?',
      howToSubtitle: 'Uch oddiy qadamda mazali tushlik yoki kechki ovqat',
      steps: [
        {
          number: '01',
          title: 'Taomlarni tanlang',
          description: "Menyudan lavash, doner, burger, pide va ichimliklarni savatchaga qo'shing.",
        },
        {
          number: '02',
          title: 'Tasdiqlang va manzil kiriting',
          description: "Yetkazib berish yoki olib ketishni tanlab telefon raqamingizni tasdiqlang.",
        },
        {
          number: '03',
          title: 'Issiq holda qabul qiling',
          description: "Buyurtma tayyor bo'lgach kuryerimiz tezda manzilingizga yetkazadi.",
        },
      ],
      branchesTitle: 'Filiallar va yetkazib berish',
      branchesSubtitle: 'Qulay olib ketish nuqtalari va ish vaqti',
      telegramTitle: 'Telegram orqali buyurtma bering',
      telegramSubtitle: 'Menyuni botda oching va buyurtmangizni o‘sha yerda yuboring.',
      pickupLabel: 'Olib ketish mavjud',
      hoursLabel: 'Ish vaqti',
    },
    pages: {
      promosTitle: 'Aksiyalar va takliflar',
      promosSubtitle: 'Amaldagi takliflarni ko‘ring va taomlarni menyudan tanlang.',
      promosEmpty: 'Hozircha faol aksiya yo‘q.',
      browseMenu: "Menyuni ko'rish",
      branchesTitle: 'Filiallar',
      branchesSubtitle: 'Filiallar, ish vaqti va olib ketish imkoniyatlari.',
      branchesEmpty: 'Hozircha filial ma’lumotlari mavjud emas.',
      mapTitle: 'Xaritada ko‘rish',
      openMap: 'Xaritada ochish',
      mapUnavailable: 'Filial koordinatalari hozircha mavjud emas.',
      pickup: 'Olib ketish',
      delivery: 'Yetkazib berish',
      openNow: 'Hozir ochiq',
      closedNow: 'Hozir yopiq',
      aboutTitle: 'GUSTO haqida',
      aboutIntro:
        'GUSTO onlayn buyurtma sahifasida amaldagi menyu, narxlar, filiallar va aloqa ma’lumotlari bitta joyda.',
      aboutMenuTitle: 'Menyu va narxlar',
      aboutMenuBody:
        'Taomlar, bo‘limlar va narxlar menyu xizmatidan olinadi va Telegram Mini App bilan bir xil manbaga tayanadi.',
      aboutOrderingTitle: 'Buyurtma berish',
      aboutOrderingBody:
        'Menyudan taom tanlang, savatchaga qo‘shing va mavjud buyurtma bosqichlarini davom ettiring.',
      contactsTitle: 'Bog‘lanish',
      contactsSubtitle: 'Telefon, Telegram, ijtimoiy tarmoq va filial ma’lumotlari.',
      phone: 'Telefon',
      telegram: 'Telegram',
      instagram: 'Instagram',
      hours: 'Ish vaqti',
      payments: 'To‘lov usullari',
      contactsUnavailable: 'Aloqa ma’lumotlari hozircha mavjud emas.',
    },
    menu: {
      title: 'Menyu',
      subtitle: "Menyu: taomlarni tanlang va onlayn buyurtma bering.",
      searchPlaceholder: 'Taom nomi yoki tarkibi bo‘yicha qidirish...',
      searchClear: 'Qidiruvni tozalash',
      allCategories: 'Hammasi',
      dishesCount: 'ta taom',
      noResultsTitle: 'Hech narsa topilmadi',
      noResultsHint: "Boshqa kalit so'z kiriting yoki barcha bo'limlarni ko'ring.",
      resetFilters: 'Filtrni tozalash',
      catalogEmptyTitle: 'Menyu hozircha yuklanmoqda',
      catalogEmptyHint: "Backend bilan aloqa tiklangach barcha taomlar shu yerda ko'rinadi.",
      unavailable: 'Vaqtincha tugagan',
      addToCart: "Qo'shish",
      inCart: 'Savatchada',
      addMore: "Yana qo'shish",
      closeModal: 'Yopish',
      quantity: 'Miqdori',
      freshPrepared: 'Yangi tayyorlanadi',
    },
    cart: {
      title: 'Savatcha',
      subtitle: "Tanlangan taomlar miqdorini boshqaring. Narxlar server bilan tekshiriladi.",
      emptyTitle: 'Savatchangiz hozircha bo‘sh',
      emptyBody: "Menyuga o'tib mazali lavash, kabob, pide yoki ichimliklardan tanlang.",
      emptyCta: "Menyuga o'tish",
      itemsInCart: 'ta mahsulot',
      syncChecking: 'Menyu narxlari va mavjudligi tekshirilmoqda...',
      syncError: 'Narxlar va mavjudlikni tekshirib bo‘lmadi. Qayta urinib ko‘ring.',
      syncNoticeTitle: 'Savatcha menyu bilan yangilandi',
      unavailableRemovedNotice: "Quyidagi taomlar hozircha mavjud emas va hisobdan chiqarildi:",
      priceUpdatedNotice: "Ba'zi taomlar narxi joriy menyuga moslashtirildi.",
      unavailableTag: 'Mavjud emas',
      priceChangedTag: 'Narx yangilandi',
      remove: "O'chirish",
      clearAll: 'Savatchani tozalash',
      subtotalLabel: 'Mahsulotlar summasi',
      deliveryFeeLabel: 'Yetkazib berish (taxminiy)',
      estimatedTotalLabel: 'Jami (taxminiy)',
      serverQuoteHint:
        "Yakuniy summa, promokod chegirmasi va bonus ballari keyingi bosqichda server tomonidan aniq hisoblanadi.",
      loyaltyHintPrefix: 'Har 1 000 so‘mga 1 bonus ball',
      checkoutBannerTitle: 'Onlayn rasmiylashtirish tez orada ishga tushadi',
      checkoutBannerBody:
        "Hozircha veb-savatchangiz tayyor saqlanadi. Hoziroq buyurtma berish uchun rasmiy Telegram botimizdan foydalanishingiz mumkin.",
      orderInTelegram: 'Telegram botda buyurtma berish',
      continueShopping: 'Menyuga qaytish',
      acceptedPayments: "Qabul qilinadigan to'lovlar",
    },
    footer: {
      description: "Tezkor tayyorlanadigan milliy va sharqona taomlar — har kuni issiq va sifatli yetkazib berish.",
      contactsTitle: 'Aloqa',
      hoursTitle: 'Ish vaqti',
      branchesTitle: 'Filiallar',
      telegramBotCta: 'Telegram botni ochish',
      paymentsTitle: "To'lov usullari",
      cashLabel: 'Naqd pul',
      rights: 'Barcha huquqlar himoyalangan.',
    },
    meta: {
      homeTitle: "Mazali lavash, kabob va tezkor yetkazib berish",
      homeDescription:
        "GUSTO onlayn menyusi: issiq lavash, iskandar kabob, pide, burger va ichimliklar tez yetkazib berish bilan.",
      menuTitle: 'Menyu',
      menuDescription: "GUSTO to'liq menyusi — narxlar, tarkib va toifalar bo'yicha qidiruv.",
      cartTitle: 'Savatcha',
      cartDescription: 'Tanlangan taomlar savatchasi va narxlar hisob-kitobi.',
      promosTitle: 'Aksiyalar va takliflar',
      promosDescription: 'GUSTO menyusidagi amaldagi aksiyalar va maxsus takliflar.',
      branchesTitle: 'Filiallar va ish vaqti',
      branchesDescription: 'GUSTO filiallari, ish vaqti va olib ketish ma’lumotlari.',
      aboutTitle: 'GUSTO haqida',
      aboutDescription: 'GUSTO menyusi, onlayn buyurtma va xizmat ma’lumotlari.',
      contactsTitle: 'Aloqa',
      contactsDescription: 'GUSTO telefon raqamlari, ijtimoiy tarmoqlari va filiallari.',
    },
  },
  ru: {
    localeName: 'Русский',
    localeShort: 'RU',
    brandTagline: 'BY EGO • Горячий и вкусный street food',
    nav: {
      home: 'Главная',
      menu: 'Меню',
      cart: 'Корзина',
      orders: 'Заказы',
      promos: 'Акции',
      branches: 'Филиалы',
      about: 'О нас',
      contacts: 'Контакты',
    },
    header: {
      skipToContent: 'Перейти к основному содержимому',
      cartLabel: 'Корзина',
      languageLabel: 'Выбор языка',
      darkTheme: 'Тёмная тема',
      lightTheme: 'Светлая тема',
      menuToggle: 'Навигация',
    },
    home: {
      heroBadge: 'Быстрая доставка',
      heroTitle: 'Горячая еда. Быстрый заказ.',
      heroSubtitle:
        'Выберите блюдо из меню GUSTO и оформите заказ онлайн.',
      orderNow: 'Смотреть меню',
      browseMenu: 'Перейти в корзину',
      deliveryFrom: 'Доставка',
      pickupReady: 'Самовывоз из филиала',
      promosTitle: 'Акции и предложения',
      promosSubtitle: 'Специальные скидки и новинки дня',
      categoriesTitle: 'Категории меню',
      allDishes: 'Все блюда',
      popularTitle: 'Популярные блюда',
      popularSubtitle: 'Хиты, которые заказывают чаще всего',
      viewFullMenu: 'Всё меню',
      catalogUnavailable: 'Меню временно недоступно. Пожалуйста, попробуйте чуть позже.',
      howToTitle: 'Как сделать заказ?',
      howToSubtitle: 'Три простых шага до горячего обеда или ужина',
      steps: [
        {
          number: '01',
          title: 'Выберите блюда',
          description: 'Добавьте лаваш, донер, бургеры, пиде и напитки из меню в корзину.',
        },
        {
          number: '02',
          title: 'Подтвердите телефон и адрес',
          description: 'Укажите доставку или самовывоз и подтвердите номер телефона.',
        },
        {
          number: '03',
          title: 'Получите горячий заказ',
          description: 'Как только кухня закончит приготовление, курьер быстро доставит заказ.',
        },
      ],
      branchesTitle: 'Филиалы и доставка',
      branchesSubtitle: 'Точки самовывоза и график работы',
      telegramTitle: 'Закажите через Telegram',
      telegramSubtitle: 'Откройте меню в боте и отправьте заказ прямо там.',
      pickupLabel: 'Есть самовывоз',
      hoursLabel: 'Режим работы',
    },
    pages: {
      promosTitle: 'Акции и предложения',
      promosSubtitle: 'Смотрите действующие предложения и выбирайте блюда из меню.',
      promosEmpty: 'Сейчас активных акций нет.',
      browseMenu: 'Открыть меню',
      branchesTitle: 'Филиалы',
      branchesSubtitle: 'Адреса филиалов, часы работы и самовывоз.',
      branchesEmpty: 'Информация о филиалах пока недоступна.',
      mapTitle: 'Карта филиалов',
      openMap: 'Открыть на карте',
      mapUnavailable: 'Координаты филиалов пока недоступны.',
      pickup: 'Самовывоз',
      delivery: 'Доставка',
      openNow: 'Открыто сейчас',
      closedNow: 'Сейчас закрыто',
      aboutTitle: 'О GUSTO',
      aboutIntro:
        'В онлайн-магазине GUSTO собраны актуальное меню, цены, филиалы и контактная информация.',
      aboutMenuTitle: 'Меню и цены',
      aboutMenuBody:
        'Блюда, категории и цены загружаются из сервиса меню — того же источника, что и Telegram Mini App.',
      aboutOrderingTitle: 'Как оформить заказ',
      aboutOrderingBody:
        'Выберите блюда в меню, добавьте их в корзину и продолжите доступные шаги оформления.',
      contactsTitle: 'Связаться с нами',
      contactsSubtitle: 'Телефон, Telegram, социальные сети и информация о филиалах.',
      phone: 'Телефон',
      telegram: 'Telegram',
      instagram: 'Instagram',
      hours: 'Часы работы',
      payments: 'Способы оплаты',
      contactsUnavailable: 'Контактная информация пока недоступна.',
    },
    menu: {
      title: 'Меню',
      subtitle: 'Меню: выберите блюда и закажите онлайн.',
      searchPlaceholder: 'Поиск по названию или описанию...',
      searchClear: 'Очистить поиск',
      allCategories: 'Все',
      dishesCount: 'блюд',
      noResultsTitle: 'Ничего не найдено',
      noResultsHint: 'Попробуйте другой запрос или сбросьте фильтр категорий.',
      resetFilters: 'Сбросить фильтр',
      catalogEmptyTitle: 'Меню скоро появится',
      catalogEmptyHint: 'Как только восстановится связь с сервером, все позиции отобразятся здесь.',
      unavailable: 'Нет в наличии',
      addToCart: 'Добавить',
      inCart: 'В корзине',
      addMore: 'Добавить ещё',
      closeModal: 'Закрыть',
      quantity: 'Количество',
      freshPrepared: 'Готовится свежим',
    },
    cart: {
      title: 'Корзина',
      subtitle: 'Управляйте количеством блюд. Цены и наличие сверяются с сервером.',
      emptyTitle: 'Ваша корзина пока пуста',
      emptyBody: 'Перейдите в меню и выберите лаваш, кебаб, пиде или прохладительные напитки.',
      emptyCta: 'Открыть меню',
      itemsInCart: 'поз.',
      syncChecking: 'Проверяем актуальные цены и наличие...',
      syncError: 'Не удалось проверить цены и наличие. Попробуйте ещё раз.',
      syncNoticeTitle: 'Корзина синхронизирована с меню',
      unavailableRemovedNotice: 'Следующие блюда сейчас недоступны и исключены из расчёта:',
      priceUpdatedNotice: 'Цены некоторых блюд обновлены по текущему меню.',
      unavailableTag: 'Недоступно',
      priceChangedTag: 'Цена обновлена',
      remove: 'Удалить',
      clearAll: 'Очистить корзину',
      subtotalLabel: 'Стоимость блюд',
      deliveryFeeLabel: 'Доставка (ориентировочно)',
      estimatedTotalLabel: 'Итого (ориентировочно)',
      serverQuoteHint:
        'Итоговая сумма, скидка по промокоду и списание баллов точно рассчитываются на сервере на шаге оформления.',
      loyaltyHintPrefix: '1 бонусный балл за каждые 1 000 сум',
      checkoutBannerTitle: 'Онлайн-оформление на сайте скоро откроется',
      checkoutBannerBody:
        'Ваша корзина сохранена. Чтобы оформить заказ прямо сейчас, воспользуйтесь нашим официальным Telegram-ботом.',
      orderInTelegram: 'Заказать в Telegram-боте',
      continueShopping: 'Вернуться в меню',
      acceptedPayments: 'Способы оплаты',
    },
    footer: {
      description: 'Свежие горячие блюда восточной и современной кухни с быстрой доставкой каждый день.',
      contactsTitle: 'Контакты',
      hoursTitle: 'График работы',
      branchesTitle: 'Филиалы',
      telegramBotCta: 'Открыть Telegram-бот',
      paymentsTitle: 'Оплата',
      cashLabel: 'Наличные',
      rights: 'Все права защищены.',
    },
    meta: {
      homeTitle: 'Вкусный лаваш, кебаб и быстрая доставка',
      homeDescription:
        'Онлайн-меню GUSTO: горячий лаваш, искендер кебаб, пиде, бургеры и напитки с быстрой доставкой.',
      menuTitle: 'Меню',
      menuDescription: 'Полное меню GUSTO — актуальные цены, состав блюд и поиск по категориям.',
      cartTitle: 'Корзина',
      cartDescription: 'Ваша корзина и предварительный расчёт заказа.',
      promosTitle: 'Акции и предложения',
      promosDescription: 'Действующие акции и специальные предложения меню GUSTO.',
      branchesTitle: 'Филиалы и часы работы',
      branchesDescription: 'Филиалы GUSTO, часы работы и информация о самовывозе.',
      aboutTitle: 'О GUSTO',
      aboutDescription: 'Меню GUSTO, онлайн-заказ и информация о сервисе.',
      contactsTitle: 'Контакты',
      contactsDescription: 'Телефоны GUSTO, социальные сети и адреса филиалов.',
    },
  },
  en: {
    localeName: 'English',
    localeShort: 'EN',
    brandTagline: 'BY EGO • Hot & fresh street food',
    nav: {
      home: 'Home',
      menu: 'Menu',
      cart: 'Cart',
      orders: 'Orders',
      promos: 'Offers',
      branches: 'Branches',
      about: 'About',
      contacts: 'Contact',
    },
    header: {
      skipToContent: 'Skip to main content',
      cartLabel: 'Cart',
      languageLabel: 'Select language',
      darkTheme: 'Dark mode',
      lightTheme: 'Light mode',
      menuToggle: 'Navigation',
    },
    home: {
      heroBadge: 'Fast delivery',
      heroTitle: 'Hot food. Order fast.',
      heroSubtitle:
        'Choose a dish from GUSTO’s live menu and order online.',
      orderNow: 'Explore menu',
      browseMenu: 'View cart',
      deliveryFrom: 'Delivery',
      pickupReady: 'Branch pickup',
      promosTitle: 'Promotions & specials',
      promosSubtitle: "Today's deals and seasonal highlights",
      categoriesTitle: 'Browse by category',
      allDishes: 'All dishes',
      popularTitle: 'Customer favorites',
      popularSubtitle: 'Most ordered dishes hot off the grill',
      viewFullMenu: 'Full menu',
      catalogUnavailable: 'Menu data is temporarily unavailable. Please try again shortly.',
      howToTitle: 'How ordering works',
      howToSubtitle: 'Three quick steps to a hot meal',
      steps: [
        {
          number: '01',
          title: 'Pick your dishes',
          description: 'Add lavash wraps, doners, pides, hot dogs, and drinks to your cart.',
        },
        {
          number: '02',
          title: 'Verify phone & address',
          description: 'Choose delivery or pickup and confirm your phone number via Telegram.',
        },
        {
          number: '03',
          title: 'Enjoy while hot',
          description: 'Once freshly prepared, our courier brings the order right to you.',
        },
      ],
      branchesTitle: 'Branches & delivery info',
      branchesSubtitle: 'Pickup spots and daily service hours',
      telegramTitle: 'Order through Telegram',
      telegramSubtitle: 'Open the menu in our bot and send your order there.',
      pickupLabel: 'Pickup available',
      hoursLabel: 'Hours',
    },
    pages: {
      promosTitle: 'Offers and specials',
      promosSubtitle: 'Browse current offers and choose your dishes from the menu.',
      promosEmpty: 'There are no active offers right now.',
      browseMenu: 'Browse menu',
      branchesTitle: 'Branches',
      branchesSubtitle: 'Branch addresses, opening hours, and pickup details.',
      branchesEmpty: 'Branch information is not available yet.',
      mapTitle: 'Branch locations',
      openMap: 'Open map',
      mapUnavailable: 'Branch coordinates are not available yet.',
      pickup: 'Pickup',
      delivery: 'Delivery',
      openNow: 'Open now',
      closedNow: 'Closed now',
      aboutTitle: 'About GUSTO',
      aboutIntro:
        'The GUSTO ordering site brings the current menu, prices, branches, and contact details together.',
      aboutMenuTitle: 'Menu and prices',
      aboutMenuBody:
        'Dishes, categories, and prices come from the menu service shared with the Telegram Mini App.',
      aboutOrderingTitle: 'Ordering',
      aboutOrderingBody:
        'Choose dishes from the menu, add them to your cart, and continue through the available checkout steps.',
      contactsTitle: 'Get in touch',
      contactsSubtitle: 'Phone, Telegram, social media, and branch information.',
      phone: 'Phone',
      telegram: 'Telegram',
      instagram: 'Instagram',
      hours: 'Opening hours',
      payments: 'Payment methods',
      contactsUnavailable: 'Contact information is not available yet.',
    },
    menu: {
      title: 'Menu',
      subtitle: 'Menu: choose dishes and order online.',
      searchPlaceholder: 'Search by dish name or ingredients...',
      searchClear: 'Clear search',
      allCategories: 'All',
      dishesCount: 'items',
      noResultsTitle: 'No matching dishes',
      noResultsHint: 'Try another search term or switch back to all categories.',
      resetFilters: 'Reset filters',
      catalogEmptyTitle: 'Menu is loading',
      catalogEmptyHint: 'All dishes will appear here once the backend connection is available.',
      unavailable: 'Sold out',
      addToCart: 'Add',
      inCart: 'In cart',
      addMore: 'Add more',
      closeModal: 'Close',
      quantity: 'Quantity',
      freshPrepared: 'Prepared fresh',
    },
    cart: {
      title: 'Your Cart',
      subtitle: 'Adjust item quantities. Availability and prices stay synced with the live menu.',
      emptyTitle: 'Your cart is empty',
      emptyBody: 'Head over to the menu to add grilled kebabs, lavash wraps, pide, or drinks.',
      emptyCta: 'Browse menu',
      itemsInCart: 'items',
      syncChecking: 'Syncing prices and availability with the menu...',
      syncError: 'Could not verify prices and availability. Please try again.',
      syncNoticeTitle: 'Cart updated from live menu',
      unavailableRemovedNotice: 'These items are currently unavailable and excluded from totals:',
      priceUpdatedNotice: 'Some item prices were updated to match the current menu.',
      unavailableTag: 'Unavailable',
      priceChangedTag: 'Price updated',
      remove: 'Remove',
      clearAll: 'Clear cart',
      subtotalLabel: 'Items subtotal',
      deliveryFeeLabel: 'Delivery fee (est.)',
      estimatedTotalLabel: 'Estimated total',
      serverQuoteHint:
        'Final total, promo discounts, and loyalty redemptions are always computed server-side at checkout.',
      loyaltyHintPrefix: '1 loyalty point earned per 1,000 UZS',
      checkoutBannerTitle: 'Web checkout opens in the next release',
      checkoutBannerBody:
        'Your cart is saved locally in this browser. To place an order right away, use our official Telegram bot.',
      orderInTelegram: 'Order via Telegram Bot',
      continueShopping: 'Back to menu',
      acceptedPayments: 'Accepted payments',
    },
    footer: {
      description: 'Freshly grilled Turkish and Uzbek fast food crafted daily for quick delivery and pickup.',
      contactsTitle: 'Contact',
      hoursTitle: 'Opening hours',
      branchesTitle: 'Branches',
      telegramBotCta: 'Open Telegram Bot',
      paymentsTitle: 'Payments',
      cashLabel: 'Cash',
      rights: 'All rights reserved.',
    },
    meta: {
      homeTitle: 'Hot Lavash, Kebab & Fast Food Delivery',
      homeDescription:
        'Order online from GUSTO: freshly grilled Iskender kebab, lavash wraps, pide, burgers and cold drinks.',
      menuTitle: 'Menu',
      menuDescription: 'Explore the complete GUSTO menu with prices, categories, and instant search.',
      cartTitle: 'Cart',
      cartDescription: 'Review your GUSTO cart items and live menu prices.',
      promosTitle: 'Offers and specials',
      promosDescription: 'Current offers and menu specials from GUSTO.',
      branchesTitle: 'Branches and opening hours',
      branchesDescription: 'GUSTO branch locations, hours, and pickup information.',
      aboutTitle: 'About GUSTO',
      aboutDescription: 'GUSTO menu, online ordering, and service information.',
      contactsTitle: 'Contact',
      contactsDescription: 'GUSTO phone numbers, social channels, and branch details.',
    },
  },
};

export function getMessages(locale: Locale): I18nMessages {
  return DICTIONARY[locale] ?? DICTIONARY[DEFAULT_LOCALE];
}

export function getLocalizedField(
  record: Record<string, unknown>,
  base: string,
  locale: Locale,
): string {
  const candidates = [
    record[`${base}_${locale}`],
    record[`${base}_uz`],
    record[`${base}_ru`],
    record[`${base}_en`],
  ];
  for (const val of candidates) {
    if (typeof val === 'string' && val.trim().length > 0) {
      return val.trim();
    }
  }
  return '';
}

export function formatPrice(amount: number, locale: Locale): string {
  const safe = Math.max(0, Math.round(Number.isFinite(amount) ? amount : 0));
  const grouped = String(safe).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  if (locale === 'ru') return `${grouped} сум`;
  if (locale === 'en') return `${grouped} UZS`;
  return `${grouped} so'm`;
}
