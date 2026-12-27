import { useId, useState } from "react";
import { Info } from "lucide-react";

/** A figure's name with its definition one click away, in place. */
export function Defined({ title, definition }: { title: string; definition?: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  if (!definition) return <>{title}</>;
  return (
    <span className="relative inline-flex items-center gap-1">
      {title}
      <button
        type="button"
        aria-label={`Definition of ${title}`}
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
        className="-my-2 grid h-9 w-9 place-items-center opacity-65 transition-opacity hover:opacity-100"
      >
        <Info className="h-[17px] w-[17px]" aria-hidden="true" />
      </button>
      {open && (
        <span
          id={id}
          role="status"
          className="anim-rise absolute top-full left-0 z-30 mt-1 w-[260px] rounded-control bg-ink px-4 py-3 text-[14px] leading-snug font-normal text-white"
        >
          {definition}
        </span>
      )}
    </span>
  );
}
