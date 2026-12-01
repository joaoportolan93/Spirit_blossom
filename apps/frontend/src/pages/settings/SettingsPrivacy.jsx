import { useState, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, getUserSettings, updateUserSettings } from "../../services/api";
import { useAuth } from "../../hooks/useAuth";
import { SettingRow } from "../../components/settings/SettingRow";
import { ToggleSwitch } from "../../components/settings/ToggleSwitch";

export function SettingsPrivacy() {
  const { t } = useTranslation();
  const { user, setUser } = useAuth();
  const [isPrivate, setIsPrivate] = useState(user?.is_private ?? false);
  const [showPrivateNotice, setShowPrivateNotice] = useState(false);
  const [showLikesTab, setShowLikesTab] = useState(user?.show_likes_tab ?? true);
  const [termsAcceptedAt, setTermsAcceptedAt] = useState(user?.terms_accepted_at ?? null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [success, setSuccess] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let isMounted = true;
    async function load() {
      try {
        const data = await getUserSettings();
        if (isMounted && data) {
          if (data.terms_accepted_at !== undefined) {
            setTermsAcceptedAt(data.terms_accepted_at);
          }
          if (data.show_likes_tab !== undefined) {
            setShowLikesTab(data.show_likes_tab);
          }
          if (data.is_private !== undefined) {
            setIsPrivate(Boolean(data.is_private));
            return;
          }
        }
        if (isMounted && user?.username) {
          const profRes = await api.get(`/api/social/profile/${user.username}/`);
          if (isMounted && profRes?.data) {
            setIsPrivate(Boolean(profRes.data.is_private));
            if (profRes.data.show_likes_tab !== undefined) {
              setShowLikesTab(profRes.data.show_likes_tab);
            }
          }
        }
      } catch {
        // Fallback via auth context
      } finally {
        if (isMounted) setLoading(false);
      }
    }
    load();
    return () => {
      isMounted = false;
    };
  }, [user?.username]);

  // Oculta automaticamente o aviso de conta privada após alguns segundos
  useEffect(() => {
    if (!showPrivateNotice) return undefined;
    const timer = setTimeout(() => setShowPrivateNotice(false), 6000);
    return () => clearTimeout(timer);
  }, [showPrivateNotice]);

  const handlePrivateToggle = async (newValue) => {
    const previous = isPrivate;
    setIsPrivate(newValue);
    setSaving(true);
    setSuccess("");
    setError("");
    try {
      await api.patch("/api/users/profile/", { is_private: newValue });
      if (setUser) {
        setUser((prev) => ({ ...prev, is_private: newValue }));
      }
      setShowPrivateNotice(Boolean(newValue));
      setSuccess(t("profile.private_account_toggle_success"));
    } catch {
      setIsPrivate(previous);
      setShowPrivateNotice(false);
      setError(t("profile.private_account_toggle_error"));
    } finally {
      setSaving(false);
    }
  };

  const handleLikesTabToggle = async (newValue) => {
    const previous = showLikesTab;
    setShowLikesTab(newValue);
    setSaving(true);
    setSuccess("");
    setError("");
    try {
      await updateUserSettings({ show_likes_tab: newValue });
      if (setUser) {
        setUser((prev) => ({ ...prev, show_likes_tab: newValue }));
      }
      setSuccess(t("settings.saved", "Preferências atualizadas."));
    } catch {
      setShowLikesTab(previous);
      setError(t("settings.error_saving", "Erro ao salvar."));
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return <div className="text-sm text-zinc-500 py-4">{t("common.loading")}</div>;
  }

  return (
    <div className="space-y-6">
      <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 space-y-5">
        <h2 className="text-lg font-semibold text-white">{t("settings.visibility")}</h2>

        <div className="space-y-3">
          <div className="space-y-2">
            <SettingRow
              title={t("profile.private_account")}
              description={t("profile.private_account_help")}
              labelId="private-account-label"
            >
              <ToggleSwitch
                id="private-account"
                testId="private-account-toggle"
                checked={isPrivate}
                disabled={saving}
                onChange={handlePrivateToggle}
                ariaLabelledBy="private-account-label"
              />
            </SettingRow>
            {showPrivateNotice && (
              <p
                data-testid="private-account-notice"
                role="status"
                className="text-xs text-amber-400 px-1"
              >
                {t("settings.private_account_notice")}
              </p>
            )}
          </div>

          <SettingRow
            title={t("settings.show_likes_tab")}
            description={t("settings.show_likes_tab_desc")}
            labelId="show-likes-tab-label"
          >
            <ToggleSwitch
              id="show-likes-tab"
              testId="show-likes-tab-toggle"
              checked={showLikesTab}
              disabled={saving}
              onChange={handleLikesTabToggle}
              ariaLabelledBy="show-likes-tab-label"
            />
          </SettingRow>
        </div>

        {success && (
          <p data-testid="privacy-success" className="text-xs text-emerald-400">
            {success}
          </p>
        )}
        {error && (
          <p data-testid="privacy-error" className="text-xs text-rose-400">
            {error}
          </p>
        )}
      </div>

      {/* Documentos Legais e Aceite */}
      <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 space-y-2">
        <h3 className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
          {t("legal.settings_title")}
        </h3>
        <p className="text-xs text-zinc-400">{t("legal.settings_desc")}</p>
        <p data-testid="terms-accepted-status" className="text-xs text-zinc-300">
          {termsAcceptedAt
            ? t("legal.accepted_at", {
                date: new Date(termsAcceptedAt).toLocaleDateString(),
              })
            : t("legal.accepted_registered")}
        </p>
        <div className="flex items-center gap-4 pt-1 text-xs">
          <Link to="/terms" className="text-pink-400 hover:underline">
            {t("legal.terms_link")}
          </Link>
          <Link to="/privacy" className="text-pink-400 hover:underline">
            {t("legal.privacy_link")}
          </Link>
        </div>
      </div>
    </div>
  );
}

export default SettingsPrivacy;
