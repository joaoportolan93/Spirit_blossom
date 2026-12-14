import { useState, useEffect, useCallback } from "react";
import { useTranslation } from "react-i18next";
import { SlidersHorizontal, Info } from "lucide-react";
import { useAuth } from "../../hooks/useAuth";
import { SettingRow } from "../../components/settings/SettingRow";
import { ToggleSwitch } from "../../components/settings/ToggleSwitch";
import {
  getUserSettings,
  updateUserSettings,
  getFeedFeedbacks,
  deleteFeedFeedback,
  deleteFeedHistory,
} from "../../services/api";

function formatFeedbackDescription(item, t) {
  if (item.post_removed) {
    return t("settings.feed_post_removed");
  }
  if (item.feedback_type === "less_author") {
    return item.author_username
      ? t("settings.feed_item_less_author_named", { username: item.author_username })
      : t("settings.feed_item_less_author_generic");
  }
  const baseLabel =
    item.feedback_type === "hide_post"
      ? t("settings.feed_item_hide_post")
      : item.feedback_type === "less_similar"
      ? t("settings.feed_item_less_similar")
      : `${item.feedback_type}${item.value ? `: ${item.value}` : ""}`;

  const details = [];
  if (item.author_username) details.push(`@${item.author_username}`);
  if (item.post_excerpt) details.push(`"${item.post_excerpt}"`);
  return details.length > 0 ? `${baseLabel} · ${details.join(" — ")}` : baseLabel;
}

