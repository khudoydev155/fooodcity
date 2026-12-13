import React from 'react';
import Image from 'next/image';
import { cn } from '@/lib/cn';

export function BurgerMark({ className }: { className?: string }) {
  return (
    <div className={cn('brand-layer-mark', className)} aria-hidden="true">
      <span />
      <span />
      <span />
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
          className="brand-image-slot-image"
        />
      ) : (
        <BurgerMark className="brand-image-slot-mark" />
      )}
    </div>
  );
}
