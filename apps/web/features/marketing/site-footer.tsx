import Link from "next/link";
import { ShopArt } from "@/components/graphics/illustrations";
import { NAV_LINKS } from "@/components/layout/nav-links";
import { Logo, SweepLink } from "@/components/ui";

export function SiteFooter() {
  return (
    <footer className="relative bg-ember">
      <div className="mx-auto max-w-[1440px] px-5 pt-20 pb-10 sm:px-8">
        <div className="grid items-center gap-12 md:grid-cols-[1.5fr_1fr]">
          <div>
            <h2 className="headline text-[clamp(54px,9vw,144px)] tracking-[-0.05em]">
              Bring your receipts
            </h2>
            <div className="mt-9">
              <SweepLink href="/signup" tone="dark">
                Create an account
              </SweepLink>
            </div>
          </div>
          <div className="max-w-[380px]">
            <ShopArt />
          </div>
        </div>
        <div className="mt-20 flex flex-wrap items-center justify-between gap-x-10 gap-y-6 border-t-2 border-ink pt-7">
          <Logo mono />
          <nav aria-label="Footer" className="flex flex-wrap gap-x-7 gap-y-3 text-[15px] font-semibold">
            {NAV_LINKS.map((l) => (
              <Link key={l.href} href={l.href} className="decoration-2 underline-offset-[6px] hover:underline">
                {l.label}
              </Link>
            ))}
          </nav>
        </div>
      </div>
    </footer>
  );
}
