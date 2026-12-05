export function Spinner({ className = "" }: { className?: string }) {
  return (
    <span
      className={`inline-block h-4 w-4 animate-spin rounded-full border-2 border-ink-300 border-t-brand-600 ${className}`}
    />
  );
}

export function LoadingScreen({ text = "加载中..." }: { text?: string }) {
  return (
    <div className="flex h-full items-center justify-center gap-3 text-sm text-ink-500">
      <Spinner />
      {text}
    </div>
  );
}
