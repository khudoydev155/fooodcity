'use client';

import * as React from 'react';
import { cn } from '@/lib/cn';

export function Switch({
  checked,
  disabled,
  onCheckedChange,
  'aria-label': ariaLabel,
  className,
}: {
  checked: boolean;
  disabled?: boolean;
  onCheckedChange: (checked: boolean) => void;
  'aria-label'?: string;
  className?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      disabled={disabled}
      onClick={() => onCheckedChange(!checked)}
      className={cn(
        'relative inline-flex h-7 w-12 shrink-0 cursor-pointer items-center rounded-full transition-all duration-200 active:scale-95 disabled:cursor-not-allowed disabled:opacity-40',
        checked ? 'brand-gradient shadow-xs' : 'border border-[var(--border)] bg-[var(--chip-bg)]',
        className,
      )}
    >
      <span
        className={cn(
          'inline-block h-5 w-5 transform rounded-full bg-white shadow-sm transition-transform duration-200 ease-[var(--ease-spring)]',
          checked ? 'translate-x-6' : 'translate-x-1',
        )}
      />
    </button>
  );
}
