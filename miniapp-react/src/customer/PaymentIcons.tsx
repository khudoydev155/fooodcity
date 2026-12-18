import React from 'react';

/**
 * Click rasmiy logotipi (vektor SVG)
 */
export function ClickLogo({ size = 36, className = '' }: { size?: number; className?: string }) {
  return (
    <img
      src="/images/click-logo.svg"
      alt="Click"
      width={Math.round(size * 157 / 40)}
      height={size}
      className={className}
      style={{ maxWidth: '100%', objectFit: 'contain', background: '#fff', borderRadius: 4, padding: '2px 4px', boxSizing: 'content-box' }}
    >
    />
  );
}

/**
 * Payme rasmiy logotipi (vektor SVG)
 */
export function PaymeLogo({ size = 36, className = '' }: { size?: number; className?: string }) {
  return (
    <img
      src="/images/payme-logo.png"
      alt="Payme"
      width={Math.round(size * 107 / 36)}
      height={size}
      className={className}
      style={{ maxWidth: '100%', objectFit: 'contain', background: '#fff', borderRadius: 4, padding: '2px 4px', boxSizing: 'content-box' }}
    >
    />
  );
}

/**
 * Naqd pul (Cash) chiroyli vektor belgisi
 */
export function CashLogo({ size = 36, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 44 44"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-label="Naqd pul"
    >
      <defs>
        <linearGradient id="cashGrad" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#FFB800" />
          <stop offset="100%" stopColor="#E69500" />
        </linearGradient>
      </defs>
      <rect width="44" height="44" rx="12" fill="url(#cashGrad)" />
      <rect x="0.5" y="0.5" width="43" height="43" rx="11.5" stroke="rgba(255,255,255,0.25)" strokeWidth="1" />
      {/* Banknota va tangalar vektori */}
      <rect x="9.5" y="14" width="25" height="16" rx="3.5" stroke="#FFFFFF" strokeWidth="2.2" fill="none" />
      <circle cx="22" cy="22" r="3.8" stroke="#FFFFFF" strokeWidth="2.2" fill="none" />
      <path d="M12.5 18H14M30 26H31.5" stroke="#FFFFFF" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}
