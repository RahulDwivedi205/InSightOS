"use client";

import { useEffect, useRef, useState } from "react";

export const prefersReducedMotion = () =>
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Run a draw loop only while the element is on screen and the tab is visible. */
export function runWhileVisible(el: Element, frame: (seconds: number) => void): () => void {
  let handle = 0;
  let visible = false;
  const loop = (ms: number) => {
    frame(ms / 1000);
    handle = requestAnimationFrame(loop);
  };
  const update = () => {
    cancelAnimationFrame(handle);
    if (visible && !document.hidden) handle = requestAnimationFrame(loop);
  };
  const observer = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    update();
  });
  observer.observe(el);
  document.addEventListener("visibilitychange", update);
  return () => {
    cancelAnimationFrame(handle);
    observer.disconnect();
    document.removeEventListener("visibilitychange", update);
  };
}

/** Moves from the last shown number to the new one. */
export function useCountUp(target: number, ms = 900): number {
  const [shown, setShown] = useState(target);
  const from = useRef(0);
  useEffect(() => {
    const start = from.current;
    if (prefersReducedMotion() || start === target) {
      from.current = target;
      setShown(target);
      return;
    }
    let handle = 0;
    let began: number | null = null;
    const step = (now: number) => {
      began ??= now;
      const t = Math.min(1, (now - began) / ms);
      const value = start + (target - start) * (1 - (1 - t) ** 4);
      from.current = value;
      setShown(t === 1 ? target : value);
      if (t < 1) handle = requestAnimationFrame(step);
    };
    handle = requestAnimationFrame(step);
    // Browsers pause frames in background tabs; never leave a half-counted figure on screen.
    const settle = setTimeout(() => {
      cancelAnimationFrame(handle);
      from.current = target;
      setShown(target);
    }, ms + 150);
    return () => {
      cancelAnimationFrame(handle);
      clearTimeout(settle);
    };
  }, [target, ms]);
  return shown;
}
