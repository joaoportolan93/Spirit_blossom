import { useState, useEffect, useCallback, useContext, useRef } from "react";
import { useLocation, Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { FeedTabs } from "../components/FeedTabs";
import { PostComposer } from "../components/PostComposer";
import { PostCard } from "../components/PostCard";
import { TrendingTopicsCard } from "../components/TrendingTopicsCard";
import { FollowSuggestions } from "../components/FollowSuggestions";
import { AuthContext } from "../hooks/useAuth";
import { useFeedImpressions } from "../hooks/useFeedImpressions";
import { APP_NAME } from "../config/brand";
import {
  api,
  hydrateFeedPosts,
  getForYouFeed,
  createFeedFeedback,
  deleteFeedFeedback,
} from "../services/api";
import { mergeHydratedFeedItems } from "../utils/feed";
import { PenSquare, X } from "lucide-react";

/** Sidebar direita minimalista: hashtags em alta + sugestões + footer (sticky no scroll) */
function RightSidebar({ isAuthenticated }) {
  const { t } = useTranslation();

  return (
    <aside
      className="w-72 shrink-0 py-6 pr-4 space-y-5 hidden xl:block xl:sticky xl:top-6 self-start"
      aria-label={t("explore.trending_tags")}
    >
      {isAuthenticated && <TrendingTopicsCard limit={6} />}
      {isAuthenticated && <FollowSuggestions limit={5} />}
      <p className="text-[11px] text-zinc-500 px-1 leading-relaxed">
        <Link to="/privacy" className="hover:text-zinc-300 hover:underline transition">
          {t("legal.privacy_link")}
        </Link>
        {" · "}
        <Link to="/terms" className="hover:text-zinc-300 hover:underline transition">
          {t("legal.terms_link")}
        </Link>
        <br />© 2026 {APP_NAME}
      </p>
    </aside>
  );
}

/**
 * Busca o feed "Seguindo" — apenas posts de quem o usuário segue.
 * Endpoint correto: /api/feed/following/ (backend get_following_feed)
 */
async function fetchFollowingFeed(cursor = null) {
  const url = cursor ? `/api/feed/following/?cursor=${cursor}` : "/api/feed/following/";
  const res = await api.get(url);

  if (Array.isArray(res.data)) {
    const items = res.data;
    const nextCursor = items.length === 20 ? items[items.length - 1].id : null;
    return { items, nextCursor };
  }

  const posts = await hydrateFeedPosts(res.data?.items || []);
  return { items: posts, nextCursor: res.data?.next_cursor || null };
}

/** Busca e hidrata o feed algorítmico "Para você" mantendo a ordem de /api/feed/for-you/. */
async function fetchForYouFeed(cursor = null, signal = undefined) {
  const data = await getForYouFeed({ cursor, signal });

  if (Array.isArray(data)) {
    if (data.length === 0) {
      return { items: [], nextCursor: null };
    }
    if (data[0]?.content_text !== undefined || data[0]?.author !== undefined) {
      return { items: data, nextCursor: null };
    }
    const hydrated = await hydrateFeedPosts(data, { signal });
    return { items: mergeHydratedFeedItems(data, hydrated), nextCursor: null };
  }

  const rawItems = data?.items || [];
  const hydrated = await hydrateFeedPosts(rawItems, { signal });
  return {
    items: mergeHydratedFeedItems(rawItems, hydrated),
    nextCursor: data?.next_cursor || null,
  };
}

export function Feed() {
  const { t } = useTranslation();
  const location = useLocation();
  const auth = useContext(AuthContext);
  const isAuthenticated = Boolean(auth?.user);
  // FD1 fail-closed: só coleta impressões quando algorithmic_feed_enabled === true.
  const impressionsEnabled = isAuthenticated && auth?.user?.algorithmic_feed_enabled === true;
  const isOptedOut = isAuthenticated && auth?.user?.algorithmic_feed_enabled === false;
  const showForYouTab = !isOptedOut;

  const [activeTab, setActiveTab] = useState("following");
  const [isComposerOpen, setIsComposerOpen] = useState(false);

  // Estado da aba "Seguindo"
  const [followingPosts, setFollowingPosts] = useState([]);
  const [followingCursor, setFollowingCursor] = useState(null);
  const [followingLoading, setFollowingLoading] = useState(true);
  const [followingLoadingMore, setFollowingLoadingMore] = useState(false);

  // Estado da aba "Para você"
  const [forYouPosts, setForYouPosts] = useState([]);
  const [forYouCursor, setForYouCursor] = useState(null);
  const [forYouLoading, setForYouLoading] = useState(false);
  const [forYouLoadingMore, setForYouLoadingMore] = useState(false);
  const [forYouLoaded, setForYouLoaded] = useState(false);
  const forYouAbortRef = useRef(null);
  const forYouRequestIdRef = useRef(0);

  // Toast de feedback ("Ajuste salvo · Desfazer" / FD4 / erro)
  const [toast, setToast] = useState(null);
  const toastTimerRef = useRef(null);

  const { getImpressionRef } = useFeedImpressions({
    enabled: impressionsEnabled,
    source: activeTab,
  });


  // Escuta evento customizado disparado pela Sidebar
  useEffect(() => {
    const handleOpen = () => setIsComposerOpen(true);
    window.addEventListener("spirit-open-composer", handleOpen);
    return () => window.removeEventListener("spirit-open-composer", handleOpen);
  }, []);

  // Abre modal se veio de redirecionamento com state.openComposer
  useEffect(() => {
    if (location.state?.openComposer) {
      setIsComposerOpen(true);
      window.history.replaceState({}, document.title);
    }
  }, [location.state]);

  const loadFollowing = useCallback(async (cursor = null) => {
    try {
      const { items, nextCursor } = await fetchFollowingFeed(cursor);
      if (cursor) {
        setFollowingPosts((prev) => [...prev, ...items]);
      } else {
        setFollowingPosts(items);
      }
      setFollowingCursor(nextCursor);
    } catch {
      // silêncio
    } finally {
      setFollowingLoading(false);
      setFollowingLoadingMore(false);
    }
  }, []);

  useEffect(() => {
    loadFollowing();
  }, [loadFollowing]);

  useEffect(() => {
    if (isOptedOut && activeTab === "for_you") {
      forYouAbortRef.current?.abort();
      setActiveTab("following");
    }
  }, [isOptedOut, activeTab]);

  useEffect(() => {
    return () => {
      forYouAbortRef.current?.abort();
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
  }, []);

  const showToast = useCallback((nextToast) => {
    if (toastTimerRef.current) {
      clearTimeout(toastTimerRef.current);
    }
    setToast(nextToast);
    toastTimerRef.current = setTimeout(() => {
      setToast(null);
    }, 8000);
  }, []);

  const loadForYou = useCallback(async (cursor = null) => {
    forYouAbortRef.current?.abort();
    const controller = new AbortController();
    forYouAbortRef.current = controller;
    const requestId = ++forYouRequestIdRef.current;

    try {
      const { items, nextCursor } = await fetchForYouFeed(cursor, controller.signal);
      if (controller.signal.aborted || requestId !== forYouRequestIdRef.current) {
        return;
      }
      if (cursor) {
        setForYouPosts((prev) => [...prev, ...items]);
      } else {
        setForYouPosts(items);
      }
      setForYouCursor(nextCursor);
      setForYouLoaded(true);
    } catch {
      // silêncio (inclui AbortError)
    } finally {
      if (requestId === forYouRequestIdRef.current) {
        setForYouLoading(false);
        setForYouLoadingMore(false);
      }
    }
  }, []);

  const handleTabChange = (tab) => {
    setActiveTab(tab);
    if (tab !== "for_you") {
      forYouAbortRef.current?.abort();
      return;
    }
    if (!forYouLoaded) {
      setForYouLoading(true);
      loadForYou();
    }
  };

  const handleFeedAction = useCallback(
    async ({ feedbackType, post }) => {
      const targetTab = activeTab;
      const currentList = targetTab === "for_you" ? forYouPosts : followingPosts;
      const originalIndex = currentList.findIndex((item) => item.id === post.id);
      const removedItem = originalIndex >= 0 ? currentList[originalIndex] : post;

      try {
        const res = await createFeedFeedback({
          feedback_type: feedbackType,
          post_id: post.id,
          value: "",
        });

        const setter = targetTab === "for_you" ? setForYouPosts : setFollowingPosts;
        setter((prev) => prev.filter((item) => item.id !== post.id));

        showToast({
          kind: "success",
          message: t("feed.feedback_saved"),
          feedbackId: res?.id ?? null,
          item: removedItem,
          index: originalIndex >= 0 ? originalIndex : 0,
          tab: targetTab,
          authorInNetwork: Boolean(res?.author_in_network) && feedbackType !== "less_author",
          authorUsername: post.author?.username || null,
          pendingUndo: false,
        });
      } catch {
        showToast({
          kind: "error",
          message: t("feed.feedback_error"),
        });
      }
    },
    [activeTab, forYouPosts, followingPosts, showToast, t]
  );

  const handleUndoToast = async () => {
    if (!toast?.feedbackId || toast.pendingUndo) return;
    const snapshot = toast;
    setToast((prev) => (prev ? { ...prev, pendingUndo: true } : prev));
    try {
      await deleteFeedFeedback(snapshot.feedbackId);
      const setter = snapshot.tab === "for_you" ? setForYouPosts : setFollowingPosts;
      setter((prev) => {
        if (prev.some((p) => p.id === snapshot.item.id)) return prev;
        const idx = Math.max(0, Math.min(snapshot.index, prev.length));
        const next = [...prev];
        next.splice(idx, 0, snapshot.item);
        return next;
      });
      setToast(null);
    } catch {
      showToast({
        kind: "error",
        message: t("feed.undo_error"),
      });
    }
  };

  const handleToastLessAuthor = async () => {
    if (!toast?.item || toast.pendingUndo) return;
    const snapshot = toast;
    setToast((prev) => (prev ? { ...prev, pendingUndo: true } : prev));
    try {
      const res = await createFeedFeedback({
        feedback_type: "less_author",
        post_id: snapshot.item.id,
        value: "",
      });
      showToast({
        kind: "success",
        message: t("feed.feedback_saved"),
        feedbackId: res?.id ?? null,
        item: snapshot.item,
        index: snapshot.index,
        tab: snapshot.tab,
        authorInNetwork: false,
        authorUsername: snapshot.authorUsername,
        pendingUndo: false,
      });
    } catch {
      showToast({
        kind: "error",
        message: t("feed.feedback_error"),
      });
    }
  };

  const handlePostCreated = (newPost) => {
    setFollowingPosts((prev) => [newPost, ...prev]);
    setActiveTab("following");
    setIsComposerOpen(false);
  };

  const handleLoadMore = () => {
    if (activeTab === "following" && followingCursor && !followingLoadingMore) {
      setFollowingLoadingMore(true);
      loadFollowing(followingCursor);
    } else if (activeTab === "for_you" && forYouCursor && !forYouLoadingMore) {
      setForYouLoadingMore(true);
      loadForYou(forYouCursor);
    }
  };

  const posts = activeTab === "following" ? followingPosts : forYouPosts;
  const loading = activeTab === "following" ? followingLoading : forYouLoading;
  const loadingMore = activeTab === "following" ? followingLoadingMore : forYouLoadingMore;
  const cursor = activeTab === "following" ? followingCursor : forYouCursor;

  return (
    <div className="max-w-5xl mx-auto px-4 py-6 flex gap-6">
      {/* Coluna central do Feed */}
      <div className="flex-1 min-w-0 max-w-[640px]">
        {/* Header do Feed: Título e Botão "+ Novo Post" */}
        <div className="flex items-center justify-between mb-2">
          <h1 className="text-xl font-bold tracking-tight text-white">
            {t("nav.feed", "Feed")}
          </h1>
          <button
            type="button"
            data-testid="feed-new-post-btn"
            onClick={() => setIsComposerOpen(true)}
            className="flex items-center gap-1.5 px-4 py-2 bg-pink-600 hover:bg-pink-500 text-white font-semibold rounded-xl text-xs sm:text-sm transition shadow-lg shadow-pink-900/30 active:scale-95"
          >
            <PenSquare size={15} />
            <span>+ {t("post.new_post", "Novo Post")}</span>
          </button>
        </div>

        {/* Abas editoriais: "Seguindo" / "Para você" */}
        <FeedTabs
          activeTab={activeTab}
          onTabChange={handleTabChange}
          showForYou={showForYouTab}
        />

        {/* Toast de feedback ("Ajuste salvo · Desfazer" / FD4 / erro) */}
        {toast && (
          <div
            data-testid="feed-toast"
            role={toast.kind === "error" ? "alert" : "status"}
            className={`mb-3 rounded-xl border px-4 py-2.5 text-xs flex flex-wrap items-center justify-between gap-2 shadow-lg ${
              toast.kind === "error"
                ? "bg-rose-950/70 border-rose-800/70 text-rose-200"
                : "bg-zinc-900 border-zinc-700 text-zinc-200"
            }`}
          >
            <span>{toast.message}</span>
            <div className="flex items-center gap-2">
              {toast.feedbackId && (
                <button
                  type="button"
                  data-testid="feed-toast-undo"
                  disabled={toast.pendingUndo}
                  onClick={handleUndoToast}
                  className="font-semibold text-pink-400 hover:text-pink-300 transition disabled:opacity-50"
                >
                  {t("feed.undo")}
                </button>
              )}
              {toast.authorInNetwork && toast.authorUsername && (
                <button
                  type="button"
                  data-testid="feed-toast-less-author"
                  disabled={toast.pendingUndo}
                  onClick={handleToastLessAuthor}
                  className="font-semibold text-zinc-300 hover:text-white border-l border-zinc-700 pl-2 transition disabled:opacity-50"
                >
                  {t("post.less_author", { username: toast.authorUsername })}
                </button>
              )}
              <button
                type="button"
                data-testid="feed-toast-close"
                aria-label={t("feed.dismiss_toast")}
                onClick={() => setToast(null)}
                className="text-zinc-400 hover:text-zinc-200 transition"
              >
                <X size={14} />
              </button>
            </div>
          </div>
        )}


        {/* Modal do PostComposer acionado pelos botões e pelo card */}
        <PostComposer
          isOpen={isComposerOpen}
          onClose={() => setIsComposerOpen(false)}
          onPostCreated={handlePostCreated}
        />

        {/* Timeline */}
        <div
          id={`tabpanel-${activeTab}`}
          role="tabpanel"
          aria-labelledby={`tab-${activeTab}`}
          data-testid="timeline-container"
        >
          {loading ? (
            <div
              data-testid="feed-loading"
              className="space-y-3"
              aria-label={t("feed.loading")}
            >
              {[0, 1, 2].map((i) => (
                <div
                  key={i}
                  aria-hidden="true"
                  className="bg-zinc-900 border border-zinc-800/60 rounded-2xl p-4 shadow-sm animate-pulse"
                >
                  <div className="flex items-center gap-3 mb-3">
                    <div className="w-10 h-10 rounded-full bg-zinc-800 shrink-0" />
                    <div className="flex-1 space-y-2">
                      <div className="h-3 bg-zinc-800 rounded-full w-28" />
                      <div className="h-2.5 bg-zinc-800/70 rounded-full w-20" />
                    </div>
                  </div>
                  <div className="space-y-2 mb-4">
                    <div className="h-3 bg-zinc-800 rounded-full w-full" />
                    <div className="h-3 bg-zinc-800 rounded-full w-5/6" />
                  </div>
                  <div className="flex gap-6 pt-2 border-t border-zinc-800/50">
                    <div className="h-3 bg-zinc-800 rounded-full w-10" />
                    <div className="h-3 bg-zinc-800 rounded-full w-10" />
                  </div>
                </div>
              ))}
            </div>
          ) : posts.length === 0 ? (
            <div
              data-testid="feed-empty"
              role="status"
              aria-live="polite"
              className="flex flex-col items-center justify-center py-16 px-6 text-center bg-zinc-900/40 border border-zinc-800/40 rounded-2xl"
            >
              <p className="text-zinc-400 text-sm leading-relaxed max-w-xs">
                {activeTab === "following"
                  ? t("feed.empty")
                  : t("feed.for_you_empty", "Nenhuma recomendação para você no momento.")}
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {posts.map((post, index) => (
                <PostCard
                  key={post.id}
                  post={post}
                  showFeedReason={activeTab === "for_you"}
                  feedReason={post.feed_reason}
                  feedExplanation={post.feed_explanation}
                  onFeedAction={handleFeedAction}
                  impressionRef={getImpressionRef({
                    postId: post.id,
                    reason: activeTab === "for_you" ? post.feed_reason || "" : "following",
                    position: index,
                  })}
                />
              ))}

              {cursor && (
                <div className="text-center pt-4 pb-2">
                  <button
                    type="button"
                    data-testid="load-more-btn"
                    onClick={handleLoadMore}
                    disabled={loadingMore}
                    className="px-5 py-2 bg-zinc-800 hover:bg-zinc-700 text-zinc-300 rounded-xl text-xs font-semibold transition-all disabled:opacity-50"
                  >
                    {loadingMore ? t("feed.loading") : t("feed.load_more")}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Sidebar direita */}
      <RightSidebar isAuthenticated={isAuthenticated} />
    </div>
  );
}
