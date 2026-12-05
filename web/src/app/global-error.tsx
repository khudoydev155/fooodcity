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
      <body className="flex min-h-screen items-center justify-center bg-white p-6 font-sans text-[#171C20]">
        <div className="w-full max-w-md rounded-3xl border border-black/10 p-8 text-center shadow-sm">
          <h1 className="text-xl font-black">Food City</h1>
          <p className="mt-2 text-sm text-[#737A80]">
            Ma&apos;lumotlarni yuklashda xatolik yuz berdi. Qayta urinib ko&apos;ring.
          </p>
          <button
            type="button"
            onClick={() => reset()}
            className="mt-5 rounded-2xl bg-[#F32227] px-5 py-2.5 text-sm font-bold text-white"
          >
            Qayta urinish
          </button>
        </div>
      </body>
    </html>
  );
}
