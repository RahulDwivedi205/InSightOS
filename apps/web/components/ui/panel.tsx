import type { ReactNode } from "react";

export function Panel({
  title,
  aside,
  className = "",
  children,
}: {
  title?: ReactNode;
  aside?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section className={`rounded-panel bg-white p-5 sm:p-7 ${className}`}>
      {(title || aside) && (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          {title && <h2 className="title text-[21px]">{title}</h2>}
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}
