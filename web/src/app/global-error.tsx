'use client';

import React from 'react';

export default function GlobalError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="uz">
      <body className="flex min-h-screen items-center justify-center bg-[#F5F2ED] p-6 font-sans text-[#161211]">
        <div className="w-full max-w-md rounded-2xl border border-black/10 bg-white p-8 text-center shadow-sm">
          <h1 className="text-xl font-black tracking-tight">GUSTO</h1>
          <p className="mt-2 text-sm text-[#574C47]">
            Ma&apos;lumotlarni yuklashda xatolik yuz berdi. Qayta urinib ko&apos;ring.
          </p>
          <button
            type="button"
            onClick={() => reset()}
            className="mt-5 rounded-xl bg-[#A60D12] px-5 py-2.5 text-sm font-bold text-white transition-colors hover:bg-[#82090D]"
          >
            Qayta urinish
          </button>
        </div>
      </body>
    </html>
  );
}
