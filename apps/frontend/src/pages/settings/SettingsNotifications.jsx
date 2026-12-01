import { useState, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { getUserSettings, updateUserSettings } from "../../services/api";
import { useFeatureFlags } from "../../hooks/useFeatureFlags";
import { usePushNotifications } from "../../hooks/usePushNotifications";
import { SettingRow } from "../../components/settings/SettingRow";
import { ToggleSwitch } from "../../components/settings/ToggleSwitch";

export function SettingsNotifications() {
  const { t } = useTranslation();
  const { isEnabled } = useFeatureFlags();
  const pushEnabled = isEnabled("push_notifications");

  const {
    permission,
    isSupported,
    isRegistered,
    loading: pushLoading,
    error: pushError,
    requestAndRegister,
  } = usePushNotifications();

  const [prefs, setPrefs] = useState({
    notify_likes: true,
    notify_comments: true,
    notify_follows: true,
    notify_mentions: true,
  });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [pushPromptVisible, setPushPromptVisible] = useState(false);
  const [success, setSuccess] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let isMounted = true;
    async function load() {
      try {
        const data = await getUserSettings();
        if (isMounted && data) {
          setPrefs({
            notify_likes: data.notify_likes ?? true,
            notify_comments: data.notify_comments ?? true,
            notify_follows: data.notify_follows ?? true,
            notify_mentions: data.notify_mentions ?? true,
          });
        }
      } catch {
        if (isMounted) setError(t("errors.generic"));
      } finally {
        if (isMounted) setLoading(false);
      }
    }
    load();
    return () => {
      isMounted = false;
    };
  }, [t]);

  const handleToggle = async (field) => {
    const newValue = !prefs[field];
    const previous = prefs[field];
    setPrefs((prev) => ({ ...prev, [field]: newValue }));
    setSaving(true);
    setSuccess("");
    setError("");

    try {
      await updateUserSettings({ [field]: newValue });
      setSuccess(t("settings.notifications_updated"));

      if (pushEnabled && isSupported && !isRegistered && permission !== "granted") {
        setPushPromptVisible(true);
      }
    } catch {
      setPrefs((prev) => ({ ...prev, [field]: previous }));
      setError(t("settings.notifications_update_error"));
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return <div className="text-sm text-zinc-500 py-4">{t("common.loading")}</div>;
  }

  const items = [
    {
      field: "notify_likes",
      label: t("settings.notify_likes"),
      description: t("settings.notify_likes_desc"),
      testId: "notify-likes-toggle",
    },
    {
      field: "notify_comments",
      label: t("settings.notify_comments"),
      description: t("settings.notify_comments_desc"),
      testId: "notify-comments-toggle",
    },
    {
      field: "notify_follows",
      label: t("settings.notify_follows"),
      description: t("settings.notify_follows_desc"),
      testId: "notify-follows-toggle",
    },
    {
      field: "notify_mentions",
      label: t("settings.notify_mentions"),
      description: t("settings.notify_mentions_desc"),
      testId: "notify-mentions-toggle",
    },
  ];

  const showPushHint =
    pushPromptVisible && pushEnabled && isSupported && !isRegistered && permission !== "granted";

  return (
    <div className="space-y-6">
      <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 space-y-5">
        <div>
          <h2 className="text-lg font-semibold text-white">{t("settings.notifications")}</h2>
          <p className="text-xs text-zinc-400 mt-1">{t("settings.notifications_subtitle")}</p>
        </div>

        <div className="space-y-3">
          {items.map((item) => {
            const labelId = `${item.field}-label`;
            return (
              <SettingRow
                key={item.field}
                title={item.label}
                description={item.description}
                labelId={labelId}
              >
                <ToggleSwitch
                  id={item.field}
                  testId={item.testId}
                  checked={prefs[item.field]}
                  disabled={saving}
                  onChange={() => handleToggle(item.field)}
                  ariaLabelledBy={labelId}
                />
              </SettingRow>
            );
          })}
        </div>

        {showPushHint && (
          <div
            data-testid="push-contextual-banner"
            className="p-4 rounded-xl border border-pink-500/30 bg-zinc-950/80 flex flex-wrap items-center justify-between gap-3"
          >
            <div className="min-w-0 flex-1">
              <p className="text-xs font-medium text-zinc-200">
                {t("settings.push_contextual_prompt")}
              </p>
              {permission === "denied" && (
                <p className="text-xs text-amber-400 mt-1">{t("settings.push_denied_help")}</p>
              )}
              {pushError && (
                <p className="text-xs text-rose-400 mt-1" data-testid="push-error">
                  {pushError}
                </p>
              )}
            </div>

            {permission !== "denied" && (
              <button
                type="button"
                data-testid="enable-push-btn"
                onClick={requestAndRegister}
                disabled={pushLoading}
                className="px-3.5 py-1.5 text-xs font-semibold rounded-xl bg-pink-600 hover:bg-pink-500 text-white disabled:opacity-50 transition shrink-0"
              >
                {pushLoading ? "..." : t("settings.push_enable")}
              </button>
            )}
          </div>
        )}

        {success && (
          <p data-testid="notifications-success" className="text-xs text-emerald-400">
            {success}
          </p>
        )}
        {error && (
          <p data-testid="notifications-error" className="text-xs text-rose-400">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}

export default SettingsNotifications;
