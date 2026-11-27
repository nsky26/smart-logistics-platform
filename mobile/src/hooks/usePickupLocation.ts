import { useCallback, useState } from "react";
import * as Location from "expo-location";
import { DeviceGPS } from "../types/shipment";

export function usePickupLocation() {
  const [isAtPickup, setIsAtPickup] = useState(true);
  const [gps, setGps] = useState<DeviceGPS | null>({
    lat: 16.3422,
    lng: 80.4914,
    accuracy_meters: 15,
    is_at_pickup_location: true,
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const captureLocation = useCallback(
    async (atPickupOverride?: boolean): Promise<DeviceGPS | null> => {
      const atPickup = atPickupOverride ?? isAtPickup;
      setLoading(true);
      setError(null);
      try {
        const perm = await Location.requestForegroundPermissionsAsync();
        if (perm.status !== "granted") {
          setError("Location permission denied; using saved workshop coordinates.");
          setLoading(false);
          return gps;
        }
        const pos = await Location.getCurrentPositionAsync({
          accuracy: Location.Accuracy.Balanced,
        });
        const captured: DeviceGPS = {
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
          accuracy_meters: Math.round(pos.coords.accuracy ?? 25),
          is_at_pickup_location: atPickup,
        };
        setGps(captured);
        setLoading(false);
        return captured;
      } catch (err) {
        setError(err instanceof Error ? err.message : "Unable to read GPS");
        setLoading(false);
        return gps;
      }
    },
    [gps, isAtPickup]
  );

  const toggleIsAtPickup = useCallback(
    (nextVal: boolean) => {
      setIsAtPickup(nextVal);
      if (gps) {
        setGps({ ...gps, is_at_pickup_location: nextVal });
      }
    },
    [gps]
  );

  return {
    isAtPickup,
    gps,
    loading,
    error,
    captureLocation,
    toggleIsAtPickup,
  };
}
