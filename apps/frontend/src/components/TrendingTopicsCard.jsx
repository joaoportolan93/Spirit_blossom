import { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Hash, TrendingUp } from "lucide-react";
import { getTrendingHashtags } from "../services/api";

/**
 * TrendingTopicsCard — Quadro compacto de assuntos/hashtags em alta para a sidebar direita.
 * Oculta-se quando não há hashtags populares disponíveis.
 */
export function TrendingTopicsCard({ limit = 6 }) {
  const { t } = useTranslation();
  const [tags, setTags] = useState([]);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let isMounted = true;
    getTrendingHashtags(limit)
      .then((items) => {
        if (isMounted) {
          setTags(Array.isArray(items) ? items : []);
        }
      })
      .catch(() => {
        if (isMounted) setTags([]);
      })
      .finally(() => {
        if (isMounted) setLoaded(true);
      });

    return () => {
      isMounted = false;
    };
  }, [limit]);

  if (!loaded || tags.length === 0) {
    return null;
  }

  return (
    <section
      data-testid="trending-topics-card"
      aria-label={t("explore.trending_tags")}
      className="bg-zinc-900 border border-zinc-800 rounded-2xl p-4 space-y-3"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xs font-semibold text-zinc-400 uppercase tracking-wider inline-flex items-center gap-1.5">
          <TrendingUp size={13} className="text-pink-400" aria-hidden="true" />
          <span>{t("explore.trending_tags")}</span>
        </h2>
        <Link
          to="/explore"
          className="text-[11px] font-medium text-pink-400 hover:underline"
        >
          {t("nav.explore")}
        </Link>
      </div>

      <ul className="space-y-1.5">
        {tags.map((tag) => (
          <li key={tag.name}>
            <Link
              to={`/explore?hashtag=${encodeURIComponent(tag.name)}`}
              data-testid={`sidebar-trending-tag-${tag.name}`}
              className="flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl hover:bg-zinc-800/60 transition group"
            >
              <span className="inline-flex items-center gap-1.5 text-sm font-medium text-zinc-100 group-hover:text-pink-400 truncate">
                <Hash size={13} className="text-pink-400 shrink-0" aria-hidden="true" />
                <span className="truncate">{tag.name}</span>
              </span>
              <span className="text-[11px] text-zinc-500 shrink-0">
                {tag.posts_count}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
