import React from 'react';

export function ClickLogo({ size = 34 }: { size?: number }) {
  return (
    <img
      src="/images/click-logo.svg"
      alt="Click"
      width={Math.round(size * 157 / 40)}
      height={size}
      style={{ maxWidth: '100%', objectFit: 'contain', background: '#fff', borderRadius: 4, padding: '2px 4px', boxSizing: 'content-box' }}
    />
  );
}

export function PaymeLogo({ size = 34 }: { size?: number }) {
  return (
    <img
      src="/images/payme-logo.png"
      alt="Payme"
      width={Math.round(size * 107 / 36)}
      height={size}
      style={{ maxWidth: '100%', objectFit: 'contain', background: '#fff', borderRadius: 4, padding: '2px 4px', boxSizing: 'content-box' }}
    />
  );
}

export function CashLogo({ size = 34, label = 'Cash' }: { size?: number; label?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 44 44" fill="none" aria-label={label} role="img">
      <defs>
        <linearGradient id="fcCashGrad" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#FFB800" />
          <stop offset="100%" stopColor="#E69500" />
        </linearGradient>
      </defs>
      <rect width="44" height="44" rx="12" fill="url(#fcCashGrad)" />
      <rect x="9.5" y="14" width="25" height="16" rx="3.5" stroke="#FFFFFF" strokeWidth="2.2" />
      <circle cx="22" cy="22" r="3.8" stroke="#FFFFFF" strokeWidth="2.2" />
      <path d="M12.5 18H14M30 26H31.5" stroke="#FFFFFF" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}
