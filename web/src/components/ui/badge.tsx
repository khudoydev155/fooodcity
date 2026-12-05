import * as React from 'react';
import { cn } from '@/lib/cn';

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: 'brand' | 'soft' | 'accent' | 'success' | 'outline';
}

const badgeVariants: Record<NonNullable<BadgeProps['variant']>, string> = {
  brand: 'brand-gradient text-white shadow-xs',
  soft: 'border border-[var(--primary)]/25 bg-[var(--primary)]/10 text-[var(--primary-text)]',
  accent: 'bg-[var(--accent)]/18 text-[var(--accent-text)] border border-[var(--accent)]/35',
  success: 'bg-[var(--success)]/12 text-[var(--success-text)] border border-[var(--success)]/30',
  outline: 'border border-[var(--border)] bg-[var(--card-bg)] text-[var(--text2)]',
};

export function Badge({ className, variant = 'soft', ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-extrabold tracking-tight',
        badgeVariants[variant],
        className,
      )}
      {...props}
    />
  );
}
