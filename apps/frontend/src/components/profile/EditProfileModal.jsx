import { useState, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { X, Camera, Trash2 } from "lucide-react";
import { updateUserSettings } from "../../services/api";
import { useAuth } from "../../hooks/useAuth";

/**
 * EditProfileModal — Modal rápido de edição de capa, avatar, nome, username e bio (Direção A).
 */
export function EditProfileModal({ open, onClose, profile, onUpdated }) {
  const { t } = useTranslation();
  const { setUser } = useAuth();

  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [bio, setBio] = useState("");

  const [avatarFile, setAvatarFile] = useState(null);
  const [avatarPreview, setAvatarPreview] = useState(null);
  const [removeAvatar, setRemoveAvatar] = useState(false);

  const [bannerFile, setBannerFile] = useState(null);
  const [bannerPreview, setBannerPreview] = useState(null);
  const [removeBanner, setRemoveBanner] = useState(false);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const avatarInputRef = useRef(null);
  const bannerInputRef = useRef(null);

  useEffect(() => {
    if (open && profile) {
      setUsername(profile.username || "");
      setDisplayName(profile.display_name || "");
      setBio(profile.bio || "");
      setAvatarFile(null);
      setAvatarPreview(profile.avatar || null);
      setRemoveAvatar(false);
      setBannerFile(null);
      setBannerPreview(profile.banner || null);
      setRemoveBanner(false);
      setError("");
    }
  }, [open, profile]);

  useEffect(() => {
    if (!open) return undefined;
    const handleKey = (e) => {
      if (e.key === "Escape" && !saving) onClose();
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [open, saving, onClose]);

  if (!open || !profile) return null;

  const handleFilePick = (kind) => (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const url = URL.createObjectURL(file);
    setError("");
    if (kind === "avatar") {
      setAvatarFile(file);
      setAvatarPreview(url);
      setRemoveAvatar(false);
    } else {
      setBannerFile(file);
      setBannerPreview(url);
      setRemoveBanner(false);
    }
  };

  const handleRemoveImage = (kind) => {
    if (kind === "avatar") {
      setAvatarFile(null);
      setAvatarPreview(null);
      setRemoveAvatar(true);
      if (avatarInputRef.current) avatarInputRef.current.value = "";
    } else {
      setBannerFile(null);
      setBannerPreview(null);
      setRemoveBanner(true);
      if (bannerInputRef.current) bannerInputRef.current.value = "";
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      const formData = new FormData();
      formData.append("username", username.trim());
      formData.append("display_name", displayName.trim());
      formData.append("bio", bio);

      if (avatarFile) {
        formData.append("avatar", avatarFile);
      } else if (removeAvatar) {
        formData.append("remove_avatar", "true");
      }

      if (bannerFile) {
        formData.append("banner", bannerFile);
      } else if (removeBanner) {
        formData.append("remove_banner", "true");
      }

      const updated = await updateUserSettings(formData);
      if (setUser) {
        setUser((prev) => ({
          ...(prev || {}),
          username: updated.username,
          display_name: updated.display_name,
          bio: updated.bio,
          avatar: updated.avatar,
          banner: updated.banner,
        }));
      }
      if (onUpdated) onUpdated(updated);
      onClose();
    } catch (err) {
      const detail =
        err.response?.data?.username?.[0] ||
        err.response?.data?.display_name?.[0] ||
        err.response?.data?.avatar?.[0] ||
        err.response?.data?.banner?.[0] ||
        err.response?.data?.detail ||
        t("settings.profile_update_error");
      setError(detail);
    } finally {
      setSaving(false);
    }
  };

  const initial = ((displayName || username)[0] || "U").toUpperCase();

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="edit-profile-modal-title"
      data-testid="edit-profile-modal"
      onClick={(e) => {
        if (e.target === e.currentTarget && !saving) onClose();
      }}
    >
      <div className="bg-zinc-900 border border-zinc-800 rounded-2xl shadow-2xl w-full max-w-lg overflow-hidden max-h-[90vh] flex flex-col">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-zinc-800">
          <h2 id="edit-profile-modal-title" className="text-base font-bold text-white">
            {t("profile.edit_profile")}
          </h2>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            aria-label={t("comments.cancel")}
            className="p-1.5 rounded-lg text-zinc-400 hover:text-white hover:bg-zinc-800 transition"
          >
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="overflow-y-auto p-5 space-y-5">
          {/* Capa */}
          <div>
            <span className="block text-xs font-medium text-zinc-300 mb-2">
              {t("profile.banner")}
            </span>
            <div className="relative h-28 rounded-xl overflow-hidden border border-zinc-800 bg-gradient-to-r from-pink-600/35 via-fuchsia-900/30 to-zinc-900">
              {bannerPreview && (
                <img
                  src={bannerPreview}
                  alt={t("profile.banner")}
                  className="w-full h-full object-cover"
                  data-testid="edit-modal-banner-preview"
                />
              )}
              <input
                type="file"
                ref={bannerInputRef}
                accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
                onChange={handleFilePick("banner")}
                className="hidden"
                data-testid="edit-modal-banner-input"
              />
              <div className="absolute bottom-2 right-2 flex gap-2">
                <button
                  type="button"
                  onClick={() => bannerInputRef.current?.click()}
                  className="overlay-contrast inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium bg-zinc-950/85 text-white border border-zinc-700 hover:bg-zinc-900 transition"
                >
                  <Camera size={13} />
                  {t("profile.change_banner")}
                </button>
                {bannerPreview && (
                  <button
                    type="button"
                    onClick={() => handleRemoveImage("banner")}
                    className="overlay-contrast inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium bg-rose-700/90 text-white border border-rose-600/80 hover:bg-rose-700 transition"
                  >
                    <Trash2 size={13} />
                    {t("profile.remove_banner")}
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* Avatar */}
          <div className="flex items-center gap-4">
            <div className="w-16 h-16 rounded-full overflow-hidden bg-zinc-800 border-2 border-zinc-700 flex items-center justify-center text-xl font-bold text-zinc-200 shrink-0">
              {avatarPreview ? (
                <img
                  src={avatarPreview}
                  alt={displayName || username}
                  className="w-full h-full object-cover"
                  data-testid="edit-modal-avatar-preview"
                />
              ) : (
                <span>{initial}</span>
              )}
            </div>
            <input
              type="file"
              ref={avatarInputRef}
              accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
              onChange={handleFilePick("avatar")}
              className="hidden"
              data-testid="edit-modal-avatar-input"
            />
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => avatarInputRef.current?.click()}
                className="px-3 py-1.5 rounded-lg text-xs font-medium bg-zinc-800 text-zinc-200 border border-zinc-700 hover:bg-zinc-700 transition"
              >
                {t("settings.change_avatar")}
              </button>
              {avatarPreview && (
                <button
                  type="button"
                  onClick={() => handleRemoveImage("avatar")}
                  className="px-3 py-1.5 rounded-lg text-xs font-medium bg-rose-950/40 text-rose-300 border border-rose-800/60 hover:bg-rose-900/40 transition"
                >
                  {t("settings.remove_avatar")}
                </button>
              )}
            </div>
          </div>

          {/* Campos */}
          <div className="space-y-4">
            <div>
              <label htmlFor="modal-display-name" className="block text-xs font-medium text-zinc-300 mb-1">
                {t("settings.display_name")}
              </label>
              <input
                id="modal-display-name"
                type="text"
                maxLength={60}
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                data-testid="edit-modal-display-name"
                placeholder={t("settings.display_name_placeholder")}
                className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded-xl text-sm text-white focus:outline-none focus:border-pink-500"
              />
            </div>

            <div>
              <label htmlFor="modal-username" className="block text-xs font-medium text-zinc-300 mb-1">
                {t("settings.username")}
              </label>
              <div className="relative">
                <span className="absolute inset-y-0 left-3 flex items-center text-zinc-500 text-sm pointer-events-none">
                  @
                </span>
                <input
                  id="modal-username"
                  type="text"
                  maxLength={30}
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  data-testid="edit-modal-username"
                  className="w-full pl-8 pr-3 py-2 bg-zinc-950 border border-zinc-800 rounded-xl text-sm text-white focus:outline-none focus:border-pink-500"
                />
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label htmlFor="modal-bio" className="block text-xs font-medium text-zinc-300">
                  {t("settings.bio")}
                </label>
                <span className="text-xs text-zinc-500">{bio.length}/160</span>
              </div>
              <textarea
                id="modal-bio"
                rows={3}
                maxLength={160}
                value={bio}
                onChange={(e) => setBio(e.target.value)}
                data-testid="edit-modal-bio"
                placeholder={t("settings.bio_placeholder")}
                className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded-xl text-sm text-white focus:outline-none focus:border-pink-500 resize-none"
              />
            </div>
          </div>

          {error && (
            <p className="text-xs text-rose-400" role="alert">
              {error}
            </p>
          )}

          <div className="flex items-center justify-between gap-3 pt-2 border-t border-zinc-800">
            <Link
              to="/settings/account"
              onClick={onClose}
              className="text-xs text-pink-400 hover:text-pink-300 transition"
            >
              {t("profile.more_account_settings")} →
            </Link>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                disabled={saving}
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-zinc-800 hover:bg-zinc-700 text-zinc-200 transition"
              >
                {t("comments.cancel")}
              </button>
              <button
                type="submit"
                disabled={saving}
                data-testid="edit-modal-save-btn"
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-pink-600 hover:bg-pink-500 disabled:opacity-50 text-white transition"
              >
                {saving ? t("settings.saving") : t("settings.save_profile")}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
