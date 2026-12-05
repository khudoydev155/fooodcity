import * as React from 'react';
import { cn } from '@/lib/cn';

export const Input = React.forwardRef<
  HTMLInputElement,
  React.InputHTMLAttributes<HTMLInputElement>
>(({ className, ...props }, ref) => (
  <input
    ref={ref}
    className={cn(
      'min-h-11 w-full rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] px-3.5 py-2.5 text-base font-semibold text-[var(--text)] placeholder:text-[var(--text2)] transition-all sm:text-sm focus:border-[var(--primary)] focus:bg-[var(--card-bg)] focus:outline-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]/20 disabled:cursor-not-allowed disabled:opacity-50',
      className,
    )}
    {...props}
  />
));
Input.displayName = 'Input';

export const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.TextareaHTMLAttributes<HTMLTextAreaElement>
>(({ className, ...props }, ref) => (
  <textarea
    ref={ref}
    className={cn(
      'w-full rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] px-4 py-2.5 text-base font-semibold text-[var(--text)] placeholder:text-[var(--text2)] transition-all sm:text-sm focus:border-[var(--primary)] focus:bg-[var(--card-bg)] focus:outline-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]/20 disabled:cursor-not-allowed disabled:opacity-50',
      className,
    )}
    {...props}
  />
));
Textarea.displayName = 'Textarea';
