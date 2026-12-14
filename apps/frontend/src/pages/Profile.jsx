import { useState, useEffect, useCallback } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Lock, Pencil } from "lucide-react";
import {
  api,
  createProfileHighlight,
  deleteProfileHighlight,
  getBookmarkedPosts,
  getProfileMedia,
  unblockUser,
} from "../services/api";
import { useAuth } from "../hooks/useAuth";
import { PostCard } from "../components/PostCard";
import { FollowButton } from "../components/FollowButton";
import { ReportModal } from "../components/ReportModal";
import { ProfileStats } from "../components/profile/ProfileStats";
import { ProfileStickyHeader } from "../components/profile/ProfileStickyHeader";
import { ProfileHighlightsCarousel } from "../components/profile/ProfileHighlightsCarousel";
import { FollowersModal } from "../components/profile/FollowersModal";
import { EditProfileModal } from "../components/profile/EditProfileModal";

function formatMemberSince(isoDate, locale) {
  if (!isoDate) return null;
  try {
    const dt = new Date(isoDate);
    if (Number.isNaN(dt.getTime())) return null;
    return new Intl.DateTimeFormat(locale || "pt-BR", {
      month: "short",
      year: "numeric",
    }).format(dt);
  } catch {
    return null;
  }
}

export function Profile() {
  const { username } = useParams();
  const { user, loading: authLoading } = useAuth();
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();

  const targetUsername = username || user?.username;
  const isOwnProfile = Boolean(
    user?.username &&
      targetUsername &&
      user.username.toLowerCase() === targetUsername.toLowerCase()
  );

  const [profile, setProfile] = useState(null);
  const [posts, setPosts] = useState([]);
  const [highlights, setHighlights] = useState([]);
  const [mediaPosts, setMediaPosts] = useState([]);
  const [savedPosts, setSavedPosts] = useState([]);
  const [likedPosts, setLikedPosts] = useState([]);

  const [activeTab, setActiveTab] = useState("posts");
  const [loading, setLoading] = useState(true);
  const [mediaLoading, setMediaLoading] = useState(false);
  const [savedLoading, setSavedLoading] = useState(false);
  const [likesLoading, setLikesLoading] = useState(false);
  const [error, setError] = useState(null);

  const [actionLoading, setActionLoading] = useState(false);
  const [reportModalOpen, setReportModalOpen] = useState(false);
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [followersModalTab, setFollowersModalTab] = useState(null); // "followers" | "following" | null
  const [toast, setToast] = useState(null); // { message, type: "block"|"mute", undo }
  const [showStickyHeader, setShowStickyHeader] = useState(false);

  const fetchProfileData = useCallback(async () => {
    if (!targetUsername) return;
    setLoading(true);
    setError(null);
    setActiveTab("posts");
    setMediaPosts([]);
    setSavedPosts([]);
    setLikedPosts([]);

    try {
      const profileRes = await api.get(`/api/social/profile/${targetUsername}/`);
      const data = profileRes.data;
      setProfile(data);
      setPosts(Array.isArray(data.posts) ? data.posts : []);
      setHighlights(Array.isArray(data.highlights) ? data.highlights : []);
    } catch (err) {
      if (err.response?.status === 404) {
        setError("Perfil não encontrado.");
      } else {
        setError(t("errors.generic"));
      }
    } finally {
      setLoading(false);
    }
  }, [targetUsername, t]);

  useEffect(() => {
    if (!authLoading) {
      fetchProfileData();
    }
  }, [authLoading, fetchProfileData]);

  useEffect(() => {
    const onScroll = () => {
      setShowStickyHeader(window.scrollY > 220);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const handleTabChange = async (tab) => {
    setActiveTab(tab);
    if (!targetUsername) return;

    if (tab === "media" && mediaPosts.length === 0) {
      setMediaLoading(true);
      try {
        const res = await getProfileMedia(targetUsername);
        setMediaPosts(Array.isArray(res) ? res : []);
      } catch {
        setMediaPosts([]);
      } finally {
        setMediaLoading(false);
      }
    } else if (tab === "saved" && isOwnProfile && savedPosts.length === 0) {
      setSavedLoading(true);
      try {
        const res = await getBookmarkedPosts();
        setSavedPosts(Array.isArray(res) ? res : []);
      } catch {
        setSavedPosts([]);
      } finally {
        setSavedLoading(false);
      }
    } else if (tab === "likes" && likedPosts.length === 0) {
      setLikesLoading(true);
      try {
        const res = await api.get(`/api/social/profile/${targetUsername}/likes/`);
        setLikedPosts(Array.isArray(res.data) ? res.data : []);
      } catch {
        setLikedPosts([]);
      } finally {
        setLikesLoading(false);
      }
    }
  };

  const handleFollowToggle = (nowFollowing) => {
    setProfile((prev) =>
      prev
        ? {
            ...prev,
            is_following: nowFollowing,
            followers_count: nowFollowing
              ? (prev.followers_count || 0) + 1
              : Math.max(0, (prev.followers_count || 0) - 1),
          }
        : prev
    );
  };

  const handleBlockClick = async () => {
    const uname = profile.username || targetUsername;
    const confirmed = window.confirm(
      t(
        "profile.confirm_block_desc",
        `Bloquear @${uname}? Eles não poderão ver suas publicações ou perfil.`
      )
    );
    if (!confirmed) return;

    setActionLoading(true);
    try {
      await api.post(`/api/social/block/${uname}/`);
      setToast({
        message: t("profile.user_blocked_toast", `@${uname} foi bloqueado.`, {
          username: uname,
        }),
        type: "block",
        undo: async () => {
          await unblockUser(uname);
          fetchProfileData();
          setToast(null);
        },
      });
      setProfile((prev) => ({ ...prev, is_blocked: true }));
    } catch {
      // ignora
    } finally {
      setActionLoading(false);
    }
  };

  const handleMuteToggle = async () => {
    const uname = profile.username || targetUsername;
    const currentlyMuting = Boolean(profile.is_muting);
    const nextState = !currentlyMuting;

    setProfile((prev) => (prev ? { ...prev, is_muting: nextState } : prev));
    try {
      if (currentlyMuting) {
        await api.delete(`/api/social/mute/${uname}/`);
      } else {
        await api.post(`/api/social/mute/${uname}/`);
      }
    } catch {
      setProfile((prev) => (prev ? { ...prev, is_muting: currentlyMuting } : prev));
    }
  };

  const handleProfileUpdated = (updated) => {
    setProfile((prev) =>
      prev
        ? {
            ...prev,
            username: updated.username,
            display_name: updated.display_name,
            bio: updated.bio,
            avatar: updated.avatar,
            banner: updated.banner,
          }
        : prev
    );
  };

  if (authLoading || loading) {
    return (
      <div className="max-w-2xl mx-auto py-8 px-4 space-y-4">
        <div className="animate-pulse rounded-2xl border border-zinc-800 bg-zinc-900 overflow-hidden">
          <div className="h-36 sm:h-44 bg-zinc-800/80" />
          <div className="px-6 pb-6">
            <div className="w-24 h-24 rounded-full bg-zinc-800 border-4 border-zinc-900 -mt-12" />
            <div className="mt-4 space-y-2">
              <div className="h-5 bg-zinc-800 rounded w-1/3" />
              <div className="h-3 bg-zinc-800 rounded w-1/4" />
              <div className="h-3 bg-zinc-800 rounded w-2/3 mt-3" />
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="max-w-2xl mx-auto py-12 px-4 text-center">
        <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-8">
          <p className="text-zinc-300 font-medium mb-4">{error}</p>
          <button
            type="button"
            onClick={() => navigate("/")}
            className="text-sm text-pink-400 hover:text-pink-300 font-medium transition"
          >
            Voltar ao início
          </button>
        </div>
      </div>
    );
  }

  if (!profile) return null;

  const resolvedUsername = profile.username || targetUsername || "";
  const isLocked = profile.is_private && !profile.is_following && !isOwnProfile;
  const showLikesTab = isOwnProfile || profile.show_likes_tab !== false;
  const displayName = profile.display_name || resolvedUsername;
  const avatarInitial = ((displayName || "U")[0]).toUpperCase();
  const memberSince = formatMemberSince(profile.created_at, i18n.language);

  const visibleTabs = [
    { key: "posts", label: t("profile.tab_posts", "Publicações"), testId: "tab-posts" },
    { key: "media", label: t("profile.tab_media", "Mídia"), testId: "tab-media" },
    ...(isOwnProfile
      ? [{ key: "saved", label: t("profile.tab_saved", "Salvos"), testId: "tab-saved" }]
      : []),
    ...(showLikesTab
      ? [
          {
            key: "likes",
            label: t("profile.tab_likes", "Curtidas"),
            testId: "tab-likes",
            privateBadge: isOwnProfile && profile.show_likes_tab === false,
          },
        ]
      : []),
  ];

  return (
    <div className="max-w-4xl mx-auto pb-12 sm:py-6 sm:px-6 space-y-5">
      <ProfileStickyHeader
        visible={showStickyHeader}
        profile={profile}
        isOwnProfile={isOwnProfile}
        onEditClick={() => setEditModalOpen(true)}
        onFollowToggle={handleFollowToggle}
      />

      {/* Toast com Desfazer após bloqueio ou silenciamento */}
      {toast && (
        <div className="mx-4 sm:mx-0 mt-4 sm:mt-0 p-3.5 bg-zinc-900 border border-zinc-700 rounded-xl flex items-center justify-between text-sm text-zinc-200 shadow-lg">
          <span>{toast.message}</span>
          {toast.undo && (
            <button
              type="button"
              onClick={toast.undo}
              data-testid={`undo-${toast.type}-btn`}
              className="text-xs font-semibold text-pink-400 hover:text-pink-300 underline ml-4"
            >
              {t("settings.undo", "Desfazer")}
            </button>
          )}
        </div>
      )}

      {/* Card Hero — Direção A ("Lumen Adaptada") */}
      <section className="sm:rounded-2xl border-b sm:border border-zinc-800 bg-zinc-900 overflow-hidden shadow-xl">
        {/* Banner */}
        <div className="relative h-36 sm:h-48 bg-gradient-to-br from-pink-600/40 via-fuchsia-900/35 to-zinc-950 overflow-hidden">
          {profile.banner && (
            <img
              src={profile.banner}
              alt={displayName}
              data-testid="profile-banner-img"
              className="w-full h-full object-cover"
            />
          )}
          <div className="absolute inset-0 bg-gradient-to-t from-zinc-900/50 via-transparent to-transparent pointer-events-none" />
        </div>

        {/* Corpo Hero */}
        <div className="px-4 sm:px-6 pb-6">
          {/* Linha Avatar Sobreposto + Ações */}
          <div className="flex items-end justify-between gap-3 -mt-12 sm:-mt-14 mb-4 relative z-10">
            <div className="w-24 h-24 sm:w-28 sm:h-28 rounded-full overflow-hidden bg-zinc-800 border-4 border-zinc-900 ring-2 ring-pink-500/40 flex items-center justify-center text-3xl font-bold text-zinc-200 shrink-0 shadow-lg">
              {profile.avatar ? (
                <img
                  src={profile.avatar}
                  alt={displayName}
                  className="w-full h-full object-cover"
                  data-testid="profile-avatar-img"
                />
              ) : (
                <span>{avatarInitial}</span>
              )}
            </div>

            <div className="flex items-center gap-2 flex-wrap justify-end pb-1">
              {isOwnProfile ? (
                <button
                  type="button"
                  data-testid="edit-profile-btn"
                  onClick={() => setEditModalOpen(true)}
                  className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-full text-xs sm:text-sm font-semibold bg-white text-zinc-950 hover:bg-zinc-200 transition shadow-sm"
                >
                  <Pencil size={13} />
                  {t("profile.edit_profile")}
                </button>
              ) : (
                <>
                  <FollowButton
                    username={resolvedUsername}
                    isFollowing={profile.is_following}
                    followStatus={profile.follow_status}
                    onToggle={handleFollowToggle}
                  />
                  <button
                    type="button"
                    disabled={actionLoading}
                    onClick={handleMuteToggle}
                    data-testid="mute-button"
                    className={`px-3 py-1.5 rounded-full text-xs font-semibold border transition ${
                      profile.is_muting
                        ? "border-amber-500/60 text-amber-300 bg-amber-950/30"
                        : "border-zinc-700 text-zinc-300 hover:border-amber-500 hover:text-amber-400"
                    }`}
                  >
                    {profile.is_muting
                      ? t("profile.unmute", "Desilenciar")
                      : t("profile.mute", "Silenciar")}
                  </button>
                  <button
                    type="button"
                    disabled={actionLoading}
                    onClick={handleBlockClick}
                    data-testid="block-button"
                    className="px-3 py-1.5 rounded-full text-xs font-semibold border border-zinc-700 text-zinc-300 hover:border-rose-600 hover:text-rose-400 transition"
                  >
                    {t("profile.block", "Bloquear")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setReportModalOpen(true)}
                    data-testid="report-user-btn"
                    title={t("report.report_user", "Denunciar usuário")}
                    className="px-3 py-1.5 rounded-full text-xs font-semibold border border-zinc-700 text-zinc-400 hover:border-rose-500 hover:text-rose-400 transition"
                  >
                    🚩
                  </button>
                </>
              )}
            </div>
          </div>

          {/* Nome, @username, Membro desde e Bio */}
          <div className="space-y-1.5">
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="text-xl sm:text-2xl font-bold text-white tracking-tight">
                {displayName}
              </h1>
              {isOwnProfile && profile.is_private && (
                <span
                  data-testid="private-account-badge"
                  title={t("profile.private_account")}
                  className="inline-flex items-center text-amber-400"
                >
                  <Lock size={15} aria-hidden="true" />
                  <span className="sr-only">{t("profile.private_account")}</span>
                </span>
              )}
            </div>

            <div className="flex items-center gap-2 flex-wrap text-xs sm:text-sm text-zinc-400">
              <span>@{resolvedUsername}</span>
              {memberSince && (
                <>
                  <span aria-hidden="true">·</span>
                  <span>{t("profile.member_since", { date: memberSince })}</span>
                </>
              )}
            </div>

            {profile.bio && (
              <p className="text-sm text-zinc-200 whitespace-pre-wrap leading-relaxed pt-2">
                {profile.bio}
              </p>
            )}
          </div>

          {/* Contadores clicáveis */}
          <div className="mt-4">
            <ProfileStats
              postsCount={profile.posts_count ?? 0}
              followersCount={profile.followers_count ?? 0}
              followingCount={profile.following_count ?? 0}
              canOpenConnections={!isLocked}
              onOpenFollowers={() => setFollowersModalTab("followers")}
              onOpenFollowing={() => setFollowersModalTab("following")}
            />
          </div>
        </div>
      </section>

      {/* Perfil Privado Bloqueado OU Conteúdo */}
      {isLocked ? (
        <div className="mx-4 sm:mx-0 bg-zinc-900 border border-zinc-800 rounded-2xl p-8 text-center">
          <div className="w-12 h-12 rounded-full bg-zinc-800 border border-zinc-700 flex items-center justify-center mx-auto mb-3 text-amber-400">
            <Lock size={20} />
          </div>
          <h3 className="text-white font-semibold mb-1">Esta conta é privada</h3>
          <p className="text-sm text-zinc-400">
            Siga esta conta para ver suas publicações e mídia.
          </p>
        </div>
      ) : (
        <div className="px-4 sm:px-0 space-y-4">
          {/* Abas Sticky */}
          <div className="sticky top-0 z-20 bg-zinc-950/95 backdrop-blur border-b border-zinc-800/80 flex items-center gap-2 overflow-x-auto">
            {visibleTabs.map((tab) => {
              const isActive = activeTab === tab.key;
              return (
                <button
                  key={tab.key}
                  type="button"
                  data-testid={tab.testId}
                  onClick={() => handleTabChange(tab.key)}
                  className={`inline-flex items-center gap-1.5 px-4 py-2.5 text-sm font-semibold border-b-2 whitespace-nowrap transition ${
                    isActive
                      ? "border-pink-500 text-white"
                      : "border-transparent text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <span>{tab.label}</span>
                  {tab.privateBadge && (
                    <span
                      data-testid="likes-tab-private-badge"
                      className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-300 font-normal"
                      title={t("profile.likes_private_badge", "Privada")}
                    >
                      <Lock size={10} />
                      {t("profile.likes_private_badge", "Privada")}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {activeTab === "posts" && (
            <div className="space-y-4">
              <ProfileHighlightsCarousel
                highlights={highlights}
                posts={posts}
                username={resolvedUsername}
                isOwnProfile={isOwnProfile}
                onPinPost={async (targetPost) => {
                  const created = await createProfileHighlight({
                    kind: "post",
                    post_id: targetPost.id,
                  });
                  setHighlights((prev) => [...prev, created]);
                  setToast({ message: t("profile.highlights_pinned_toast"), type: "highlight" });
                }}
                onUnpin={async (highlightId) => {
                  try {
                    await deleteProfileHighlight(highlightId);
                    setHighlights((prev) => prev.filter((item) => item.id !== highlightId));
                    setToast({ message: t("profile.highlights_unpinned_toast"), type: "highlight" });
                  } catch (err) {
                    setToast({
                      message: err?.response?.data?.detail || t("errors.generic"),
                      type: "error",
                    });
                  }
                }}
                onAddPhoto={async ({ image, caption }) => {
                  const created = await createProfileHighlight({ image, caption });
                  setHighlights((prev) => [...prev, created]);
                  setToast({ message: t("profile.highlights_pinned_toast"), type: "highlight" });
                }}
              />

              {posts.length === 0 ? (
                <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-8 text-center">
                  <p className="text-sm text-zinc-500">
                    {t("profile.empty_posts", "Nenhuma publicação feita por este usuário.")}
                  </p>
                </div>
              ) : (
                posts.map((post) => {
                  const existingHighlight = highlights.find(
                    (h) => h.kind === "post" && h.post?.id === post.id
                  );
                  return (
                    <PostCard
                      key={post.id}
                      post={post}
                      onDelete={(deletedId) => {
                        setPosts((prev) => prev.filter((p) => p.id !== deletedId));
                        setHighlights((prev) =>
                          prev.filter((h) => !(h.kind === "post" && h.post?.id === deletedId))
                        );
                      }}
                      isHighlighted={Boolean(existingHighlight)}
                      onToggleHighlight={
                        isOwnProfile
                          ? async (targetPost, currentlyHighlighted) => {
                              try {
                                if (currentlyHighlighted && existingHighlight) {
                                  await deleteProfileHighlight(existingHighlight.id);
                                  setHighlights((prev) =>
                                    prev.filter((item) => item.id !== existingHighlight.id)
                                  );
                                  setToast({
                                    message: t("profile.highlights_unpinned_toast"),
                                    type: "highlight",
                                  });
                                } else {
                                  const created = await createProfileHighlight({
                                    kind: "post",
                                    post_id: targetPost.id,
                                  });
                                  setHighlights((prev) => [...prev, created]);
                                  setToast({
                                    message: t("profile.highlights_pinned_toast"),
                                    type: "highlight",
                                  });
                                }
                              } catch (err) {
                                setToast({
                                  message: err?.response?.data?.detail || t("errors.generic"),
                                  type: "error",
                                });
                              }
                            }
                          : undefined
                      }
                    />
                  );
                })
              )}
            </div>
          )}

          {activeTab === "media" && (
            <div className="space-y-4">
              {mediaLoading ? (
                <div className="py-8 text-center text-sm text-zinc-500">
                  {t("common.loading")}
                </div>
              ) : mediaPosts.length === 0 ? (
                <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-8 text-center">
                  <p className="text-sm text-zinc-500">{t("profile.empty_media")}</p>
                </div>
              ) : (
                mediaPosts.map((post) => <PostCard key={post.id} post={post} />)
              )}
            </div>
          )}

          {activeTab === "saved" && isOwnProfile && (
            <div className="space-y-4">
              {savedLoading ? (
                <div className="py-8 text-center text-sm text-zinc-500">
                  {t("common.loading")}
                </div>
              ) : savedPosts.length === 0 ? (
                <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-8 text-center">
                  <p className="text-sm text-zinc-500">{t("profile.empty_saved")}</p>
                </div>
              ) : (
                savedPosts.map((post) => <PostCard key={post.id} post={post} />)
              )}
            </div>
          )}

          {activeTab === "likes" && (
            <div className="space-y-4">
              {likesLoading ? (
                <div className="py-8 text-center text-sm text-zinc-500">
                  {t("common.loading")}
                </div>
              ) : likedPosts.length === 0 ? (
                <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-8 text-center">
                  <p className="text-sm text-zinc-500">
                    {t("profile.empty_likes", "Nenhuma publicação curtida ainda.")}
                  </p>
                </div>
              ) : (
                likedPosts.map((post) => <PostCard key={post.id} post={post} />)
              )}
            </div>
          )}
        </div>
      )}

      {/* Modal Seguidores / Seguindo */}
      <FollowersModal
        open={Boolean(followersModalTab)}
        onClose={() => setFollowersModalTab(null)}
        username={profile.username}
        initialTab={followersModalTab || "followers"}
      />

      {/* Modal Editar Perfil */}
      <EditProfileModal
        open={editModalOpen}
        onClose={() => setEditModalOpen(false)}
        profile={profile}
        onUpdated={handleProfileUpdated}
      />

      <ReportModal
        isOpen={reportModalOpen}
        onClose={() => setReportModalOpen(false)}
        targetType="user"
        targetId={profile.id}
        targetLabel={`@${resolvedUsername}`}
      />
    </div>
  );
}
