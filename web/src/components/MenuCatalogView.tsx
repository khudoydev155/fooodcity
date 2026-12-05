'use client';

import React, { useMemo, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { ArrowRight, Search, ShoppingBag, UtensilsCrossed, X } from 'lucide-react';
import { DishCard } from './DishCard';
import { DishModal } from './DishModal';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Card } from './ui/card';
import { useCart } from '@/context/CartContext';
import type { MenuCategory, MenuItem } from '@/lib/api';
import { formatPrice, getLocalizedField, getMessages, type Locale } from '@/lib/i18n';

export function MenuCatalogView({
  categories,
  items,
  locale,
  catalogAvailable,
}: {
  categories: MenuCategory[];
  items: MenuItem[];
  locale: Locale;
  catalogAvailable: boolean;
}) {
  const t = getMessages(locale);
  const searchParams = useSearchParams();
  const urlCategory = searchParams.get('category') || 'all';

  const [categorySelection, setCategorySelection] = useState<{
    fromUrl: string;
    value: string;
  }>({ fromUrl: urlCategory, value: urlCategory });
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [selectedItem, setSelectedItem] = useState<MenuItem | null>(null);
  const { hydrated, availableCount, subtotal } = useCart();

  const activeCategory =
    categorySelection.fromUrl === urlCategory ? categorySelection.value : urlCategory;

  const selectCategory = (catId: string) => {
    setCategorySelection({ fromUrl: urlCategory, value: catId });
  };

  const sortedCategories = useMemo(
    () =>
      [...categories]
        .filter((c) => c && c.is_active !== false)
        .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0)),
    [categories],
  );

  const categoryCounts = useMemo(() => {
    const map = new Map<string, number>();
    for (const item of items) {
      if (!item || !item.category_id) continue;
      map.set(item.category_id, (map.get(item.category_id) ?? 0) + 1);
    }
    return map;
  }, [items]);

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return items
      .filter((item) => {
        if (activeCategory !== 'all' && item.category_id !== activeCategory) {
          return false;
        }
        if (!q) return true;
        const haystack = [
          item.name_uz,
          item.name_ru,
          item.name_en,
          item.description_uz,
          item.description_ru,
          item.description_en,
        ]
          .filter((v): v is string => typeof v === 'string')
          .join(' ')
          .toLowerCase();
        return haystack.includes(q);
      })
      .sort((a, b) => {
        if (a.is_available !== b.is_available) return a.is_available ? -1 : 1;
        return (a.sort_order ?? 0) - (b.sort_order ?? 0);
      });
  }, [items, activeCategory, searchQuery]);

  const resetFilters = () => {
    selectCategory('all');
    setSearchQuery('');
  };

  const hasFloatingMobileCart = hydrated && availableCount > 0;

  return (
    <div className={`space-y-6 ${hasFloatingMobileCart ? 'pb-20 md:pb-0' : ''}`}>
      {/* Search + Category Sticky Bar */}
      <Card className="sticky top-[74px] z-30 space-y-3.5 bg-[var(--card-bg)]/94 p-4 backdrop-blur-xl sm:p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative flex-1">
            <Search
              className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--text2)]"
              aria-hidden="true"
            />
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={t.menu.searchPlaceholder}
              aria-label={t.menu.searchPlaceholder}
              className="min-h-11 w-full appearance-none rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] py-2.5 pl-10 pr-10 text-base font-semibold text-[var(--text)] placeholder:text-[var(--text2)] transition-all sm:text-sm focus:border-[var(--primary)] focus:bg-[var(--card-bg)] focus:outline-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]/20 [&::-webkit-search-cancel-button]:hidden"
            />
            {searchQuery ? (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                aria-label={t.menu.searchClear}
                className="absolute right-2 top-1/2 flex h-8 w-8 -translate-y-1/2 cursor-pointer items-center justify-center rounded-full text-[var(--text2)] transition-colors hover:bg-[var(--chip-bg)] hover:text-[var(--text)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            ) : null}
          </div>

          <Badge
            variant="outline"
            className="w-fit rounded-xl px-3 py-1.5 text-xs font-extrabold uppercase tracking-wider tabular-nums"
          >
            {filteredItems.length} {t.menu.dishesCount}
          </Badge>
        </div>

        {/* Category Pills */}
        <div
          className="no-scrollbar flex items-center gap-2 overflow-x-auto pb-0.5"
          role="tablist"
          aria-label={t.home.categoriesTitle}
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeCategory === 'all'}
            onClick={() => selectCategory('all')}
            className={`inline-flex shrink-0 cursor-pointer items-center gap-1.5 rounded-2xl px-4 py-2 text-xs font-extrabold transition-all duration-150 active:scale-[0.97] sm:text-sm ${
              activeCategory === 'all'
                ? 'brand-gradient brand-shadow text-white'
                : 'border border-[var(--chip-border)] bg-[var(--chip-bg)] text-[var(--text)] hover:border-[var(--primary)]/40 hover:bg-[var(--card-bg)]'
            }`}
          >
            <span>{t.menu.allCategories}</span>
            <span
              className={`rounded-md px-1.5 py-0.5 text-[10px] font-black tabular-nums ${
                activeCategory === 'all'
                  ? 'bg-white/22 text-white'
                  : 'bg-[var(--card-bg)] text-[var(--text2)]'
              }`}
            >
              {items.length}
            </span>
          </button>

          {sortedCategories.map((cat) => {
            const catName = getLocalizedField(cat, 'name', locale);
            const active = activeCategory === cat.id;
            const catCount = categoryCounts.get(cat.id) ?? 0;
            return (
              <button
                key={cat.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => selectCategory(cat.id)}
                className={`inline-flex shrink-0 cursor-pointer items-center gap-1.5 rounded-2xl px-4 py-2 text-xs font-extrabold transition-all duration-150 active:scale-[0.97] sm:text-sm ${
                  active
                    ? 'brand-gradient brand-shadow text-white'
                    : 'border border-[var(--chip-border)] bg-[var(--chip-bg)] text-[var(--text)] hover:border-[var(--primary)]/40 hover:bg-[var(--card-bg)]'
                }`}
              >
                {cat.emoji ? <span aria-hidden="true">{cat.emoji}</span> : null}
                <span>{catName}</span>
                {catCount > 0 ? (
                  <span
                    className={`rounded-md px-1.5 py-0.5 text-[10px] font-black tabular-nums ${
                      active
                        ? 'bg-white/22 text-white'
                        : 'bg-[var(--card-bg)] text-[var(--text2)]'
                    }`}
                  >
                    {catCount}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      </Card>

      {/* Results Grid / Empty States */}
      {!catalogAvailable && items.length === 0 ? (
        <Card className="fc-animate-scale-in flex flex-col items-center justify-center px-6 py-16 text-center">
          <span
            className="fc-animate-float flex h-16 w-16 items-center justify-center rounded-3xl bg-[var(--primary)]/12 text-[var(--primary-text)]"
            aria-hidden="true"
          >
            <UtensilsCrossed className="h-8 w-8" />
          </span>
          <h2 className="mt-4 text-xl font-black text-[var(--text)]">{t.menu.catalogEmptyTitle}</h2>
          <p className="mt-2 max-w-md text-sm text-[var(--text2)]">{t.menu.catalogEmptyHint}</p>
        </Card>
      ) : filteredItems.length === 0 ? (
        <Card className="fc-animate-scale-in flex flex-col items-center justify-center px-6 py-16 text-center">
          <span
            className="flex h-16 w-16 items-center justify-center rounded-3xl bg-[var(--chip-bg)] text-[var(--text2)]"
            aria-hidden="true"
          >
            <Search className="h-8 w-8" />
          </span>
          <h2 className="mt-4 text-xl font-black text-[var(--text)]">{t.menu.noResultsTitle}</h2>
          <p className="mt-2 max-w-md text-sm text-[var(--text2)]">{t.menu.noResultsHint}</p>
          <Button variant="brand" onClick={resetFilters} className="mt-5">
            {t.menu.resetFilters}
          </Button>
        </Card>
      ) : (
        <div
          key={activeCategory}
          className="fc-stagger grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3"
        >
          {filteredItems.map((item, idx) => (
            <DishCard
              key={item.id}
              item={item}
              locale={locale}
              onSelect={setSelectedItem}
              priority={idx < 3}
            />
          ))}
        </div>
      )}

      {/* Mobile Floating Cart Bar when cart has items */}
      {hasFloatingMobileCart ? (
        <div className="fc-animate-sheet-up fixed inset-x-4 bottom-[max(1rem,env(safe-area-inset-bottom))] z-30 md:hidden">
          <Link
            href={`/${locale}/cart`}
            className="brand-gradient brand-shadow flex items-center justify-between rounded-2xl px-5 py-3.5 text-white transition-transform active:scale-[0.98]"
          >
            <span className="inline-flex items-center gap-2 text-sm font-black">
              <ShoppingBag className="h-4 w-4" aria-hidden="true" />
              <span>
                {t.nav.cart} ({availableCount})
              </span>
            </span>
            <span className="inline-flex items-center gap-1.5 text-sm font-black tabular-nums">
              <span>{formatPrice(subtotal, locale)}</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </span>
          </Link>
        </div>
      ) : null}

      <DishModal item={selectedItem} locale={locale} onClose={() => setSelectedItem(null)} />
    </div>
  );
}
