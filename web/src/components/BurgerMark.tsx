import React from 'react';
import Image from 'next/image';
import { cn } from '@/lib/cn';

export function BurgerMark({ className }: { className?: string }) {
  return (
    <div className={cn('brand-layer-mark', className)} aria-hidden="true">
      <svg
        viewBox="0 0 180 180"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="h-full w-full"
      >
        {/* Grill flame geometry */}
        <path
          d="M92 14C102 44 126 58 130 88C134 114 118 136 92 142C65 136 50 114 54 88C57 72 64 59 72 50C70 64 76 74 84 78C80 56 84 32 92 14Z"
          fill="currentColor"
          fillOpacity="0.18"
        />
        <path
          d="M91 32C98 54 114 66 117 88C120 107 109 124 91 128C72 124 61 107 64 88C66 76 71 67 77 60C76 70 80 78 86 81C83 64 86 46 91 32Z"
          fill="var(--accent)"
          fillOpacity="0.88"
        />
        {/* Horizontal grill divider & tapering dots */}
        <line x1="20" y1="138" x2="160" y2="138" stroke="currentColor" strokeOpacity="0.35" strokeWidth="3" strokeLinecap="round" />
        <circle cx="38" cy="126" r="5" fill="var(--accent)" fillOpacity="0.7" />
        <circle cx="24" cy="126" r="3.2" fill="var(--accent)" fillOpacity="0.5" />
        <circle cx="142" cy="126" r="5" fill="var(--accent)" fillOpacity="0.7" />
        <circle cx="156" cy="126" r="3.2" fill="var(--accent)" fillOpacity="0.5" />
        {/* Semicircular street-food crest arc */}
        <path
          d="M36 146H144C136 164 115 174 90 174C65 174 44 164 36 146Z"
          fill="currentColor"
          fillOpacity="0.22"
        />
      </svg>
    </div>
  );
}

export function BrandImageSlot({
  src,
  alt = '',
  kind,
  className,
}: {
  src?: string;
  alt?: string;
  kind: 'branch' | 'team';
  className?: string;
}) {
  return (
    <div
      className={cn('brand-image-slot', `brand-image-slot-${kind}`, className)}
      aria-hidden={src ? undefined : true}
    >
      {src ? (
        <Image
          src={src}
          alt={alt}
          fill
          unoptimized
          sizes="(max-width: 700px) 100vw, 40vw"
          className={cn(
            'brand-image-slot-image',
            kind === 'team' ? 'object-contain bg-white p-4 sm:p-6' : '',
          )}
        />
      ) : (
        <BurgerMark className="brand-image-slot-mark" />
      )}
    </div>
  );
}
