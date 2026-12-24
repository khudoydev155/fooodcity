'use client';

import React, { useMemo, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { Search, UtensilsCrossed, X } from 'lucide-react';
import { DishCard } from './DishCard';
import { DishModal } from './DishModal';
import { Button } from './ui/button';
import { Card } from './ui/card';
import type { MenuCategory, MenuItem } from '@/lib/api';
import { getLocalizedField, getMessages, type Locale } from '@/lib/i18n';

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

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return items
      .filter((item) => {
        if (activeCategory !== 'all' && item.category_id !== activeCategory) {
          return false;
        }
        if (!q) return true;
        const itemName = getLocalizedField(item, 'name', locale).toLowerCase();
        const itemDesc = getLocalizedField(item, 'description', locale).toLowerCase();
        return itemName.includes(q) || itemDesc.includes(q);
      });
  }, [items, activeCategory, searchQuery, locale]);

  const resetFilters = () => {
    selectCategory('all');
    setSearchQuery('');
  };

  return (
    <div className="space-y-8">
      <section className="menu-filter-bar sticky top-16 z-30 space-y-4 border-b border-[var(--border)] py-3">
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
              className="min-h-11 w-full appearance-none rounded-[var(--radius-ui)] border border-[var(--border)] bg-[var(--bg-soft)] py-2.5 pl-10 pr-12 text-base font-semibold text-[var(--text)] placeholder:text-[var(--text2)] transition-colors focus:border-[var(--primary)] focus:bg-[var(--card-bg)] focus:outline-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]/20 [&::-webkit-search-cancel-button]:hidden"
            />
            {searchQuery ? (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                aria-label={t.menu.searchClear}
                className="absolute right-0.5 top-1/2 flex h-11 w-11 -translate-y-1/2 cursor-pointer items-center justify-center rounded-[var(--radius-ui)] text-[var(--text2)] transition-colors hover:bg-[var(--chip-bg)] hover:text-[var(--text)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            ) : null}
          </div>

          <p className="m-0 w-fit text-base font-bold tabular-nums text-[var(--text)]">
            {filteredItems.length} {t.menu.dishesCount}
          </p>
        </div>

        <div
          className="no-scrollbar flex items-center gap-2 overflow-x-auto pb-1"
          role="group"
          aria-label={t.home.categoriesTitle}
        >
          <button
            type="button"
            aria-pressed={activeCategory === 'all'}
            onClick={() => selectCategory('all')}
            className={`inline-flex min-h-11 shrink-0 cursor-pointer items-center rounded-[var(--radius-ui)] px-4 py-2.5 text-base font-bold transition-colors active:scale-[0.97] ${
              activeCategory === 'all'
                ? 'brand-gradient text-[var(--card-bg)]'
                : 'bg-[var(--bg-soft)] text-[var(--text)] hover:bg-[var(--chip-bg)]'
            }`}
          >
            {t.menu.allCategories}
          </button>

          {sortedCategories.map((cat) => {
            const catName = getLocalizedField(cat, 'name', locale);
            const active = activeCategory === cat.id;
            return (
              <button
                key={cat.id}
                type="button"
                data-category-id={cat.id}
                aria-pressed={active}
                onClick={() => selectCategory(cat.id)}
                className={`inline-flex min-h-11 shrink-0 cursor-pointer items-center rounded-[var(--radius-ui)] px-4 py-2.5 text-base font-bold transition-colors active:scale-[0.97] ${
                  active
                    ? 'brand-gradient text-[var(--card-bg)]'
                    : 'bg-[var(--bg-soft)] text-[var(--text)] hover:bg-[var(--chip-bg)]'
                }`}
              >
                {catName}
              </button>
            );
          })}
        </div>
      </section>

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
          <p className="mt-2 max-w-md text-base text-[var(--text2)]">{t.menu.catalogEmptyHint}</p>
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
          <p className="mt-2 max-w-md text-base text-[var(--text2)]">{t.menu.noResultsHint}</p>
          <Button variant="brand" onClick={resetFilters} className="mt-5">
            {t.menu.resetFilters}
          </Button>
        </Card>
      ) : (
        <div key={activeCategory} className="fc-stagger grid grid-cols-2 gap-3 sm:gap-5 lg:grid-cols-3">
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

      <DishModal item={selectedItem} locale={locale} onClose={() => setSelectedItem(null)} />
    </div>
  );
}
