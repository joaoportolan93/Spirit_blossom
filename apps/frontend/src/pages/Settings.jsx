import { useContext, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  Bell,
  ChevronLeft,
  Eye,
  HeartHandshake,
  LogOut,
  Palette,
  Settings as SettingsIcon,
  ShieldBan,
  SlidersHorizontal,
  User,
  VolumeX,
} from "lucide-react";
import { AuthContext } from "../hooks/useAuth";

function SettingsNavContent({ items, onSelectItem, onLogout, t }) {
  return (
    <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-2.5 space-y-2 shadow-lg">
      <nav className="space-y-1" aria-label={t("settings.title")}>
        {items.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              aria-label={item.label}
              onClick={onSelectItem}
              className={({ isActive }) =>
                `relative flex items-center gap-3 px-3 py-2.5 rounded-xl transition-colors ${
                  isActive
                    ? "bg-pink-500/15 text-white"
                    : "text-zinc-300 hover:bg-zinc-800/40 hover:text-white"
                }`
              }
            >
              {({ isActive }) => (
                <>
                  {isActive && (
                    <span
                      aria-hidden="true"
                      className="absolute left-0 top-2 bottom-2 w-1 rounded-r-full bg-pink-500"
                    />
                  )}
                  <span
                    aria-hidden="true"
                    className={`w-9 h-9 rounded-full flex items-center justify-center shrink-0 ${
                      isActive
                        ? "bg-pink-500/20 text-pink-400"
                        : "bg-zinc-800/80 text-zinc-400"
                    }`}
                  >
                    <Icon size={16} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <span className="text-sm font-semibold block truncate">{item.label}</span>
                    <span aria-hidden="true" className="text-xs text-zinc-500 block truncate">
                      {item.description}
                    </span>
                  </div>
                </>
              )}
            </NavLink>
          );
        })}
      </nav>

      <div className="pt-1">
        <button
          type="button"
          onClick={onLogout}
          data-testid="settings-logout-btn"
          className="w-full flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 text-xs sm:text-sm font-semibold text-rose-400 hover:bg-rose-500/10 hover:border-rose-500/30 transition"
        >
          <LogOut size={15} className="shrink-0" />
          <span>{t("settings.logout_action")}</span>
        </button>
      </div>
    </div>
  );
}

export function Settings() {
  const { t } = useTranslation();
  const auth = useContext(AuthContext);
  const navigate = useNavigate();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const navItems = [
    {
      to: "/settings/account",
      label: t("settings.account"),
      description: t("settings.account_nav_desc"),
      icon: User,
    },
    {
      to: "/settings/notifications",
      label: t("settings.notifications"),
      description: t("settings.notifications_nav_desc"),
      icon: Bell,
    },
    {
      to: "/settings/privacy",
      label: t("settings.visibility"),
      description: t("settings.visibility_nav_desc"),
      icon: Eye,
    },
    {
      to: "/settings/feed",
      label: t("settings.feed"),
      description: t("settings.feed_nav_desc"),
      icon: SlidersHorizontal,
    },
    {
      to: "/settings/appearance",
      label: t("settings.appearance"),
      description: t("settings.appearance_nav_desc"),
      icon: Palette,
    },
    {
      to: "/settings/circle",
      label: t("settings.circle"),
      description: t("settings.circle_nav_desc"),
      icon: HeartHandshake,
    },
    {
      to: "/settings/blocked",
      label: t("settings.blocked_accounts"),
      description: t("settings.blocked_nav_desc"),
      icon: ShieldBan,
    },
    {
      to: "/settings/muted",
      label: t("settings.muted_accounts"),
      description: t("settings.muted_nav_desc"),
      icon: VolumeX,
    },
  ];

  const handleLogout = async () => {
    if (auth?.logout) {
      await auth.logout();
    }
    navigate("/login");
  };

  return (
    <div className="max-w-6xl mx-auto py-8 px-4 sm:px-6 space-y-6">
      <header className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-bold text-white tracking-tight inline-flex items-center gap-2.5">
          <SettingsIcon size={22} className="text-zinc-400" aria-hidden="true" />
          <span>{t("settings.title")}</span>
        </h1>

        {/* Botão de alternância de categorias em mobile */}
        <button
          type="button"
          onClick={() => setMobileMenuOpen((v) => !v)}
          data-testid="settings-mobile-categories-btn"
          className="md:hidden inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-zinc-900 border border-zinc-800 text-zinc-200 hover:border-pink-500/60 transition shrink-0"
        >
          <ChevronLeft size={14} className={mobileMenuOpen ? "rotate-90 transition" : "transition"} />
          {t("settings.back_to_categories")}
        </button>
      </header>

      {/* Split 4/8 Direção C */}
      <div className="grid grid-cols-1 md:grid-cols-12 gap-6 items-start">
        <aside
          className={`md:col-span-4 md:sticky md:top-6 ${
            mobileMenuOpen ? "block" : "hidden md:block"
          }`}
        >
          <SettingsNavContent
            items={navItems}
            onSelectItem={() => setMobileMenuOpen(false)}
            onLogout={handleLogout}
            t={t}
          />
        </aside>

        <section className={`md:col-span-8 min-w-0 ${mobileMenuOpen ? "hidden md:block" : "block"}`}>
          <Outlet />
        </section>
      </div>
    </div>
  );
}
