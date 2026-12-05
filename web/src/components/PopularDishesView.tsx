'use client';

import React, { useState } from 'react';
import { DishCard } from './DishCard';
import { DishModal } from './DishModal';
import type { MenuItem } from '@/lib/api';
import type { Locale } from '@/lib/i18n';

export function PopularDishesView({
  items,
  locale,
}: {
  items: MenuItem[];
  locale: Locale;
}) {
  const [selectedItem, setSelectedItem] = useState<MenuItem | null>(null);

  return (
    <>
      <div className="fc-stagger grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {items.map((item, idx) => (
          <DishCard
            key={item.id}
            item={item}
            locale={locale}
            onSelect={setSelectedItem}
            priority={idx < 3}
          />
        ))}
      </div>

      <DishModal
        item={selectedItem}
        locale={locale}
        onClose={() => setSelectedItem(null)}
      />
    </>
  );
}
