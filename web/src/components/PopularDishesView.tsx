'use client';

import React, { useState } from 'react';
import { DishCard } from './DishCard';
import { DishModal } from './DishModal';
import { MotionReveal } from './MotionReveal';
import type { MenuItem } from '@/lib/api';
import type { Locale } from '@/lib/i18n';

export function PopularDishesView({
  items,
  locale,
  layout = 'grid',
}: {
  items: MenuItem[];
  locale: Locale;
  layout?: 'grid' | 'rail';
}) {
  const [selectedItem, setSelectedItem] = useState<MenuItem | null>(null);

  return (
    <>
      <div className={layout === 'rail' ? 'bestseller-rail' : 'fc-stagger grid grid-cols-2 gap-3 lg:grid-cols-3'}>
        {items.map((item, idx) => (
          <MotionReveal
            key={item.id}
            className={layout === 'rail' ? 'bestseller-rail-item' : undefined}
            delayMs={Math.min(idx * 70, 210)}
          >
            <DishCard
              item={item}
              locale={locale}
              onSelect={setSelectedItem}
              priority={idx < (layout === 'rail' ? 1 : 2)}
              showAddIcon={layout !== 'rail'}
            />
          </MotionReveal>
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
