'use client';

import React from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import { isLocale, type Locale } from '@/lib/i18n';

const ERROR_COPY: Record<
  Locale,
  { title: string; body: string; retry: string; home: string }
> = {
  uz: {
    title: 'Xizmat bilan aloqa uzildi',
    body: "Ma'lumotlarni yuklab bo'lmadi. Birozdan so'ng qayta urinib ko'ring.",
    retry: 'Qayta urinish',
    home: 'Bosh sahifa',
  },
  ru: {
    title: 'Соединение с сервисом прервано',
    body: 'Не удалось загрузить данные. Пожалуйста, попробуйте ещё раз чуть позже.',
    retry: 'Повторить',
    home: 'На главную',
  },
  en: {
    title: 'Service connection interrupted',
    body: 'Unable to load the latest data right now. Please try again in a moment.',
    retry: 'Try again',
    home: 'Go home',
  },
};

export default function LocaleError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const params = useParams<{ locale?: string }>();
  const locale: Locale = params?.locale && isLocale(params.locale) ? params.locale : 'uz';
  const copy = ERROR_COPY[locale];

  return (
    <div className="mx-auto flex max-w-xl flex-col items-center justify-center px-4 py-20 text-center">
      <div className="brand-card fc-animate-scale-in w-full space-y-4 rounded-3xl p-8">
        <span
          className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-[var(--primary)]/12 text-[var(--primary-text)]"
          aria-hidden="true"
        >
          <AlertTriangle className="h-7 w-7" />
        </span>
        <h1 className="text-2xl font-black text-[var(--text)]">{copy.title}</h1>
        <p className="text-sm leading-relaxed text-[var(--text2)]">{copy.body}</p>
        <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
          <button
            type="button"
            onClick={() => reset()}
            className="brand-gradient brand-shadow inline-flex cursor-pointer items-center gap-2 rounded-2xl px-5 py-2.5 text-sm font-black text-white transition-all hover:-translate-y-0.5 hover:brightness-105 active:scale-[0.97]"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            <span>{copy.retry}</span>
          </button>
          <Link
            href={`/${locale}`}
            className="rounded-2xl border border-[var(--border)] bg-[var(--card-bg)] px-5 py-2.5 text-sm font-extrabold text-[var(--text)] transition-colors hover:border-[var(--primary)]/45 hover:text-[var(--primary-text)]"
          >
            {copy.home}
          </Link>
        </div>
      </div>
    </div>
  );
}
