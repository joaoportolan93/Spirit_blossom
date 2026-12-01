/**
 * SettingRow — Sub-card individual de configuração para Settings Direção C.
 */
export function SettingRow({ title, description, labelId, children, danger = false }) {
  return (
    <div className="flex items-center justify-between gap-4 px-4 py-3.5 rounded-xl border border-zinc-800 bg-zinc-950/70">
      <div className="min-w-0 flex-1">
        <span
          id={labelId}
          className={`text-sm font-semibold block ${danger ? "text-rose-300" : "text-white"}`}
        >
          {title}
        </span>
        {description && (
          <p className="text-xs text-zinc-400 mt-0.5 leading-relaxed">{description}</p>
        )}
      </div>

      {children && <div className="shrink-0">{children}</div>}
    </div>
  );
}
