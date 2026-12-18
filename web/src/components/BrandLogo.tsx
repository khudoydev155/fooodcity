import React from 'react';
import { resolveBrandName } from '@/lib/i18n';

export function BrandLogo({
  siteName,
  subtitle,
  compact = false,
  tone = 'auto',
}: {
  siteName?: string;
  subtitle?: string;
  compact?: boolean;
  tone?: 'auto' | 'light';
}) {
  const displayName = resolveBrandName(siteName);

  return (
    <span className="group inline-flex items-center gap-2.5 select-none">
      <span
        className="flex h-11 w-11 shrink-0 items-center justify-center rounded-[var(--radius-ui)] border border-[#A60D12]/30 bg-[#161211] text-white shadow-xs transition-transform duration-200 ease-[var(--ease-spring)] group-hover:scale-105 group-hover:-rotate-2"
        aria-hidden="true"
      >
        <svg width="26" height="26" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
          {/* Flame crest inspired by GUSTO BY EGO */}
          <path
            d="M16.2 3.5C17.4 7.7 20.8 9.8 21.5 14C22.1 17.6 20 21 16.3 21.9C12.4 21.1 10.2 17.8 10.8 14C11.1 12.1 12.1 10.4 13.1 9.2C12.9 11 13.6 12.4 14.8 12.8C14.3 9.9 14.9 6.2 16.2 3.5Z"
            fill="#C9151B"
          />
          {/* Crossed grill tools motif */}
          <path
            d="M6.5 9.5L10.5 17.5M25.5 9.5L21.5 17.5"
            stroke="#FAF6F0"
            strokeWidth="1.7"
            strokeLinecap="round"
          />
          {/* Semicircular street-food base arc */}
          <path
            d="M6 23.5H26C24.5 27 20.8 29 16 29C11.2 29 7.5 27 6 23.5Z"
            fill="#A60D12"
          />
          <path
            d="M11 23.5C12.1 25.4 13.9 26.4 16 26.4C18.1 26.4 19.9 25.4 21 23.5H11Z"
            fill="#FAF6F0"
          />
        </svg>
      </span>
      <span className="flex flex-col leading-none">
        <span
          className={`font-[family-name:var(--font-display)] text-xl font-bold uppercase tracking-tight transition-colors ${
            tone === 'light'
              ? 'text-[#FAF6F0] group-hover:text-[var(--accent)]'
              : 'text-[var(--text)] group-hover:text-[var(--primary-text)]'
          }`}
        >
          {displayName}
        </span>
        {!compact && subtitle ? (
          <span
            className={`mt-0.5 hidden text-[11px] font-bold tracking-wide sm:inline ${
              tone === 'light' ? 'text-[#C7BBB2]' : 'text-[var(--text2)]'
            }`}
          >
            {subtitle}
          </span>
        ) : null}
      </span>
    </span>
  );
}
