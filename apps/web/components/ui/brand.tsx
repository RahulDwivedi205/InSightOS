/** Three ledger lines, the last one totalled in the accent colour. */
export function LogoMark({ className = "h-6 w-6", mono = false }: { className?: string; mono?: boolean }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
      <rect x="2" y="3" width="11" height="4" fill="currentColor" />
      <rect x="2" y="10" width="15" height="4" fill="currentColor" />
      <rect x="2" y="17" width="20" height="4" fill={mono ? "currentColor" : "var(--color-signal)"} />
    </svg>
  );
}

/** `mono` is for the orange backgrounds, where the accent bar would vanish. */
export function Logo({ className = "", mono = false }: { className?: string; mono?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-2.5 text-[21px] tracking-[-0.045em] ${className}`}>
      <LogoMark className="h-[22px] w-[22px]" mono={mono} />
      <span className="font-display">
        <span className="font-normal">insight</span>
        <span className="font-black">OS</span>
      </span>
    </span>
  );
}
