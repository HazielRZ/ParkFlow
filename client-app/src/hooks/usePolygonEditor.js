import { useCallback, useEffect, useMemo, useState } from "react";
import { polygonsIntersect, polygonArea } from "../utils/polygonGeometry.js";

export function usePolygonEditor(initialSpots = []) {
  const [spots, setSpots] = useState(initialSpots);
  const [selectedSpotId, setSelectedSpotId] = useState(initialSpots[0]?.spot_id || null);

  useEffect(() => {
    if (!spots.some((spot) => spot.spot_id === selectedSpotId)) {
      setSelectedSpotId(spots[0]?.spot_id || null);
    }
  }, [spots, selectedSpotId]);

  const selectedSpot = useMemo(
    () => spots.find((spot) => spot.spot_id === selectedSpotId) || null,
    [spots, selectedSpotId],
  );

  const addSpot = useCallback(() => {
    const number = spots.length + 1;
    const spot = {
      spot_id: `poly-${Date.now()}`,
      slot_name: `A-${String(number).padStart(2, "0")}`,
      vertices: [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2]],
      normalized: true,
    };
    setSpots((current) => [...current, spot]);
    setSelectedSpotId(spot.spot_id);
  }, [spots.length]);

  const updateSpot = useCallback((spotId, patch) => {
    setSpots((current) =>
      current.map((spot) => (spot.spot_id === spotId ? { ...spot, ...patch } : spot)),
    );
  }, []);

  const removeSpot = useCallback((spotId) => {
    setSpots((current) => {
      const next = current.filter((spot) => spot.spot_id !== spotId);
      setSelectedSpotId(next[0]?.spot_id || null);
      return next;
    });
  }, []);

  const validationError = useMemo(() => {
    if (spots.length < 1) return "Agrega al menos un cajón";
    if (spots.length > 200) return "Máximo 200 cajones";
    const ids = spots.map((spot) => spot.spot_id);
    if (new Set(ids).size !== ids.length) return "Los spot_id deben ser únicos";

    for (const spot of spots) {
      if (spot.vertices.length < 3) return `El cajón ${spot.slot_name} necesita 3 vértices`;
      if (spot.vertices.length > 64) return `El cajón ${spot.slot_name} excede 64 vértices`;
      if (polygonArea(spot.vertices) <= 1e-8) return `El cajón ${spot.slot_name} tiene área cero`;
      if (spot.vertices.some(([x, y]) => x < 0 || x > 1 || y < 0 || y > 1)) {
        return `El cajón ${spot.slot_name} tiene coordenadas fuera de [0,1]`;
      }
    }
    for (let i = 0; i < spots.length; i += 1) {
      for (let j = i + 1; j < spots.length; j += 1) {
        if (polygonsIntersect(spots[i].vertices, spots[j].vertices)) {
          return `${spots[i].slot_name} se solapa con ${spots[j].slot_name}`;
        }
      }
    }
    return null;
  }, [spots]);

  return {
    spots,
    setSpots,
    selectedSpot,
    selectedSpotId,
    setSelectedSpotId,
    addSpot,
    updateSpot,
    removeSpot,
    validationError,
  };
}
