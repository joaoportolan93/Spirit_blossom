import { useTranslation } from "react-i18next";
import { Pencil } from "lucide-react";
import { FollowButton } from "../FollowButton";

/**
 * ProfileStickyHeader — Barra superior fixa em telas menores ao rolar o perfil.
 */
export function ProfileStickyHeader({
  visible,
  profile,
  isOwnProfile,
  onEditClick,
  onFollowToggle,
}) {
  const { t } = useTranslation();
  if (!visible || !profile) return null;

  const displayName = profile.display_name || profile.username || "";
  const initial = (displayName[0] || "U").toUpperCase();

  return (
    <div
      data-testid="profile-sticky-header"
      className="md:hidden fixed top-0 left-0 right-0 z-40 px-4 py-2.5 bg-zinc-950/90 backdrop-blur border-b border-zinc-800/80 flex items-center justify-between gap-3"
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <div className="w-8 h-8 rounded-full overflow-hidden bg-zinc-800 border border-zinc-700 flex items-center justify-center text-xs font-bold text-zinc-200 shrink-0">
          {profile.avatar ? (
            <img
              src={profile.avatar}
              alt={displayName}
              className="w-full h-full object-cover"
            />
          ) : (
            <span>{initial}</span>
          )}
        </div>
        <div className="min-w-0">
          <p className="text-sm font-semibold text-white truncate">{displayName}</p>
          <p className="text-xs text-zinc-400 truncate">@{profile.username}</p>
        </div>
      </div>

      {isOwnProfile ? (
        <button
          type="button"
          onClick={onEditClick}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold bg-pink-600 hover:bg-pink-500 text-white transition shrink-0"
        >
          <Pencil size={12} />
          {t("profile.edit_profile")}
        </button>
      ) : (
        <FollowButton
          username={profile.username}
          isFollowing={profile.is_following}
          followStatus={profile.follow_status}
          onToggle={onFollowToggle}
        />
      )}
    </div>
  );
}
