import * as React from 'react';
import { cn } from '@/lib/cn';

export interface AlertProps extends React.HTMLAttributes<HTMLDivElement> {
  variant?: 'default' | 'destructive' | 'warning' | 'success';
}

const alertVariants: Record<NonNullable<AlertProps['variant']>, string> = {
  default: 'border-[var(--border)] bg-[var(--bg-soft)] text-[var(--text)]',
  destructive: 'border-[var(--primary)]/35 bg-[var(--primary)]/10 text-[var(--primary-text)]',
  warning: 'border-[var(--accent)]/50 bg-[var(--accent)]/12 text-[var(--text)]',
  success: 'border-[var(--success)]/35 bg-[var(--success)]/10 text-[var(--success-text)]',
};

export const Alert = React.forwardRef<HTMLDivElement, AlertProps>(
  ({ className, variant = 'default', ...props }, ref) => (
    <div
      ref={ref}
      role="alert"
      className={cn(
        'relative flex w-full items-start gap-3 rounded-2xl border p-4 text-xs font-semibold',
        alertVariants[variant],
        className,
      )}
      {...props}
    />
  ),
);
Alert.displayName = 'Alert';
