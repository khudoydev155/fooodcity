import * as React from 'react';
import { cn } from '@/lib/cn';

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'brand' | 'default' | 'secondary' | 'outline' | 'ghost' | 'destructive';
  size?: 'sm' | 'md' | 'lg' | 'icon';
}

const variantClasses: Record<NonNullable<ButtonProps['variant']>, string> = {
  brand:
    'brand-gradient text-white brand-shadow hover:brightness-105 hover:-translate-y-0.5 active:translate-y-0 active:scale-[0.97] disabled:opacity-50 disabled:shadow-none disabled:hover:translate-y-0',
  default:
    'bg-[var(--text)] text-[var(--bg)] hover:opacity-90 active:scale-[0.97] disabled:opacity-50',
  secondary:
    'border border-[var(--chip-border)] bg-[var(--chip-bg)] text-[var(--text)] hover:border-[var(--primary)]/40 hover:bg-[var(--card-bg)] active:scale-[0.97] disabled:opacity-50',
  outline:
    'border border-[var(--border)] bg-[var(--card-bg)] text-[var(--text)] hover:border-[var(--primary)]/45 hover:text-[var(--primary-text)] active:scale-[0.97] disabled:opacity-50',
  ghost:
    'text-[var(--text2)] hover:bg-[var(--chip-bg)] hover:text-[var(--text)] active:scale-[0.97] disabled:opacity-50',
  destructive:
    'bg-[var(--primary)] text-white hover:brightness-95 active:scale-[0.97] disabled:opacity-50',
};

const sizeClasses: Record<NonNullable<ButtonProps['size']>, string> = {
  sm: 'h-9 rounded-xl px-3.5 text-xs font-extrabold',
  md: 'h-11 rounded-2xl px-5 text-sm font-black',
  lg: 'h-13 rounded-2xl px-6 text-base font-black',
  icon: 'h-10 w-10 rounded-xl p-0',
};

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = 'brand', size = 'md', type = 'button', ...props }, ref) => (
    <button
      ref={ref}
      type={type}
      className={cn(
        'inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 transition-all duration-150 select-none disabled:cursor-not-allowed',
        variantClasses[variant],
        sizeClasses[size],
        className,
      )}
      {...props}
    />
  ),
);
Button.displayName = 'Button';
