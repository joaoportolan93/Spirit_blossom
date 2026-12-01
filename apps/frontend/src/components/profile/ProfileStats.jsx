import { useTranslation } from "react-i18next";

/**
 * ProfileStats — Contadores horizontais inline do perfil (Direção A).
 * Seguidores e Seguindo abrem o modal de conexões quando o perfil é acessível.
 */
export function ProfileStats({
  postsCount = 0,
  followersCount = 0,
  followingCount = 0,
  canOpenConnections = true,
  onOpenFollowers,
  onOpenFollowing,
}) {
  const { t } = useTranslation();

  return (
    <div className="flex flex-wrap items-center gap-6 pt-1 text-sm">
      <div className="inline-flex items-baseline gap-1.5" data-testid="profile-stat-posts">
        <span className="font-bold text-white">{postsCount ?? 0}</span>
        <span className="text-zinc-400">{t("profile.posts")}</span>
      </div>

      <button
        type="button"
        disabled={!canOpenConnections}
        onClick={onOpenFollowers}
        data-testid="profile-stat-followers"
        className={`inline-flex items-baseline gap-1.5 transition focus:outline-none ${
          canOpenConnections
            ? "hover:underline cursor-pointer text-zinc-400 hover:text-zinc-200"
            : "opacity-75 cursor-default text-zinc-400"
        }`}
      >
        <span className="font-bold text-white">{followersCount ?? 0}</span>
        <span>{t("profile.followers")}</span>
      </button>

      <button
        type="button"
        disabled={!canOpenConnections}
        onClick={onOpenFollowing}
        data-testid="profile-stat-following"
        className={`inline-flex items-baseline gap-1.5 transition focus:outline-none ${
          canOpenConnections
            ? "hover:underline cursor-pointer text-zinc-400 hover:text-zinc-200"
            : "opacity-75 cursor-default text-zinc-400"
        }`}
      >
        <span className="font-bold text-white">{followingCount ?? 0}</span>
        <span>{t("profile.following")}</span>
      </button>
    </div>
  );
}
