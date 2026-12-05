import * as React from 'react';
import { cn } from '@/lib/cn';

export function Card({
  className,
  interactive = false,
  ...props
}: React.HTMLAttributes<HTMLDivElement> & { interactive?: boolean }) {
  return (
    <div
      className={cn(
        interactive ? 'brand-card-interactive' : 'brand-card',
        'rounded-3xl',
        className,
      )}
      {...props}
    />
  );
}
