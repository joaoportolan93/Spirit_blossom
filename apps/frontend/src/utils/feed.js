const KNOWN_FEED_REASONS = new Set([
  "following",
  "recommended",
  "pinned",
  "explore",
  "hashtag_affinity",
  "saved_by_following",
  "new_author",
]);

/**
 * Preserva a ordem exata retornada por `/api/feed/for-you/` ao combinar os itens
 * skeleton com os posts hidratados de `/api/posts/batch/`, descartando posts ausentes.
 */
export function mergeHydratedFeedItems(rawItems, hydratedPosts) {
  if (!Array.isArray(rawItems) || !Array.isArray(hydratedPosts) || rawItems.length === 0) {
    return [];
  }

  const byId = new Map();
  for (const post of hydratedPosts) {
    if (post && post.id !== undefined && post.id !== null) {
      byId.set(String(post.id), post);
    }
  }

  const merged = [];
  for (const raw of rawItems) {
    const rawId = raw?.post_id ?? raw?.id;
    if (rawId === undefined || rawId === null) continue;
    const post = byId.get(String(rawId));
    if (!post) continue;
    merged.push({
      ...post,
      feed_reason: raw.reason ?? null,
      feed_explanation: raw.explanation ?? null,
      feed_cursor: raw.cursor ?? null,
    });
  }
  return merged;
}

/**
 * Resolve chave e parâmetros de i18n para o selo discreto do `FeedReason`.
 * Motivo desconhecido ou `hashtag_affinity` sem parâmetro retornam `null` (FD3).
 */
export function getFeedReasonKey(reason, explanation = null) {
  if (typeof reason !== "string" || !KNOWN_FEED_REASONS.has(reason)) {
    return null;
  }
  if (reason === "hashtag_affinity") {
    if (typeof explanation !== "string") return null;
    const cleanTag = explanation.trim().replace(/^#+/, "");
    if (!cleanTag) return null;
    return { key: "feed.reason.hashtag_affinity", params: { tag: cleanTag } };
  }
  return { key: `feed.reason.${reason}`, params: {} };
}
