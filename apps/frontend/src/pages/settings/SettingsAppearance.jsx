import { useState, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { Globe, Moon, Monitor, Sun } from "lucide-react";
import { getUserSettings, updateUserSettings } from "../../services/api";
import { applyTheme, getInitialTheme } from "../../utils/theme";
import { useAuth } from "../../hooks/useAuth";

export function SettingsAppearance() {
  const { t, i18n } = useTranslation();
  const { user, setUser } = useAuth();

  const [theme, setTheme] = useState(getInitialTheme(user));
  const [language, setLanguage] = useState(i18n.language || "pt-BR");
  const [saving, setSaving] = useState(false);
  const [success, setSuccess] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let isMounted = true;
    async function load() {
      try {
        const data = await getUserSettings();
        if (isMounted && data) {
          if (data.theme) {
            setTheme(data.theme);
            applyTheme(data.theme);
          }
          if (data.language) {
            setLanguage(data.language);
          }
        }
      } catch {
        // Fallback pelo estado local
      }
    }
    load();
    return () => {
      isMounted = false;
    };
  }, []);

  const handleThemeChange = async (newTheme) => {
    const previous = theme;
    setTheme(newTheme);
    applyTheme(newTheme);
    setSaving(true);
    setSuccess("");
    setError("");

    try {
      await updateUserSettings({ theme: newTheme });
      if (setUser) {
        setUser((prev) => ({ ...(prev || {}), theme: newTheme }));
      }
      setSuccess(t("settings.appearance_updated"));
    } catch {
      setTheme(previous);
      applyTheme(previous);
      setError(t("settings.profile_update_error"));
    } finally {
      setSaving(false);
    }
  };

  const handleLanguageChange = async (newLang) => {
    const previous = language;
    setLanguage(newLang);
    i18n.changeLanguage(newLang);
    try {
      localStorage.setItem("language", newLang);
    } catch {
      // ignora
    }

    setSaving(true);
    setSuccess("");
    setError("");

    try {
      await updateUserSettings({ language: newLang });
      if (setUser) {
        setUser((prev) => ({ ...(prev || {}), language: newLang }));
      }
      setSuccess(t("settings.appearance_updated"));
    } catch {
      setLanguage(previous);
      i18n.changeLanguage(previous);
      setError(t("settings.profile_update_error"));
    } finally {
      setSaving(false);
    }
  };

  const themeOptions = [
    {
      id: "light",
      label: t("settings.theme_light"),
      desc: t("settings.theme_light_desc"),
      preview: "bg-zinc-100 border-zinc-300 text-zinc-900",
      icon: Sun,
      testId: "theme-light-btn",
    },
    {
      id: "dark",
      label: t("settings.theme_dark"),
      desc: t("settings.theme_dark_desc"),
      preview: "bg-zinc-900 border-zinc-700 text-zinc-100",
      icon: Moon,
      testId: "theme-dark-btn",
    },
    {
      id: "oled",
      label: t("settings.theme_oled"),
      desc: t("settings.theme_oled_desc"),
      preview: "bg-black border-zinc-800 text-white",
      icon: Monitor,
      testId: "theme-oled-btn",
    },
  ];

  const langOptions = [
    { id: "pt-BR", label: t("settings.lang_pt"), testId: "lang-pt-btn" },
    { id: "en", label: t("settings.lang_en"), testId: "lang-en-btn" },
  ];

  return (
    <div className="space-y-6">
      {/* Tema Visual */}
      <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 space-y-5">
        <div>
          <h2 className="text-lg font-semibold text-white">{t("settings.theme")}</h2>
          <p className="text-xs text-zinc-400 mt-1">{t("settings.theme_desc")}</p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
          {themeOptions.map((opt) => {
            const selected = theme === opt.id;
            const Icon = opt.icon;
            return (
              <button
                key={opt.id}
                type="button"
                data-testid={opt.testId}
                disabled={saving}
                onClick={() => handleThemeChange(opt.id)}
                className={`flex flex-col text-left p-4 rounded-xl border-2 transition ${
                  selected
                    ? "border-pink-500 bg-pink-500/10"
                    : "border-zinc-800 bg-zinc-950/60 hover:border-zinc-700"
                }`}
              >
                <div className="flex items-center justify-between w-full mb-3">
                  <div
                    className={`w-full h-11 rounded-lg border flex items-center justify-between px-3 ${opt.preview}`}
                  >
                    <Icon size={16} />
                    <div className="flex gap-1">
                      <span className="w-2 h-2 rounded-full bg-pink-500" />
                      <span className="w-6 h-2 rounded-full bg-current opacity-20" />
                    </div>
                  </div>
                </div>
                <span className="text-sm font-semibold text-white block">{opt.label}</span>
                <span className="text-xs text-zinc-400 mt-0.5 leading-snug">{opt.desc}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Idioma */}
      <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 space-y-5">
        <div className="flex items-start gap-3">
          <div className="w-9 h-9 rounded-full bg-zinc-800 border border-zinc-700 flex items-center justify-center text-pink-400 shrink-0">
            <Globe size={16} />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-white">{t("settings.language")}</h2>
            <p className="text-xs text-zinc-400 mt-0.5">{t("settings.language_desc")}</p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {langOptions.map((opt) => {
            const selected = language?.startsWith(opt.id.split("-")[0]);
            return (
              <button
                key={opt.id}
                type="button"
                data-testid={opt.testId}
                disabled={saving}
                onClick={() => handleLanguageChange(opt.id)}
                className={`px-4 py-3 rounded-xl border-2 text-left text-sm font-semibold transition flex items-center justify-between ${
                  selected
                    ? "border-pink-500 bg-pink-500/10 text-white"
                    : "border-zinc-800 bg-zinc-950/60 text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <span>{opt.label}</span>
                {selected && <span className="w-2.5 h-2.5 rounded-full bg-pink-500" />}
              </button>
            );
          })}
        </div>

        {success && (
          <p data-testid="appearance-success" className="text-xs text-emerald-400">
            {success}
          </p>
        )}
        {error && (
          <p data-testid="appearance-error" className="text-xs text-rose-400">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}

export default SettingsAppearance;
