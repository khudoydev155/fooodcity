import { describe, expect, it } from 'vitest';
import { checkDeliveryZone, haversineKm } from '@/lib/geo';

const branches = [
  {
    id: 'b-center',
    name_uz: 'Chorsu Markaz',
    latitude: 41.3267,
    longitude: 69.2345,
    radius_km: 5,
    is_active: true,
    delivery_enabled: true,
  },
  {
    id: 'b-yunusobod',
    name_uz: 'Yunusobod',
    latitude: 41.366,
    longitude: 69.286,
    radius_km: 8,
    is_active: true,
    delivery_enabled: true,
  },
];

describe('checkDeliveryZone (Haversine geofence)', () => {
  it('allows null coordinates and active branches without coordinates', () => {
    expect(checkDeliveryZone(null, branches).allowed).toBe(true);
    expect(checkDeliveryZone({ lat: 41.3, lng: 69.2 }, [{ name_uz: 'No GPS' }]).allowed).toBe(true);
  });

  it('allows addresses within nearest branch radius and reports distance', () => {
    const result = checkDeliveryZone({ lat: 41.3111, lng: 69.2797 }, branches, 15);
    expect(result.allowed).toBe(true);
    expect(result.distanceKm).toBeGreaterThan(0);
    expect(result.radiusKm).toBe(5);
  });

  it('rejects coordinates outside all branch delivery radii', () => {
    // Samarkand coordinates (~270km away from Tashkent branches)
    const result = checkDeliveryZone({ lat: 39.6542, lng: 66.9597 }, branches, 15);
    expect(result.allowed).toBe(false);
    expect(result.distanceKm).toBeGreaterThan(200);
    expect(result.reason).toContain('km');
  });

  it('rejects out-of-range latitude/longitude coordinates', () => {
    expect(checkDeliveryZone({ lat: 95, lng: 69.2 }, branches).allowed).toBe(false);
  });

  it('computes symmetric Haversine distances accurately', () => {
    const d1 = haversineKm({ lat: 41.3267, lng: 69.2345 }, { lat: 41.366, lng: 69.286 });
    const d2 = haversineKm({ lat: 41.366, lng: 69.286 }, { lat: 41.3267, lng: 69.2345 });
    expect(Math.abs(d1 - d2)).toBeLessThan(1e-6);
    expect(d1).toBeGreaterThan(5);
    expect(d1).toBeLessThan(8);
  });
});
