import type { Citation } from "../lib/types";

export function CitationList({ citations }: { citations: Citation[] }) {
  if (!citations?.length) return null;
  return (
    <div className="mt-3 space-y-1.5">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-400">
        引用来源
      </div>
      <div className="flex flex-wrap gap-2">
        {citations.map((c) => (
          <div
            key={`${c.source_id}-${c.document_id}-${c.chunk_index}`}
            className="group flex max-w-full items-center gap-2 rounded-lg border border-ink-200 bg-ink-50 px-2.5 py-1.5 text-xs text-ink-600"
            title={c.title}
          >
            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-brand-100 font-semibold text-brand-700">
              {c.source_id}
            </span>
            <span className="truncate">{c.title}</span>
            {c.page != null && <span className="shrink-0 text-ink-400">p.{c.page}</span>}
            {c.score != null && (
              <span className="shrink-0 text-ink-400">{c.score.toFixed(2)}</span>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
