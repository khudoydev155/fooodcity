import React from 'react';

export function BrandLogo({
  siteName = 'Food City',
  subtitle,
  compact = false,
}: {
  siteName?: string;
  subtitle?: string;
  compact?: boolean;
}) {
  return (
    <span className="group inline-flex items-center gap-2.5 select-none">
      <span
        className="brand-gradient flex h-11 w-11 shrink-0 items-center justify-center rounded-[var(--radius-ui)] text-white transition-transform duration-200 ease-[var(--ease-spring)] group-hover:scale-105 group-hover:-rotate-3"
        aria-hidden="true"
      >
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <path
            d="M4.5 11C4.5 6.85786 7.85786 3.5 12 3.5C16.1421 3.5 19.5 6.85786 19.5 11H4.5Z"
            fill="currentColor"
          />
          <rect x="3" y="12.5" width="18" height="2.8" rx="1.4" fill="#FFB800" />
          <path
            d="M5 17C5 18.6569 6.34315 20 8 20H16C17.6569 20 19 18.6569 19 17V16.8H5V17Z"
            fill="currentColor"
          />
        </svg>
      </span>
      <span className="flex flex-col leading-none">
        <span className="font-[family-name:var(--font-display)] text-lg font-black tracking-tight text-[var(--text)] transition-colors group-hover:text-[var(--primary-text)]">
          {siteName}
        </span>
        {!compact && subtitle ? (
          <span className="mt-0.5 hidden text-[11px] font-semibold text-[var(--text2)] sm:inline">
            {subtitle}
          </span>
        ) : null}
      </span>
    </span>
  );
}
