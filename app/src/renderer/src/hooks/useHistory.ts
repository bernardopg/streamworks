import { useState, useEffect, useCallback } from "react";
import type { Channel } from "@/types";

const KEY = "iptv_history_v1";
const MAX = 20;

function load(): Channel[] {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "[]");
  } catch {
    return [];
  }
}

export function useHistory() {
  const [history, setHistory] = useState<Channel[]>(load);

  useEffect(() => {
    localStorage.setItem(KEY, JSON.stringify(history));
  }, [history]);

  const push = useCallback((channel: Channel) => {
    setHistory((prev) =>
      [channel, ...prev.filter((c) => c.id !== channel.id)].slice(0, MAX),
    );
  }, []);

  const remove = useCallback((id: string) => {
    setHistory((prev) => prev.filter((c) => c.id !== id));
  }, []);

  const clear = useCallback(() => {
    setHistory([]);
  }, []);

  return { history, push, remove, clear };
}
