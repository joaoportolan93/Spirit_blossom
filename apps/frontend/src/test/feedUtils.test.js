import { describe, it, expect } from "vitest";
import { mergeHydratedFeedItems, getFeedReasonKey } from "../utils/feed";

describe("utils/feed (S1)", () => {
  it("1. Preserva ordem exata de /for-you/, anexa metadados e descarta posts ausentes na hidratação", () => {
    const rawItems = [
      { post_id: "p-3", reason: "hashtag_affinity", explanation: "arte", cursor: "c-3" },
      { post_id: "p-missing", reason: "recommended", cursor: "c-miss" },
      { post_id: "p-1", reason: "following", cursor: "c-1" },
      { post_id: "p-2", reason: "new_author", explanation: null, cursor: null },
    ];
    const hydratedPosts = [
      { id: "p-1", content_text: "Post 1" },
      { id: "p-2", content_text: "Post 2" },
      { id: "p-3", content_text: "Post 3" },
    ];

    const merged = mergeHydratedFeedItems(rawItems, hydratedPosts);
    expect(merged.map((p) => p.id)).toEqual(["p-3", "p-1", "p-2"]);
    expect(merged[0]).toMatchObject({
      id: "p-3",
      feed_reason: "hashtag_affinity",
      feed_explanation: "arte",
      feed_cursor: "c-3",
    });
    expect(merged[1]).toMatchObject({
      id: "p-1",
      feed_reason: "following",
      feed_explanation: null,
      feed_cursor: "c-1",
    });
    expect(merged[2]).toMatchObject({
      id: "p-2",
      feed_reason: "new_author",
      feed_explanation: null,
      feed_cursor: null,
    });
  });

  it("2. Trata entradas nulas ou vazias com segurança em mergeHydratedFeedItems", () => {
    expect(mergeHydratedFeedItems(null, null)).toEqual([]);
    expect(mergeHydratedFeedItems([], [{ id: "p-1" }])).toEqual([]);
    expect(mergeHydratedFeedItems([{ reason: "following" }], [{ id: "p-1" }])).toEqual([]);
    expect(mergeHydratedFeedItems([{ post_id: "p-1" }], [null, {}])).toEqual([]);
  });

  it("3. getFeedReasonKey resolve os 7 motivos conhecidos e ignora desconhecidos/incompletos", () => {
    expect(getFeedReasonKey("following")).toEqual({ key: "feed.reason.following", params: {} });
    expect(getFeedReasonKey("recommended")).toEqual({ key: "feed.reason.recommended", params: {} });
    expect(getFeedReasonKey("pinned")).toEqual({ key: "feed.reason.pinned", params: {} });
    expect(getFeedReasonKey("explore")).toEqual({ key: "feed.reason.explore", params: {} });
    expect(getFeedReasonKey("saved_by_following")).toEqual({
      key: "feed.reason.saved_by_following",
      params: {},
    });
    expect(getFeedReasonKey("new_author")).toEqual({ key: "feed.reason.new_author", params: {} });
    expect(getFeedReasonKey("hashtag_affinity", "#Python")).toEqual({
      key: "feed.reason.hashtag_affinity",
      params: { tag: "Python" },
    });

    // explanation ausente para hashtag_affinity ou reason desconhecido -> null
    expect(getFeedReasonKey("hashtag_affinity")).toBeNull();
    expect(getFeedReasonKey("hashtag_affinity", "   ")).toBeNull();
    expect(getFeedReasonKey("unknown_reason")).toBeNull();
    expect(getFeedReasonKey(null)).toBeNull();
    expect(getFeedReasonKey("")).toBeNull();
  });
});
