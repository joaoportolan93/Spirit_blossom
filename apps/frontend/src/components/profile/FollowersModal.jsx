import { useState, useEffect, useCallback } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { X, Search, Lock } from "lucide-react";
import { getProfileFollowers, getProfileFollowing } from "../../services/api";
import { FollowButton } from "../FollowButton";

/**
 * FollowersModal — Modal paginado de Seguidores / Seguindo com busca local.
 */
export function FollowersModal({
  open,
  onClose,
  username,
  initialTab = "followers",
}) {
  const { t } = useTranslation();
  const [activeTab, setActiveTab] = useState(initialTab);
  const [items, setItems] = useState([]);
  const [nextCursor, setNextCursor] = useState(null);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open) {
      setActiveTab(initialTab);
      setQuery("");
    }
  }, [open, initialTab]);

  const loadConnections = useCallback(
    async (tab, cursor = null, append = false) => {
      if (!username || !open) return;
      if (append) {
        setLoadingMore(true);
      } else {
        setLoading(true);
        setError("");
      }
      try {
        const fetcher = tab === "followers" ? getProfileFollowers : getProfileFollowing;
        const data = await fetcher(username, { cursor });
        const results = Array.isArray(data?.results) ? data.results : [];
        setItems((prev) => (append ? [...prev, ...results] : results));
        setNextCursor(data?.next_cursor || null);
      } catch (err) {
        if (err?.response?.status === 403) {
          setError(t("profile.private_connections_notice"));
        } else {
          setError(t("errors.generic"));
        }
        if (!append) setItems([]);
      } finally {
        setLoading(false);
        setLoadingMore(false);
      }
    },
    [username, open, t]
  );

  useEffect(() => {
    if (open) {
      loadConnections(activeTab, null, false);
    }
  }, [open, activeTab, loadConnections]);

  useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const normalizedQuery = query.trim().toLowerCase();
  const filteredItems = normalizedQuery
    ? items.filter(
        (u) =>
          u.username.toLowerCase().includes(normalizedQuery) ||
          (u.display_name || "").toLowerCase().includes(normalizedQuery)
      )
    : items;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="followers-modal-title"
      data-testid="followers-modal"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="bg-zinc-900 border border-zinc-800 rounded-2xl shadow-2xl w-full max-w-md flex flex-col max-h-[80vh] overflow-hidden">
        {/* Cabeçalho com abas */}
        <div className="flex items-center justify-between px-4 pt-3 border-b border-zinc-800">
          <div className="flex gap-4" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "followers"}
              data-testid="modal-tab-followers"
              onClick={() => {
                setActiveTab("followers");
                setQuery("");
              }}
              className={`pb-3 text-sm font-semibold border-b-2 transition ${
                activeTab === "followers"
                  ? "border-pink-500 text-pink-400"
                  : "border-transparent text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {t("profile.followers")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "following"}
              data-testid="modal-tab-following"
              onClick={() => {
                setActiveTab("following");
                setQuery("");
              }}
              className={`pb-3 text-sm font-semibold border-b-2 transition ${
                activeTab === "following"
                  ? "border-pink-500 text-pink-400"
                  : "border-transparent text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {t("profile.following")}
            </button>
          </div>
          <h2 id="followers-modal-title" className="sr-only">
            {activeTab === "followers" ? t("profile.followers") : t("profile.following")}
          </h2>
          <button
            type="button"
            onClick={onClose}
            data-testid="followers-modal-close"
            aria-label={t("comments.cancel")}
            className="p-1.5 mb-2 rounded-lg text-zinc-400 hover:text-white hover:bg-zinc-800 transition"
          >
            <X size={18} />
          </button>
        </div>

        {/* Busca */}
        <div className="p-3 border-b border-zinc-800/80">
          <div className="relative">
            <Search
              size={15}
              className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500 pointer-events-none"
            />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              data-testid="followers-modal-search"
              placeholder={t("profile.followers_modal_search")}
              className="w-full pl-9 pr-3 py-2 bg-zinc-950 border border-zinc-800 rounded-xl text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-pink-500"
            />
          </div>
        </div>

        {/* Lista */}
        <div className="flex-1 overflow-y-auto p-3 space-y-2">
          {loading && (
            <div className="py-8 text-center text-xs text-zinc-500">{t("common.loading")}</div>
          )}

          {!loading && error && (
            <div className="py-8 text-center text-xs text-rose-400">{error}</div>
          )}

          {!loading && !error && filteredItems.length === 0 && (
            <div className="py-8 text-center text-xs text-zinc-500">
              {activeTab === "followers"
                ? t("profile.followers_empty")
                : t("profile.following_empty")}
            </div>
          )}

          {!loading &&
            !error &&
            filteredItems.map((person) => {
              const name = person.display_name || person.username;
              const initial = (name[0] || "U").toUpperCase();
              return (
                <div
                  key={person.id}
                  data-testid={`connection-item-${person.username}`}
                  className="flex items-center justify-between gap-3 p-2.5 rounded-xl bg-zinc-950/60 border border-zinc-800/60"
                >
                  <Link
                    to={`/profile/${person.username}`}
                    onClick={onClose}
                    className="flex items-center gap-3 min-w-0 flex-1 group"
                  >
                    <div className="w-10 h-10 rounded-full overflow-hidden bg-zinc-800 border border-zinc-700 flex items-center justify-center text-sm font-bold text-zinc-200 shrink-0">
                      {person.avatar ? (
                        <img
                          src={person.avatar}
                          alt={name}
                          className="w-full h-full object-cover"
                        />
                      ) : (
                        <span>{initial}</span>
                      )}
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-1">
                        <span className="text-sm font-semibold text-white group-hover:text-pink-400 transition truncate">
                          {name}
                        </span>
                        {person.is_private && (
                          <Lock size={12} className="text-amber-400 shrink-0" />
                        )}
                      </div>
                      <p className="text-xs text-zinc-400 truncate">@{person.username}</p>
                      {person.bio && (
                        <p className="text-xs text-zinc-500 truncate mt-0.5">{person.bio}</p>
                      )}
                    </div>
                  </Link>

                  {!person.is_self && (
                    <FollowButton
                      username={person.username}
                      isFollowing={person.is_following}
                      followStatus={person.follow_status}
                    />
                  )}
                </div>
              );
            })}

          {nextCursor && !loading && (
            <button
              type="button"
              onClick={() => loadConnections(activeTab, nextCursor, true)}
              disabled={loadingMore}
              className="w-full py-2 text-xs font-semibold text-pink-400 hover:text-pink-300 bg-zinc-950/50 border border-zinc-800 rounded-xl transition disabled:opacity-50"
            >
              {loadingMore ? t("common.loading") : t("profile.load_more")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
