export function sanitizeHttpUrl(raw?: string | null, allowRelative = false): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (allowRelative && trimmed.startsWith('/') && !trimmed.startsWith('//')) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
      return parsed.toString();
    }
    return null;
  } catch {
    return null;
  }
}

export function safeCssUrl(raw?: string | null, allowBlob = false): string | undefined {
  if (!raw) return undefined;
  const trimmed = raw.trim();
  const isBlob = allowBlob && trimmed.startsWith('blob:');
  const safe = isBlob ? trimmed : sanitizeHttpUrl(trimmed, true);
  if (!safe) return undefined;
  const escaped = safe.replace(/["'()\\\r\n]/g, (ch) => `\\${ch}`);
  return `url("${escaped}")`;
}

export function safeMapsCoordUrl(lat: unknown, lon: unknown): string {
  const latNum = Number(lat);
  const lonNum = Number(lon);
  if (!Number.isFinite(latNum) || !Number.isFinite(lonNum)) return '';
  if (latNum < -90 || latNum > 90 || lonNum < -180 || lonNum > 180) return '';
  return `https://maps.google.com/?q=${encodeURIComponent(`${latNum},${lonNum}`)}`;
}

export function safeTelHref(raw?: string | null): string | null {
  if (!raw) return null;
  const cleaned = raw.trim().replace(/[^\d+]/g, '');
  return cleaned.length >= 5 ? `tel:${cleaned}` : null;
}