export function SettingsFeed() {
  const { t } = useTranslation();
  const { user, setUser } = useAuth();

  const [algorithmicEnabled, setAlgorithmicEnabled] = useState(
    user?.algorithmic_feed_enabled !== false
  );
  const [loadingSettings, setLoadingSettings] = useState(true);
  const [savingToggle, setSavingToggle] = useState(false);
  const [toggleStatus, setToggleStatus] = useState(null);
  const [infoOpen, setInfoOpen] = useState(false);

  const [feedbacks, setFeedbacks] = useState([]);
  const [feedbacksLoading, setFeedbacksLoading] = useState(true);
  const [feedbacksError, setFeedbacksError] = useState("");
  const [removingId, setRemovingId] = useState(null);

  const loadFeedbacks = useCallback(async (signal) => {
    setFeedbacksLoading(true);
    setFeedbacksError("");
    try {
      const data = await getFeedFeedbacks({ signal });
      if (!signal?.aborted) {
        setFeedbacks(Array.isArray(data?.items) ? data.items : []);
      }
    } catch {
      if (!signal?.aborted) {
        setFeedbacksError(t("settings.feed_feedbacks_error"));
      }
    } finally {
      if (!signal?.aborted) {
        setFeedbacksLoading(false);
      }
    }
  }, [t]);

  useEffect(() => {
    const controller = new AbortController();
    let mounted = true;

    async function loadInitial() {
      try {
        const settings = await getUserSettings();
        if (mounted && settings?.algorithmic_feed_enabled !== undefined) {
          setAlgorithmicEnabled(Boolean(settings.algorithmic_feed_enabled));
        }
      } catch {
        // Fallback para AuthContext
      } finally {
        if (mounted) setLoadingSettings(false);
      }
    }

    loadInitial();
    loadFeedbacks(controller.signal);

    return () => {
      mounted = false;
      controller.abort();
    };
  }, [loadFeedbacks]);

  const handleToggleAlgorithmic = async (nextValue) => {
    if (savingToggle) return;
    const previous = algorithmicEnabled;
    setAlgorithmicEnabled(nextValue);
    setSavingToggle(true);
    setToggleStatus(null);

    try {
      const updated = await updateUserSettings({ algorithmic_feed_enabled: nextValue });
      const resolvedValue =
        updated?.algorithmic_feed_enabled !== undefined
          ? Boolean(updated.algorithmic_feed_enabled)
          : nextValue;
      setAlgorithmicEnabled(resolvedValue);
      if (setUser) {
        setUser((prev) => (prev ? { ...prev, algorithmic_feed_enabled: resolvedValue } : prev));
      }

      if (!resolvedValue) {
        try {
          await deleteFeedHistory();
          setFeedbacks([]);
          setFeedbacksError("");
          setToggleStatus({
            kind: "success",
            text: t("settings.feed_disabled_history_cleared"),
          });
        } catch {
          setToggleStatus({
            kind: "error",
            text: t("settings.feed_disabled_history_partial_error"),
          });
        }
      } else {
        setToggleStatus({ kind: "success", text: t("settings.feed_saved") });
      }
    } catch {
      setAlgorithmicEnabled(previous);
      setToggleStatus({ kind: "error", text: t("settings.feed_error_saving") });
    } finally {
      setSavingToggle(false);
    }
  };

  const handleRemoveFeedback = async (id) => {
    if (removingId) return;
    setRemovingId(id);
    setFeedbacksError("");
    try {
      await deleteFeedFeedback(id);
      setFeedbacks((prev) => prev.filter((item) => item.id !== id));
    } catch {
      setFeedbacksError(t("settings.feed_feedbacks_error"));
    } finally {
      setRemovingId(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* 1. Personalização do Para você */}
      <section className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 space-y-4">
        <div className="flex items-center gap-2">
          <SlidersHorizontal size={18} className="text-pink-400" aria-hidden="true" />
          <div>
            <h2 className="text-lg font-semibold text-white">{t("settings.feed_title")}</h2>
            <p className="text-xs text-zinc-400">{t("settings.feed_subtitle")}</p>
          </div>
        </div>

        {loadingSettings ? (
          <div data-testid="feed-settings-loading" className="text-sm text-zinc-500 py-2">
            {t("common.loading")}
          </div>
        ) : (
          <SettingRow
            title={t("settings.feed_algorithmic_title")}
            titleExtra={
              <div className="relative inline-flex items-center">
                <button
                  type="button"
                  data-testid="feed-info-trigger"
                  aria-label={t("settings.feed_disabled_notice_title")}
                  aria-expanded={infoOpen}
                  onMouseEnter={() => setInfoOpen(true)}
                  onMouseLeave={() => setInfoOpen(false)}
                  onFocus={() => setInfoOpen(true)}
                  onBlur={() => setInfoOpen(false)}
                  onClick={() => setInfoOpen((prev) => !prev)}
                  className="inline-flex items-center justify-center rounded-full p-0.5 text-zinc-400 hover:text-pink-400 focus:text-pink-400 focus:outline-none transition"
                >
                  <Info size={15} aria-hidden="true" />
                </button>
                {infoOpen && (
                  <div
                    role="tooltip"
                    data-testid="feed-info-tooltip"
                    className="absolute left-0 top-full mt-2 w-72 sm:w-80 rounded-xl border border-zinc-700 bg-zinc-900 p-3.5 text-xs font-normal text-zinc-200 shadow-2xl z-30 space-y-1.5 leading-relaxed"
                  >
                    <p className="font-semibold text-white">
                      {t("settings.feed_disabled_notice_title")}
                    </p>
                    <p>{t("settings.feed_disabled_notice_body")}</p>
                    <p className="text-zinc-400">{t("settings.feed_disabled_notice_reenable")}</p>
                  </div>
                )}
              </div>
            }
            description={t("settings.feed_algorithmic_desc")}
            labelId="feed-algorithmic-label"
          >
            <ToggleSwitch
              id="feed-algorithmic-toggle"
              testId="feed-algorithmic-toggle"
              checked={algorithmicEnabled}
              disabled={savingToggle}
              ariaLabelledBy="feed-algorithmic-label"
              onChange={handleToggleAlgorithmic}
            />
          </SettingRow>
        )}

        {toggleStatus && (
          <p
            data-testid="feed-toggle-status"
            className={`text-xs px-3 py-2 rounded-lg border ${
              toggleStatus.kind === "error"
                ? "text-rose-300 bg-rose-950/40 border-rose-900/50"
                : "text-emerald-300 bg-emerald-950/40 border-emerald-900/50"
            }`}
          >
            {toggleStatus.text}
          </p>
        )}
      </section>

      {/* 2. Seus ajustes no feed */}
      <section className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 space-y-4">
        <div>
          <h3 className="text-base font-semibold text-white">
            {t("settings.feed_adjustments_title")}
          </h3>
          <p className="text-xs text-zinc-400 mt-0.5">{t("settings.feed_adjustments_desc")}</p>
        </div>

        {feedbacksError && (
          <p
            data-testid="feed-feedbacks-error"
            className="text-xs text-rose-300 bg-rose-950/40 border border-rose-900/50 rounded-lg px-3 py-2"
          >
            {feedbacksError}
          </p>
        )}

        {feedbacksLoading ? (
          <p data-testid="feed-feedbacks-loading" className="text-xs text-zinc-500 py-2">
            {t("common.loading")}
          </p>
        ) : feedbacks.length === 0 ? (
          <p data-testid="feed-feedbacks-empty" className="text-xs text-zinc-400 py-2">
            {t("settings.feed_feedbacks_empty")}
          </p>
        ) : (
          <ul className="divide-y divide-zinc-800/80">
            {feedbacks.map((item) => (
              <li
                key={item.id}
                className="py-3 flex items-center justify-between gap-4 text-xs text-zinc-200"
              >
                <span className={item.post_removed ? "text-zinc-500 italic" : "text-zinc-200"}>
                  {formatFeedbackDescription(item, t)}
                </span>
                <button
                  type="button"
                  data-testid={`remove-feedback-${item.id}`}
                  disabled={removingId === item.id}
                  onClick={() => handleRemoveFeedback(item.id)}
                  className="shrink-0 px-3 py-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-zinc-200 font-medium transition disabled:opacity-50"
                >
                  {t("settings.feed_remove_adjustment")}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
