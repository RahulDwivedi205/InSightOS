import { Check, CircleAlert, Info, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

type NoticeTone = "error" | "success" | "warning" | "info";
const NOTICE: Record<NoticeTone, { box: string; Icon: typeof Info }> = {
  error: { box: "bg-crimson-wash text-crimson", Icon: CircleAlert },
  success: { box: "bg-moss-wash text-moss", Icon: Check },
  warning: { box: "bg-amber-wash text-amber", Icon: TriangleAlert },
  info: { box: "bg-ink text-white", Icon: Info },
};

export function Notice({
  tone,
  children,
  action,
}: {
  tone: NoticeTone;
  children: ReactNode;
  action?: ReactNode;
}) {
  const { box, Icon } = NOTICE[tone];
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={`anim-rise flex items-start gap-3 rounded-control px-4 py-3.5 text-[15px] leading-snug ${box}`}
    >
      <Icon className="mt-px h-[18px] w-[18px] shrink-0" aria-hidden="true" />
      <div className="min-w-0 flex-1">{children}</div>
      {action}
    </div>
  );
}
