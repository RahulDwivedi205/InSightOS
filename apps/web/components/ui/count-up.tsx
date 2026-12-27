"use client";

import { useCountUp } from "@/lib/motion";

/** A figure that counts to its value. Screen readers only get the final number. */
export function CountUp({ value, format }: { value: number; format: (n: number) => string }) {
  const shown = useCountUp(value);
  return (
    <>
      <span aria-hidden="true" className="tabular-nums">
        {format(Math.round(shown))}
      </span>
      <span className="sr-only">{format(value)}</span>
    </>
  );
}
