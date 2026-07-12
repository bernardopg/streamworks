import { useState, useEffect, useCallback } from "react";
import type { Channel } from "@/types";

const KEY = "iptv_favorites_v1";

function load(): Channel[] {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "[]");
  } catch {
    return [];
  }
}

export function useFavorites() {
  const [favorites, setFavorites] = useState<Channel[]>(load);

  useEffect(() => {
    localStorage.setItem(KEY, JSON.stringify(favorites));
  }, [favorites]);

  const toggle = useCallback((channel: Channel) => {
    setFavorites((prev) => {
      const has = prev.some((c) => c.id === channel.id);
      return has ? prev.filter((c) => c.id !== channel.id) : [channel, ...prev];
    });
  }, []);

  const isFavorite = useCallback(
    (id: string) => favorites.some((c) => c.id === id),
    [favorites],
  );

  return { favorites, toggle, isFavorite };
}
