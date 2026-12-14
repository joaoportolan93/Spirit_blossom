import { useState, useRef, useEffect, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  Pin,
  Plus,
  X,
  ChevronLeft,
  ChevronRight,
  Image as ImageIcon,
  Heart,
  MessageCircle,
  Bookmark,
  Search,
} from "lucide-react";
import { api } from "../../services/api";
import { formatDistanceToNow } from "../../utils/date";

const MAX_HIGHLIGHTS = 5;
const MAX_POST_HIGHLIGHT_CHARS = 140;

function formatHighlightPostText(rawText) {
  const clean = (rawText || "").trim();
  if (clean.length <= MAX_POST_HIGHLIGHT_CHARS) {
    return { text: clean, truncated: false };
  }
  return {
    text: `${clean.slice(0, MAX_POST_HIGHLIGHT_CHARS).trimEnd()}...`,
    truncated: true,
  };
}

export function ProfileHighlightsCarousel({
  highlights = [],
  posts = [],
  username = "",
  isOwnProfile = false,
  onUnpin,
  onPinPost,
  onAddPhoto,
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const carouselRef = useRef(null);
  const dragRef = useRef({ active: false, startX: 0, scrollLeft: 0, moved: false });

  const [modalOpen, setModalOpen] = useState(false);
  const [modalTab, setModalTab] = useState("post"); // "post" | "photo"
  const [searchQuery, setSearchQuery] = useState("");
  const [remotePosts, setRemotePosts] = useState([]);
  const [searchingRemote, setSearchingRemote] = useState(false);
  const [pinningPostId, setPinningPostId] = useState(null);

  const [photoFile, setPhotoFile] = useState(null);
  const [photoPreviewUrl, setPhotoPreviewUrl] = useState(null);
  const [caption, setCaption] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [modalError, setModalError] = useState("");
  const [lightboxItem, setLightboxItem] = useState(null);
  const [limitNotice, setLimitNotice] = useState("");

  useEffect(() => {
    return () => {
      if (photoPreviewUrl) {
        URL.revokeObjectURL?.(photoPreviewUrl);
      }
    };
  }, [photoPreviewUrl]);

  useEffect(() => {
    const q = searchQuery.trim();
    if (!modalOpen || modalTab !== "post" || q.length < 2) {
      setRemotePosts([]);
      setSearchingRemote(false);
      return undefined;
    }

    let cancelled = false;
    setSearchingRemote(true);
    const timer = setTimeout(async () => {
      try {
        const res = await api.get(`/api/posts/search/?q=${encodeURIComponent(q)}`);
        if (!cancelled && Array.isArray(res?.data)) {
          const ownOnly = username
            ? res.data.filter(
                (p) => p?.author?.username?.toLowerCase() === username.toLowerCase()
              )
            : res.data;
          setRemotePosts(ownOnly);
        }
      } catch {
        if (!cancelled) setRemotePosts([]);
      } finally {
        if (!cancelled) setSearchingRemote(false);
      }
    }, 180);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [modalOpen, modalTab, searchQuery, username]);

  const pinnedPostIds = useMemo(
    () =>
      new Set(
        highlights
          .filter((h) => h.kind === "post" && h.post?.id)
          .map((h) => String(h.post.id))
      ),
    [highlights]
  );

  const filteredPosts = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const byId = new Map();
    for (const p of posts) {
      if (p?.id) byId.set(String(p.id), p);
    }
    for (const p of remotePosts) {
      if (p?.id && !byId.has(String(p.id))) byId.set(String(p.id), p);
    }
    const merged = Array.from(byId.values());
    if (!q) return merged;
    return merged.filter((p) => (p.content_text || "").toLowerCase().includes(q));
  }, [posts, remotePosts, searchQuery]);

  if (!isOwnProfile && highlights.length === 0) {
    return null;
  }

  const handleMouseDown = (e) => {
    const el = carouselRef.current;
    if (!el) return;
    dragRef.current = {
      active: true,
      startX: e.clientX,
      scrollLeft: el.scrollLeft,
      moved: false,
    };
  };

  const handleMouseMove = (e) => {
    const el = carouselRef.current;
    if (!el || !dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    if (Math.abs(dx) > 5) {
      dragRef.current.moved = true;
    }
    el.scrollLeft = dragRef.current.scrollLeft - dx;
  };

  const stopDrag = () => {
    if (!dragRef.current.active) return;
    dragRef.current.active = false;
    if (dragRef.current.moved) {
      setTimeout(() => {
        dragRef.current.moved = false;
      }, 0);
    }
  };

  const scrollByStep = (dir) => {
    const el = carouselRef.current;
    if (!el) return;
    const step = Math.max(260, Math.round(el.clientWidth * 0.6));
    if (typeof el.scrollBy === "function") {
      el.scrollBy({ left: dir * step, behavior: "smooth" });
    } else {
      el.scrollLeft += dir * step;
    }
  };

  const handleOpenModal = () => {
    setLimitNotice("");
    if (highlights.length >= MAX_HIGHLIGHTS) {
      setLimitNotice(t("profile.highlights_limit_reached"));
      return;
    }
    setModalError("");
    setModalTab("post");
    setSearchQuery("");
    setPhotoFile(null);
    setCaption("");
    setPhotoPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL?.(prev);
      return null;
    });
    setModalOpen(true);
  };

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setModalError("");
    setPhotoFile(file);
    setPhotoPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL?.(prev);
      return URL.createObjectURL?.(file) || null;
    });
  };

  const handlePinPostFromModal = async (post) => {
    if (!post?.id || pinningPostId) return;
    setPinningPostId(post.id);
    setModalError("");
    try {
      await onPinPost?.(post);
      setModalOpen(false);
    } catch (err) {
      setModalError(err?.response?.data?.detail || t("errors.generic"));
    } finally {
      setPinningPostId(null);
    }
  };

  const handleSubmitPhoto = async (e) => {
    e.preventDefault();
    if (!photoFile || submitting) {
      if (!photoFile) setModalError(t("profile.highlights_photo_required"));
      return;
    }
    setSubmitting(true);
    setModalError("");
    try {
      await onAddPhoto?.({ image: photoFile, caption: caption.trim() });
      setModalOpen(false);
      setPhotoFile(null);
      setCaption("");
    } catch (err) {
      setModalError(err?.response?.data?.detail || t("errors.generic"));
    } finally {
      setSubmitting(false);
    }
  };

  const handleCardClick = (item) => {
    if (dragRef.current.moved) {
      dragRef.current.moved = false;
      return;
    }
    if (item.kind === "photo") {
      setLightboxItem(item);
    } else if (item.post?.id) {
      navigate(`/post/${item.post.id}`);
    }
  };

  return (
    <section
      data-testid="profile-highlights-section"
      className="space-y-3"
      aria-label={t("profile.highlights_aria")}
    >
      {/* Cabeçalho da tira Fixados */}
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Pin size={14} className="text-pink-400 shrink-0" aria-hidden="true" />
          <h3 className="text-sm font-bold text-white">
            {t("profile.highlights_title", { count: highlights.length, max: MAX_HIGHLIGHTS })}
          </h3>
          {highlights.length > 2 && (
            <span className="hidden sm:inline text-[11px] text-zinc-500">
              · {t("profile.highlights_drag_hint")}
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {highlights.length > 2 && (
            <div className="hidden sm:flex items-center gap-1 mr-1">
              <button
                type="button"
                data-testid="highlights-prev-btn"
                aria-label={t("profile.highlights_prev")}
                onClick={() => scrollByStep(-1)}
                className="p-1.5 rounded-lg bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-white hover:border-zinc-700 transition"
              >
                <ChevronLeft size={14} />
              </button>
              <button
                type="button"
                data-testid="highlights-next-btn"
                aria-label={t("profile.highlights_next")}
                onClick={() => scrollByStep(1)}
                className="p-1.5 rounded-lg bg-zinc-900 border border-zinc-800 text-zinc-400 hover:text-white hover:border-zinc-700 transition"
              >
                <ChevronRight size={14} />
              </button>
            </div>
          )}

          {isOwnProfile && (
            <button
              type="button"
              data-testid="add-highlight-btn"
              onClick={handleOpenModal}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 hover:border-pink-500/40 text-xs font-semibold text-pink-400 transition"
            >
              <Plus size={13} />
              <span>{t("profile.highlights_add")}</span>
            </button>
          )}
        </div>
      </div>

      {limitNotice && (
        <p
          data-testid="highlights-limit-notice"
          className="text-xs text-amber-300 bg-amber-950/40 border border-amber-800/50 rounded-xl px-3.5 py-2"
        >
          {limitNotice}
        </p>
      )}

      {highlights.length === 0 ? (
        <div
          data-testid="highlights-empty"
          className="rounded-2xl border border-dashed border-zinc-800 bg-zinc-900/40 px-4 py-4 text-xs text-zinc-400"
        >
          {t("profile.highlights_empty_owner")}
        </div>
      ) : (
        <div
          ref={carouselRef}
          data-testid="highlights-carousel"
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={stopDrag}
          onMouseLeave={stopDrag}
          className="flex items-stretch gap-3 overflow-x-auto snap-x snap-mandatory select-none cursor-grab active:cursor-grabbing pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {highlights.map((item) => {
            const isPhoto = item.kind === "photo";
            const post = item.post;
            const postAuthor = post?.author || {};
            const postDisplayName = postAuthor.display_name || postAuthor.username || "";
            const postAvatarInitial = (postDisplayName[0] || "U").toUpperCase();
            const postThumb =
              post?.image_url || post?.media?.find((m) => m.media_type === "image")?.url || null;
            const { text: postSnippet, truncated: isPostTruncated } = formatHighlightPostText(
              post?.content_text
            );

            return (
              <div
                key={item.id}
                role="button"
                tabIndex={0}
                data-testid={`highlight-card-${item.id}`}
                onClick={() => handleCardClick(item)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    handleCardClick(item);
                  }
                }}
                className={
                  isPhoto
                    ? "w-[140px] h-[168px] shrink-0 snap-start rounded-2xl border border-zinc-800 bg-zinc-900 hover:border-zinc-700 overflow-hidden transition cursor-pointer relative"
                    : "w-[272px] sm:w-[336px] h-[168px] shrink-0 snap-start rounded-2xl border border-zinc-800 bg-zinc-900 hover:border-zinc-700 overflow-hidden transition cursor-pointer p-4 flex flex-col justify-between gap-2"
                }
              >
                {isPhoto ? (
                  <>
                    <img
                      src={item.image_url}
                      alt={item.caption || t("profile.highlights_photo_badge")}
                      draggable={false}
                      className="w-full h-full object-cover bg-zinc-800"
                    />
                    {isOwnProfile && (
                      <button
                        type="button"
                        data-testid={`unpin-highlight-${item.id}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onUnpin?.(item.id);
                        }}
                        className="absolute top-2.5 right-2.5 px-2.5 py-1 rounded-full bg-zinc-950/75 hover:bg-zinc-950 border border-zinc-700/70 backdrop-blur-sm text-[11px] font-medium text-zinc-200 hover:text-rose-400 transition"
                      >
                        {t("profile.highlights_unpin")}
                      </button>
                    )}
                    {item.caption && (
                      <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 via-black/60 to-transparent px-3 pt-6 pb-2.5">
                        <p className="text-[11px] leading-snug text-zinc-100 line-clamp-2 break-words [overflow-wrap:anywhere]">
                          {item.caption}
                        </p>
                      </div>
                    )}
                  </>
                ) : (
                  <>
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <div className="w-7 h-7 rounded-full overflow-hidden bg-zinc-800 border border-zinc-700/60 flex items-center justify-center text-[11px] font-bold text-zinc-200 shrink-0">
                          {postAuthor.avatar ? (
                            <img
                              src={postAuthor.avatar}
                              alt={postDisplayName}
                              draggable={false}
                              className="w-full h-full object-cover"
                            />
                          ) : (
                            postAvatarInitial
                          )}
                        </div>
                        <div className="min-w-0 flex items-baseline gap-1.5 truncate">
                          {postAuthor.display_name && (
                            <span className="text-xs font-semibold text-zinc-100 truncate">
                              {postAuthor.display_name}
                            </span>
                          )}
                          {postAuthor.username && (
                            <span className="text-[11px] text-zinc-400 truncate">
                              @{postAuthor.username}
                            </span>
                          )}
                        </div>
                      </div>

                      {isOwnProfile && (
                        <button
                          type="button"
                          data-testid={`unpin-highlight-${item.id}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            onUnpin?.(item.id);
                          }}
                          className="shrink-0 text-[11px] text-zinc-400 hover:text-rose-400 font-medium transition"
                        >
                          {t("profile.highlights_unpin")}
                        </button>
                      )}
                    </div>

                    <div className="flex gap-3 items-center my-auto">
                      <p className="flex-1 min-w-0 text-xs sm:text-[13px] text-zinc-100 line-clamp-3 break-words [overflow-wrap:anywhere] leading-relaxed">
                        {postSnippet || t("profile.highlights_post_media_fallback")}
                      </p>
                      {postThumb && (
                        <img
                          src={postThumb}
                          alt=""
                          draggable={false}
                          className="w-14 h-14 rounded-lg object-cover shrink-0 bg-zinc-800"
                        />
                      )}
                    </div>

                    <div className="flex items-center justify-between gap-2 text-[11px] text-zinc-400 pt-2 border-t border-zinc-800/70">
                      <div className="flex items-center gap-4">
                        <span className="inline-flex items-center gap-1">
                          <Heart size={12} /> {post?.likes_count ?? 0}
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <MessageCircle size={12} /> {post?.comments_count ?? 0}
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <Bookmark size={12} /> {post?.bookmarks_count ?? 0}
                        </span>
                      </div>
                      {isPostTruncated ? (
                        <span className="font-semibold text-pink-400 shrink-0">
                          {t("profile.highlights_read_more")} →
                        </span>
                      ) : (
                        post?.created_at && (
                          <span className="text-zinc-500 shrink-0">
                            {formatDistanceToNow(post.created_at)}
                          </span>
                        )
                      )}
                    </div>
                  </>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Modal unificado "+ Fixar" (Publicação com busca OU Foto) */}
      {modalOpen && (
        <div
          data-testid="highlight-modal"
          className="fixed inset-0 z-[90] bg-black/75 flex items-center justify-center p-4"
          onClick={() => setModalOpen(false)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-900 p-6 space-y-4 shadow-2xl"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-white">
                {t("profile.highlights_modal_title")}
              </h3>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                aria-label={t("common.cancel")}
                className="text-zinc-400 hover:text-white transition"
              >
                <X size={18} />
              </button>
            </div>

            {/* Abas do modal: Publicação | Foto */}
            <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-zinc-950 border border-zinc-800">
              <button
                type="button"
                data-testid="highlight-tab-post"
                onClick={() => {
                  setModalError("");
                  setModalTab("post");
                }}
                className={`py-2 rounded-lg text-xs font-semibold transition ${
                  modalTab === "post"
                    ? "bg-pink-600 text-white"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {t("profile.highlights_tab_post")}
              </button>
              <button
                type="button"
                data-testid="highlight-tab-photo"
                onClick={() => {
                  setModalError("");
                  setModalTab("photo");
                }}
                className={`py-2 rounded-lg text-xs font-semibold transition ${
                  modalTab === "photo"
                    ? "bg-pink-600 text-white"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {t("profile.highlights_tab_photo")}
              </button>
            </div>

            {modalError && (
              <p className="text-xs text-rose-300 bg-rose-950/40 border border-rose-900/60 rounded-xl px-3 py-2">
                {modalError}
              </p>
            )}

            {modalTab === "post" ? (
              <div className="space-y-3">
                <div className="relative">
                  <Search
                    size={15}
                    className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500"
                  />
                  <input
                    type="text"
                    data-testid="highlight-post-search-input"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder={t("profile.highlights_search_placeholder")}
                    className="w-full rounded-xl border border-zinc-800 bg-zinc-950 pl-9 pr-3.5 py-2.5 text-xs text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-pink-500"
                  />
                </div>

                <div className="max-h-72 overflow-y-auto space-y-2 pr-1">
                  {searchingRemote && filteredPosts.length === 0 ? (
                    <p className="text-xs text-zinc-500 py-6 text-center">{t("common.loading")}</p>
                  ) : filteredPosts.length === 0 ? (
                    <p className="text-xs text-zinc-500 py-6 text-center">
                      {t("profile.highlights_search_empty")}
                    </p>
                  ) : (
                    filteredPosts.map((p) => {
                      const alreadyPinned = pinnedPostIds.has(String(p.id));
                      return (
                        <div
                          key={p.id}
                          className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-3 flex items-center justify-between gap-3"
                        >
                          <div className="min-w-0 flex-1 space-y-1">
                            <p className="text-xs text-zinc-200 line-clamp-2 break-words [overflow-wrap:anywhere]">
                              {p.content_text || t("profile.highlights_post_media_fallback")}
                            </p>
                            <div className="flex items-center gap-3 text-[11px] text-zinc-500">
                              <span className="inline-flex items-center gap-1">
                                <Heart size={10} /> {p.likes_count ?? 0}
                              </span>
                              <span className="inline-flex items-center gap-1">
                                <MessageCircle size={10} /> {p.comments_count ?? 0}
                              </span>
                            </div>
                          </div>

                          <button
                            type="button"
                            data-testid={`pin-post-option-${p.id}`}
                            disabled={alreadyPinned || pinningPostId === p.id}
                            onClick={() => handlePinPostFromModal(p)}
                            className={`shrink-0 px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                              alreadyPinned
                                ? "bg-zinc-800 text-zinc-500 cursor-default"
                                : "bg-pink-600 hover:bg-pink-500 text-white disabled:opacity-50"
                            }`}
                          >
                            {alreadyPinned
                              ? t("profile.highlights_already_pinned")
                              : t("profile.highlights_pin_action")}
                          </button>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            ) : (
              <form onSubmit={handleSubmitPhoto} className="space-y-4">
                <label className="block rounded-xl border border-dashed border-zinc-700 bg-zinc-950/70 p-4 text-center cursor-pointer hover:border-pink-500/60 transition">
                  <input
                    type="file"
                    data-testid="highlight-photo-input"
                    accept="image/jpeg,image/png,image/webp"
                    onChange={handleFileChange}
                    className="sr-only"
                  />
                  {photoPreviewUrl ? (
                    <img
                      src={photoPreviewUrl}
                      alt={t("profile.highlights_photo_badge")}
                      className="mx-auto max-h-48 rounded-lg object-contain"
                    />
                  ) : (
                    <div className="py-4 space-y-1">
                      <ImageIcon size={24} className="mx-auto text-pink-400" />
                      <p className="text-xs font-semibold text-zinc-200">
                        {t("profile.highlights_choose_image")}
                      </p>
                      <p className="text-[11px] text-zinc-500">
                        {t("profile.highlights_image_hint")}
                      </p>
                    </div>
                  )}
                </label>

                <input
                  type="text"
                  data-testid="highlight-caption-input"
                  maxLength={120}
                  value={caption}
                  onChange={(e) => setCaption(e.target.value)}
                  placeholder={t("profile.highlights_caption_placeholder")}
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3.5 py-2.5 text-xs text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-pink-500"
                />

                <div className="flex items-center justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setModalOpen(false)}
                    className="px-4 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-xs font-semibold text-zinc-200 transition"
                  >
                    {t("common.cancel")}
                  </button>
                  <button
                    type="submit"
                    data-testid="submit-highlight-photo-btn"
                    disabled={submitting}
                    className="px-4 py-2 rounded-xl bg-pink-600 hover:bg-pink-500 text-xs font-semibold text-white transition disabled:opacity-50"
                  >
                    {submitting ? t("settings.saving") : t("profile.highlights_pin_photo_submit")}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}

      {/* Lightbox para foto destacada */}
      {lightboxItem && (
        <div
          data-testid="highlight-photo-lightbox"
          onClick={() => setLightboxItem(null)}
          className="fixed inset-0 z-[95] bg-black/90 flex items-center justify-center p-4"
        >
          <button
            type="button"
            data-testid="highlight-lightbox-close"
            onClick={() => setLightboxItem(null)}
            aria-label={t("post.close_lightbox")}
            className="absolute top-4 right-4 p-2 rounded-full bg-zinc-900/80 text-zinc-200 hover:text-white transition"
          >
            <X size={20} />
          </button>
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-3xl max-h-[85vh] flex flex-col items-center gap-3 px-4"
          >
            <img
              src={lightboxItem.image_url}
              alt={lightboxItem.caption || t("profile.highlights_photo_badge")}
              className="max-h-[72vh] rounded-2xl object-contain"
            />
            {lightboxItem.caption && (
              <p className="w-full max-w-lg text-sm text-zinc-200 text-center break-words [overflow-wrap:anywhere]">
                {lightboxItem.caption}
              </p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
