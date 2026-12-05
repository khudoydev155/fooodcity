'use client';

import React, { useEffect, useRef, useState } from 'react';
import { cn } from '@/lib/cn';

/**
 * Progressive scroll-reveal wrapper:
 * - SSR-safe: stays visible by default for crawlers and no-JS environments.
 * - Only animates elements starting below the initial fold, and respects reduced-motion.
 */
export function MotionReveal({
  children,
  className,
  delayMs = 0,
}: {
  children: React.ReactNode;
  className?: string;
  delayMs?: number;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [phase, setPhase] = useState<'idle' | 'hidden' | 'visible'>('idle');

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const reduced =
      typeof window !== 'undefined' &&
      window.matchMedia &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced || typeof IntersectionObserver === 'undefined') {
      return;
    }

    const rect = el.getBoundingClientRect();
    if (rect.top <= window.innerHeight * 0.94 || rect.bottom < 0) {
      return;
    }

    const raf = requestAnimationFrame(() => {
      setPhase('hidden');
    });

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setPhase('visible');
            observer.disconnect();
            break;
          }
        }
      },
      { rootMargin: '0px 0px -36px 0px', threshold: 0.04 },
    );

    observer.observe(el);

    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
    };
  }, []);

  return (
    <div
      ref={ref}
      style={phase === 'visible' && delayMs > 0 ? { transitionDelay: `${delayMs}ms` } : undefined}
      className={cn(
        phase === 'hidden' && 'translate-y-4 opacity-0',
        phase === 'visible' &&
          'translate-y-0 opacity-100 transition-[transform,opacity] duration-500 ease-[var(--ease-out-expo)]',
        className,
      )}
    >
      {children}
    </div>
  );
}
