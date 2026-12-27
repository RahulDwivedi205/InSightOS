import type { ReactNode } from "react";

export function Empty({
  art,
  title,
  children,
  action,
}: {
  art?: ReactNode;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="grid items-center gap-8 rounded-panel border-2 border-dashed border-control/50 p-7 sm:p-10 md:grid-cols-[1fr_auto]">
      <div>
        <h2 className="title max-w-md text-[28px]">{title}</h2>
        {children && (
          <p className="mt-3 max-w-lg text-[16px] leading-relaxed text-smoke">{children}</p>
        )}
        {action && <div className="mt-6">{action}</div>}
      </div>
      {art && <div className="w-full max-w-[300px] justify-self-center">{art}</div>}
    </div>
  );
}
