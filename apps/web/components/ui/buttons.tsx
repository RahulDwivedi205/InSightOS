import Link from "next/link";
import { ChevronsRight } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";

type SweepTone = "signal" | "light" | "dark";
const SWEEP: Record<SweepTone, string> = {
  signal: "sweep",
  light: "sweep sweep-light",
  dark: "sweep sweep-dark",
};

function SweepFace({ children }: { children: ReactNode }) {
  return (
    <>
      <span className="sweep-tile" aria-hidden="true" />
      <ChevronsRight className="sweep-icon h-[18px] w-[18px]" aria-hidden="true" />
      <span className="sweep-label">{children}</span>
    </>
  );
}

export function SweepLink({
  href,
  tone = "signal",
  children,
}: {
  href: string;
  tone?: SweepTone;
  children: ReactNode;
}) {
  return (
    <Link href={href} className={SWEEP[tone]}>
      <SweepFace>{children}</SweepFace>
    </Link>
  );
}

export function SweepButton({
  tone = "signal",
  className = "",
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: SweepTone }) {
  return (
    <button {...rest} className={`${SWEEP[tone]} ${className}`}>
      <SweepFace>{children}</SweepFace>
    </button>
  );
}
