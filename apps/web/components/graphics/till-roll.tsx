"use client";

import { useEffect, useRef, useState } from "react";
import { OrderReceipt } from "./receipts";

type Phase = "loading" | "ready" | "unavailable";

/** The 3D till roll. Loads after the page is usable; without WebGL the paper receipt stands in. */
export function TillRoll({ className = "" }: { className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [phase, setPhase] = useState<Phase>("loading");

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    let cancelled = false;
    let unmount = () => {};
    import("./till-roll-scene")
      .then(({ mountTillRoll }) => (cancelled ? undefined : mountTillRoll(canvas)))
      .then((dispose) => {
        if (!dispose) return;
        if (cancelled) return dispose();
        unmount = dispose;
        setPhase("ready");
      })
      .catch(() => !cancelled && setPhase("unavailable"));
    return () => {
      cancelled = true;
      unmount();
    };
  }, []);

  return (
    <div className={className} aria-hidden="true">
      {phase === "unavailable" ? (
        <div className="grid h-full place-items-center">
          <OrderReceipt className="anim-print rotate-3" />
        </div>
      ) : (
        <canvas
          ref={canvasRef}
          className={`block h-full w-full transition-opacity duration-500 ${
            phase === "ready" ? "opacity-100" : "opacity-0"
          }`}
        />
      )}
    </div>
  );
}
