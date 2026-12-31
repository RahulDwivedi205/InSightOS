"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { LogOut, Menu, Store as StoreIcon, X } from "lucide-react";
import { fetchApiHealth } from "@/lib/api";
import { logOut, restoreStore } from "@/lib/auth";
import { useSession } from "@/lib/session";
import { useMe } from "@/lib/use-me";
import { NAV_LINKS } from "./nav-links";
import { DemoNotice } from "./demo-notice";
import { VerifyEmailNotice } from "./verify-email-notice";
import { Logo } from "@/components/ui";

function ApiStatus() {
  const [online, setOnline] = useState<boolean | null>(null);
  useEffect(() => {
    fetchApiHealth().then((h) => setOnline(h !== null));
  }, []);
  return (
    <div className="flex items-center gap-2.5 px-3 text-[13px] text-smoke-2">
      <span
        className={`h-2 w-2 rounded-full ${
          online === null ? "bg-smoke-2" : online ? "bg-[#4cc38a]" : "bg-signal-lift"
        }`}
      />
      {online === null ? "Checking API" : online ? "API connected" : "API offline"}
    </div>
  );
}

function LogOutButton() {
  const router = useRouter();
  const { token } = useSession();
  if (!token) return null;
  return (
    <button
      type="button"
      onClick={async () => {
        await logOut();
        router.push("/login");
      }}
      className="flex h-10 w-full items-center gap-2.5 px-3.5 text-[15px] font-medium text-smoke-2 transition-colors hover:text-white"
    >
      <LogOut className="h-[17px] w-[17px]" aria-hidden="true" />
      Log out
    </button>
  );
}

function Sidebar({ pathname, onNavigate }: { pathname: string; onNavigate?: () => void }) {
  const guest = Boolean(useMe()?.is_guest);
  return (
    <div className="flex h-full flex-col py-6 pr-10 pl-4 text-white">
      <Link href="/" className="px-3" onClick={onNavigate} aria-label="InsightOS home">
        <Logo />
      </Link>
      <nav aria-label="Main" className="mt-10 flex flex-col gap-1">
        {NAV_LINKS.map(({ href, label, icon: Icon, tab }) => {
          const active = pathname === href;
          return (
            <Link
              key={href}
              href={href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={`group relative flex h-12 items-center gap-3.5 pr-3 pl-3 text-[16px] font-semibold transition-colors ${
                active ? `${tab} -mr-10 text-ink` : "text-smoke-2 hover:text-white"
              }`}
            >
              <Icon className="h-[19px] w-[19px]" strokeWidth={2.1} aria-hidden="true" />
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="mt-auto space-y-5 pt-8">
        {!guest && (
        <Link
          href="/onboarding"
          onClick={onNavigate}
          aria-current={pathname === "/onboarding" ? "page" : undefined}
          className={`flex h-11 items-center gap-2.5 rounded-control border px-3.5 text-[15px] font-medium transition-colors hover:border-white hover:bg-white hover:text-ink ${
            pathname === "/onboarding" ? "border-white" : "border-white/25"
          }`}
        >
          <StoreIcon className="h-[17px] w-[17px]" aria-hidden="true" />
          Store setup
        </Link>
        )}
        <LogOutButton />
        <ApiStatus />
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const { token, storeId, ready } = useSession();

  // A session from before stores were restored at sign-in, or one whose store was deleted.
  useEffect(() => {
    if (ready && token && !storeId) void restoreStore(token);
  }, [ready, token, storeId]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [open]);

  return (
    <div className="min-h-screen bg-paper lg:pl-[272px] print:bg-white print:pl-0">
      <aside className="fixed inset-y-0 left-0 hidden w-[272px] overflow-hidden bg-ink lg:block print:hidden">
        <Sidebar pathname={pathname} />
        <div className="sprocket pointer-events-none absolute inset-y-0 right-0 w-7 bg-paper" aria-hidden="true" />
      </aside>

      <div className="sticky top-0 z-30 flex h-16 items-center justify-between bg-ink px-5 text-white lg:hidden print:hidden">
        <Link href="/" aria-label="InsightOS home">
          <Logo />
        </Link>
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-label="Open menu"
          aria-expanded={open}
          className="-mr-2 grid h-11 w-11 place-items-center"
        >
          <Menu className="h-6 w-6" />
        </button>
      </div>

      {open && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button
            type="button"
            aria-label="Close menu"
            tabIndex={-1}
            className="absolute inset-0 bg-ink/60"
            onClick={() => setOpen(false)}
          />
          <div className="anim-rise absolute inset-y-0 right-0 w-[290px] max-w-[85vw] overflow-y-auto bg-ink">
            <Sidebar pathname={pathname} onNavigate={() => setOpen(false)} />
            <button
              type="button"
              autoFocus
              aria-label="Close menu"
              onClick={() => setOpen(false)}
              className="absolute top-4 right-3 grid h-11 w-11 place-items-center text-white"
            >
              <X className="h-6 w-6" />
            </button>
          </div>
        </div>
      )}

      <main className="mx-auto max-w-[1320px] space-y-6 px-4 pt-6 pb-24 sm:px-7 lg:pt-8 lg:pl-4">
        <DemoNotice />
        <VerifyEmailNotice />
        {children}
      </main>
    </div>
  );
}
