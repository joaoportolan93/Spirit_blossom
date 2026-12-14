import { useCallback, useEffect, useRef } from "react";
import { getCsrfTokenFromCookie, recordFeedImpressions } from "../services/api";

const IMPRESSION_THRESHOLD = 0.5;
const IMPRESSION_DWELL_MS = 1000;
const IMPRESSION_DEBOUNCE_MS = 800;
const MAX_BATCH_SIZE = 50;
const MAX_KEEPALIVE_BYTES = 60000;

function isDocumentVisible() {
  return typeof document === "undefined" || document.visibilityState === "visible";
}

function buildKeepaliveChunks(items) {
  const chunks = [];
  let current = [];
  for (const item of items) {
    const candidate = [...current, item];
    const bodyBytes = JSON.stringify({ items: candidate }).length;
    if (
      current.length > 0 &&
      (candidate.length > MAX_BATCH_SIZE || bodyBytes > MAX_KEEPALIVE_BYTES)
    ) {
      chunks.push(current);
      current = [item];
    } else {
      current = candidate;
    }
  }
  if (current.length > 0) {
    chunks.push(current);
  }
  return chunks;
}

/**
 * Rastreia impressões qualificadas (visível >= 50% por >= 1s com aba ativa).
 * FD1 fail-closed: só observa e envia quando `enabled === true`.
 */
export function useFeedImpressions({ enabled = false, source = "for_you" } = {}) {
  const isActive = enabled === true;

  const enabledRef = useRef(isActive);
  const sourceRef = useRef(source);
  enabledRef.current = isActive;
  sourceRef.current = source;

  const observerRef = useRef(null);
  const postNodesRef = useRef(new Map());
  const nodeMetaRef = useRef(new Map());
  const timersRef = useRef(new Map());
  const seenIdsRef = useRef(new Set());
  const queueRef = useRef([]);
  const debounceTimerRef = useRef(null);

  const clearDwellTimer = useCallback((postId) => {
    const tid = timersRef.current.get(postId);
    if (tid !== undefined) {
      clearTimeout(tid);
      timersRef.current.delete(postId);
    }
  }, []);

  const clearAllDwellTimers = useCallback(() => {
    for (const tid of timersRef.current.values()) {
      clearTimeout(tid);
    }
    timersRef.current.clear();
  }, []);

  const flushQueue = useCallback(() => {
    if (debounceTimerRef.current !== null) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    if (!enabledRef.current || queueRef.current.length === 0) {
      queueRef.current.length = 0;
      return;
    }
    const batch = queueRef.current.splice(0);
    // Não recoloca itens na fila em caso de 400/429/rede para impedir loop de reenvio.
    recordFeedImpressions(batch).catch(() => {});
  }, []);

  const flushKeepalive = useCallback(() => {
    if (debounceTimerRef.current !== null) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    if (!enabledRef.current || queueRef.current.length === 0 || typeof fetch !== "function") {
      queueRef.current.length = 0;
      return;
    }
    const pending = queueRef.current.splice(0);
    const chunks = buildKeepaliveChunks(pending);
    const csrfToken = getCsrfTokenFromCookie();

    for (const chunk of chunks) {
      const headers = { "Content-Type": "application/json" };
      if (csrfToken) {
        headers["X-CSRFToken"] = csrfToken;
      }
      fetch("/api/feed/impressions/", {
        method: "POST",
        credentials: "include",
        keepalive: true,
        headers,
        body: JSON.stringify({ items: chunk }),
      }).catch(() => {});
    }
  }, []);

  const scheduleFlush = useCallback(() => {
    if (queueRef.current.length >= MAX_BATCH_SIZE) {
      flushQueue();
      return;
    }
    if (debounceTimerRef.current !== null) {
      clearTimeout(debounceTimerRef.current);
    }
    debounceTimerRef.current = setTimeout(() => {
      debounceTimerRef.current = null;
      flushQueue();
    }, IMPRESSION_DEBOUNCE_MS);
  }, [flushQueue]);

  useEffect(() => {
    if (!isActive) {
      clearAllDwellTimers();
      queueRef.current.length = 0;
      if (debounceTimerRef.current !== null) {
        clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
      if (observerRef.current) {
        observerRef.current.disconnect();
        observerRef.current = null;
      }
      return undefined;
    }

    if (typeof IntersectionObserver !== "undefined") {
      const observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            const meta = nodeMetaRef.current.get(entry.target);
            if (!meta) continue;
            const key = String(meta.postId);
            const ratioOk =
              entry.intersectionRatio === undefined || entry.intersectionRatio >= IMPRESSION_THRESHOLD;
            const visibleNow =
              Boolean(entry.isIntersecting) && ratioOk && isDocumentVisible() && enabledRef.current;

            if (!visibleNow) {
              clearDwellTimer(key);
              continue;
            }
            if (seenIdsRef.current.has(key) || timersRef.current.has(key)) {
              continue;
            }

            const timerId = setTimeout(() => {
              timersRef.current.delete(key);
              if (!enabledRef.current || !isDocumentVisible() || seenIdsRef.current.has(key)) {
                return;
              }
              seenIdsRef.current.add(key);
              queueRef.current.push({
                post_id: key,
                source: sourceRef.current,
                reason: String(meta.reason || "").slice(0, 32),
                position: Math.max(0, Number(meta.position) || 0),
                qualified: true,
              });
              scheduleFlush();
            }, IMPRESSION_DWELL_MS);

            timersRef.current.set(key, timerId);
          }
        },
        { threshold: IMPRESSION_THRESHOLD }
      );

      observerRef.current = observer;
      for (const node of postNodesRef.current.values()) {
        observer.observe(node);
      }
    }

    const handleVisibilityChange = () => {
      if (document.visibilityState === "hidden") {
        clearAllDwellTimers();
        flushKeepalive();
      }
    };

    const handlePageHide = () => {
      clearAllDwellTimers();
      flushKeepalive();
    };

    document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("pagehide", handlePageHide);

    return () => {
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      window.removeEventListener("pagehide", handlePageHide);
      clearAllDwellTimers();
      if (debounceTimerRef.current !== null) {
        clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
      if (observerRef.current) {
        observerRef.current.disconnect();
        observerRef.current = null;
      }
    };
  }, [isActive, clearAllDwellTimers, clearDwellTimer, flushKeepalive, scheduleFlush]);

  const getImpressionRef = useCallback(
    ({ postId, reason = "", position = 0 }) =>
      (node) => {
        if (postId === undefined || postId === null) return;
        const key = String(postId);
        const existingNode = postNodesRef.current.get(key);

        if (!node) {
          if (existingNode) {
            observerRef.current?.unobserve(existingNode);
            nodeMetaRef.current.delete(existingNode);
            postNodesRef.current.delete(key);
          }
          clearDwellTimer(key);
          return;
        }

        if (existingNode && existingNode !== node) {
          observerRef.current?.unobserve(existingNode);
          nodeMetaRef.current.delete(existingNode);
        }

        postNodesRef.current.set(key, node);
        nodeMetaRef.current.set(node, { postId: key, reason, position });

        if (enabledRef.current && observerRef.current && existingNode !== node) {
          observerRef.current.observe(node);
        }
      },
    [clearDwellTimer]
  );

  return { getImpressionRef, flushKeepalive };
}
