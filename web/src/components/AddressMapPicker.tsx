'use client';

import React, { useCallback, useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { Crosshair, Loader2, MapPin } from 'lucide-react';
import { checkDeliveryZone, DEFAULT_MAP_CENTER, reverseGeocodeNominatim, type DeliveryBranchGeoInput, type LatLng } from '@/lib/geo';
import { getCheckoutMessages } from '@/lib/checkoutI18n';
import type { Locale } from '@/lib/i18n';

const PIN_SVG = `<svg width="32" height="40" viewBox="0 0 32 40" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M16 0C7.163 0 0 7.163 0 16C0 27.2 14.5 39 15.118 39.495C15.635 39.91 16.365 39.91 16.882 39.495C17.5 39 32 27.2 32 16C32 7.163 24.837 0 16 0Z" fill="#A60D12"/><circle cx="16" cy="15.5" r="6" fill="#FFFFFF"/></svg>`;

export function AddressMapPicker({
  locale,
  value,
  branches,
  maxRadiusKm,
  onChange,
  onAddressResolved,
}: {
  locale: Locale;
  value: LatLng | null;
  branches?: DeliveryBranchGeoInput[];
  maxRadiusKm?: number;
  onChange: (coords: LatLng) => void;
  onAddressResolved: (address: string) => void;
}) {
  const t = getCheckoutMessages(locale);
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markerRef = useRef<L.Marker | null>(null);
  const geocodeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const geocodeAbortRef = useRef<AbortController | null>(null);

  const onChangeRef = useRef(onChange);
  const onAddressResolvedRef = useRef(onAddressResolved);

  const initialCenterRef = useRef<LatLng>(value || DEFAULT_MAP_CENTER);
  const initialHasPinRef = useRef<boolean>(Boolean(value));
  const applyCoordRef = useRef<(coords: LatLng, panMap?: boolean) => void>(() => {});

  useEffect(() => {
    onChangeRef.current = onChange;
    onAddressResolvedRef.current = onAddressResolved;
  }, [onChange, onAddressResolved]);

  const [locating, setLocating] = useState(false);
  const [geocoding, setGeocoding] = useState(false);
  const [geoError, setGeoError] = useState<string | null>(null);
  const [zoneError, setZoneError] = useState<string | null>(null);

  const scheduleReverseGeocode = useCallback(
    (coords: LatLng) => {
      if (geocodeTimerRef.current) {
        clearTimeout(geocodeTimerRef.current);
      }
      if (geocodeAbortRef.current) {
        geocodeAbortRef.current.abort();
      }
      setGeoError(null);
      setGeocoding(true);

      geocodeTimerRef.current = setTimeout(async () => {
        const controller = new AbortController();
        geocodeAbortRef.current = controller;
        const result = await reverseGeocodeNominatim(coords.lat, coords.lng, locale, controller.signal);
        if (controller.signal.aborted) return;
        setGeocoding(false);
        if (result.address) {
          onAddressResolvedRef.current(result.address);
        }
      }, 1150);
    },
    [locale],
  );

  const applyCoordinate = useCallback(
    (coords: LatLng, panMap = false) => {
      const zone = checkDeliveryZone(coords, branches, maxRadiusKm);
      if (!zone.allowed) {
        setZoneError(zone.reason || t.zoneBlockedError);
      } else {
        setZoneError(null);
      }

      if (markerRef.current) {
        markerRef.current.setLatLng([coords.lat, coords.lng]);
      }
      if (panMap && mapRef.current) {
        mapRef.current.setView([coords.lat, coords.lng], Math.max(mapRef.current.getZoom(), 16), {
          animate: true,
        });
      }
      onChangeRef.current(coords);
      scheduleReverseGeocode(coords);
    },
    [branches, maxRadiusKm, scheduleReverseGeocode, t.zoneBlockedError],
  );

  useEffect(() => {
    applyCoordRef.current = applyCoordinate;
  }, [applyCoordinate]);

  useEffect(() => {
    if (!mapContainerRef.current) return;
    const initial = initialCenterRef.current;
    const map = L.map(mapContainerRef.current, {
      center: [initial.lat, initial.lng],
      zoom: initialHasPinRef.current ? 16 : 13,
      zoomControl: true,
    });

    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a>',
    }).addTo(map);

    const icon = L.divIcon({
      html: PIN_SVG,
      className: 'foodcity-map-pin',
      iconSize: [32, 40],
      iconAnchor: [16, 40],
    });

    const marker = L.marker([initial.lat, initial.lng], {
      icon,
      draggable: true,
    }).addTo(map);

    marker.on('dragend', () => {
      const ll = marker.getLatLng();
      applyCoordRef.current({ lat: ll.lat, lng: ll.lng }, false);
    });

    map.on('click', (ev: L.LeafletMouseEvent) => {
      applyCoordRef.current({ lat: ev.latlng.lat, lng: ev.latlng.lng }, false);
    });

    mapRef.current = map;
    markerRef.current = marker;

    return () => {
      if (geocodeTimerRef.current) clearTimeout(geocodeTimerRef.current);
      if (geocodeAbortRef.current) geocodeAbortRef.current.abort();
      map.remove();
      mapRef.current = null;
      markerRef.current = null;
    };
  }, []);

  const handleUseMyLocation = () => {
    setGeoError(null);
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      setGeoError(t.geoUnsupportedError);
      return;
    }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        applyCoordinate(
          { lat: pos.coords.latitude, lng: pos.coords.longitude },
          true,
        );
      },
      () => {
        setLocating(false);
        setGeoError(t.geoDeniedError);
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 },
    );
  };

  return (
    <div className="fc-animate-fade-up space-y-2.5 rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="inline-flex items-center gap-1.5 text-xs font-bold text-[var(--text2)]">
          <MapPin className="h-3.5 w-3.5 text-[var(--primary)]" aria-hidden="true" />
          <span>{t.mapHint}</span>
        </p>

        <button
          type="button"
          onClick={handleUseMyLocation}
          disabled={locating}
          className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-[var(--border)] bg-[var(--card-bg)] px-3 py-1.5 text-xs font-extrabold text-[var(--text)] transition-all hover:border-[var(--primary)]/50 active:scale-95 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {locating ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--primary)]" aria-hidden="true" />
          ) : (
            <Crosshair className="h-3.5 w-3.5 text-[var(--primary)]" aria-hidden="true" />
          )}
          <span>{locating ? t.geolocatingLabel : t.useMyLocationBtn}</span>
        </button>
      </div>

      <div
        ref={mapContainerRef}
        className="relative isolate z-0 h-56 w-full overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--chip-bg)] sm:h-64"
        aria-label={t.mapAriaLabel}
      />

      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--text2)]">
        {value ? (
          <span className="tabular-nums">
            {value.lat.toFixed(5)}, {value.lng.toFixed(5)}
          </span>
        ) : (
          <span>—</span>
        )}
        {geocoding ? (
          <span className="inline-flex items-center gap-1 font-bold text-[var(--primary-text)]">
            <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
            <span>{t.resolvingAddress}</span>
          </span>
        ) : null}
      </div>

      {geoError ? (
        <p role="alert" className="text-xs font-bold text-[var(--primary-text)]">
          {geoError}
        </p>
      ) : null}
      {zoneError ? (
        <p role="alert" className="text-xs font-bold text-[var(--primary-text)]">
          {zoneError}
        </p>
      ) : null}
    </div>
  );
}
