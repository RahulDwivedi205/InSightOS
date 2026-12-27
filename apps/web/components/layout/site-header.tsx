"use client";

import { useState } from "react";
import Link from "next/link";
import { Menu, X } from "lucide-react";
import { NAV_LINKS } from "./nav-links";
import { Logo, SweepLink } from "@/components/ui";

export function SiteHeader() {
  const [open, setOpen] = useState(false);
  return (
    <header className="relative z-20">
      <div className="mx-auto flex h-20 max-w-[1440px] items-center justify-between gap-6 px-5 sm:px-8">
        <Link href="/" aria-label="InsightOS home">
          <Logo className="text-[24px]" mono />
        </Link>
        <nav aria-label="Main" className="hidden items-center gap-7 text-[15px] font-semibold xl:flex">
          {NAV_LINKS.map((item) => (
            <Link key={item.href} href={item.href} className="decoration-2 underline-offset-[6px] hover:underline">
              {item.label}
            </Link>
          ))}
        </nav>
        <div className="flex items-center gap-6">
          <Link
            href="/login"
            className="hidden text-[15px] font-medium decoration-2 underline-offset-[6px] hover:underline sm:block"
          >
            Log in
          </Link>
          <span className="hidden sm:block">
            <SweepLink href="/onboarding" tone="dark">
              Get Started
            </SweepLink>
          </span>
          <button
            type="button"
            className="-mr-2 grid h-11 w-11 place-items-center xl:hidden"
            aria-expanded={open}
            aria-controls="site-menu"
            aria-label={open ? "Close menu" : "Open menu"}
            onClick={() => setOpen(!open)}
          >
            {open ? <X className="h-6 w-6" /> : <Menu className="h-6 w-6" />}
          </button>
        </div>
      </div>
      {open && (
        <nav
          id="site-menu"
          aria-label="Main"
          className="anim-rise absolute inset-x-0 top-full bg-ink text-white px-5 py-4 sm:px-8 xl:hidden"
        >
          {[...NAV_LINKS, { href: "/login", label: "Log in" }, { href: "/onboarding", label: "Get Started" }].map(
            (item) => (
              <Link
                key={item.href}
                href={item.href}
                className="title block py-3 text-[22px] transition-colors hover:text-signal-lift"
              >
                {item.label}
              </Link>
            )
          )}
        </nav>
      )}
    </header>
  );
}
