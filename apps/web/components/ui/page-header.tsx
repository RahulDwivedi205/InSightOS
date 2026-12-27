import type { ReactNode } from "react";

/** Each area prints on its own copy of the form. */
export type Copy = "white" | "canary" | "pink" | "mint" | "carbon";

const COPY: Record<Copy, string> = {
  white: "bg-white",
  canary: "bg-canary",
  pink: "bg-pink",
  mint: "bg-mint",
  carbon: "bg-ink text-white",
};

export function PageHeader({
  title,
  copy,
  art,
  artWidth = "w-[340px]",
  children,
  actions,
}: {
  title: ReactNode;
  copy: Copy;
  art?: ReactNode;
  artWidth?: string;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className={`sheet relative ${COPY[copy]}`}>
      <div className="flex items-stretch justify-between gap-8 px-5 pt-8 pb-10 sm:px-9 sm:pt-10 sm:pb-12">
        <div className="relative z-10 flex min-w-0 flex-col">
          <h1 className="headline text-[clamp(44px,7vw,88px)]">{title}</h1>
          {children && (
            <div className="mt-4 max-w-[52ch] text-[16px] leading-relaxed">{children}</div>
          )}
          {actions && <div className="mt-7 flex flex-wrap items-end gap-3">{actions}</div>}
        </div>
        {art && (
          <div className={`-my-4 hidden shrink-0 self-center md:block ${artWidth}`} aria-hidden="true">
            {art}
          </div>
        )}
      </div>
    </header>
  );
}
