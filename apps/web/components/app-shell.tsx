"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  BarChart3,
  Bot,
  Database,
  LogOut,
  Menu,
  Rocket,
  Settings,
  Store as StoreIcon,
  TrendingUp,
  User,
  X,
} from "lucide-react";
import { useAppContext } from "@/components/app-context";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

const APP_NAV_GROUPS = [
  {
    label: "Workspace",
    items: [
      { href: "/dashboard", label: "Dashboard", icon: BarChart3 },
      { href: "/data", label: "Data & Imports", icon: Database },
    ],
  },
  {
    label: "Intelligence",
    items: [
      { href: "/forecasts", label: "Forecasts", icon: TrendingUp },
      { href: "/alerts", label: "Anomaly Alerts", icon: Activity },
      { href: "/analyst", label: "AI Analyst", icon: Bot },
    ],
  },
  {
    label: "System",
    items: [
      { href: "/onboarding", label: "Onboarding", icon: Rocket },
      { href: "/settings", label: "Settings", icon: Settings },
    ],
  },
];

function BrandMark() {
  return (
    <Link href="/" className="flex items-center gap-2.5">
      <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-zinc-950 text-[11px] font-bold tracking-tight text-white shadow-xs">
        IO
      </span>
      <div className="flex flex-col leading-none">
        <span className="text-sm font-semibold tracking-tight text-zinc-950">InsightOS</span>
        <span className="text-[10px] font-medium text-zinc-500">Commerce AI</span>
      </div>
    </Link>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const { activeStore, storeId, token, userEmail, signOut } = useAppContext();

  // Render clean marketing header on the Landing Page (/)
  if (pathname === "/") {
    return (
      <div className="flex min-h-screen flex-col bg-[#fafafa]">
        <header className="sticky top-0 z-40 border-b border-zinc-200/80 bg-white/85 backdrop-blur-md">
          <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
            <BrandMark />
            <nav className="hidden items-center gap-6 text-sm text-zinc-600 md:flex">
              <a href="#features" className="transition-colors hover:text-zinc-950">
                Capabilities
              </a>
              <a href="#trust" className="transition-colors hover:text-zinc-950">
                Trust & Security
              </a>
              <Link href="/dashboard" className="transition-colors hover:text-zinc-950">
                Dashboard
              </Link>
            </nav>
            <div className="flex items-center gap-2">
              <Link
                href="/onboarding"
                className="rounded-lg bg-zinc-900 px-3.5 py-1.5 text-sm font-medium text-white transition-colors hover:bg-zinc-800"
              >
                Open Workspace
              </Link>
            </div>
          </div>
        </header>
        <main className="flex-1">{children}</main>
        <footer className="border-t border-zinc-200/80 bg-white">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-6 text-xs text-zinc-500 sm:px-6">
            <span>InsightOS — Trustworthy e-commerce decision support</span>
            <span>Read-only analytics • PostgreSQL RLS • Every metric cited</span>
          </div>
        </footer>
      </div>
    );
  }

  const sidebarContent = (
    <div className="flex h-full flex-col">
      {/* Brand */}
      <div className="flex h-14 items-center justify-between border-b border-zinc-200/80 px-4">
        <BrandMark />
        <button
          type="button"
          aria-label="Close navigation menu"
          onClick={() => setMobileOpen(false)}
          className="rounded-lg p-1.5 text-zinc-500 hover:bg-zinc-100 lg:hidden"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Store Selector Card */}
      <div className="border-b border-zinc-200/80 p-3">
        <Link
          href="/onboarding"
          onClick={() => setMobileOpen(false)}
          className="flex items-center gap-2.5 rounded-lg border border-zinc-200 bg-zinc-50/80 px-3 py-2 text-left transition-colors hover:border-zinc-300 hover:bg-zinc-100/80"
        >
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-white text-zinc-700 ring-1 ring-zinc-200">
            <StoreIcon className="h-3.5 w-3.5" />
          </span>
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-semibold text-zinc-900">
              {activeStore ? activeStore.name : storeId ? "Store Connected" : "Connect a Store"}
            </div>
            <div className="truncate text-[10px] text-zinc-500">
              {activeStore
                ? `${activeStore.currency} • ${activeStore.timezone} • v${activeStore.data_version}`
                : "Click to set up workspace"}
            </div>
          </div>
        </Link>
      </div>

      {/* Nav Links */}
      <nav
        aria-label="Workspace navigation"
        className="flex-1 space-y-5 overflow-y-auto px-3 py-4"
      >
        {APP_NAV_GROUPS.map((group) => (
          <div key={group.label} className="space-y-1">
            <div className="px-2.5 text-[10px] font-semibold tracking-wider text-zinc-400 uppercase">
              {group.label}
            </div>
            {group.items.map(({ href, label, icon: Icon }) => {
              const active = pathname === href || pathname.startsWith(`${href}/`);
              return (
                <Link
                  key={href}
                  href={href}
                  onClick={() => setMobileOpen(false)}
                  className={cn(
                    "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium transition-colors",
                    active
                      ? "bg-zinc-900 text-white shadow-xs"
                      : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-950"
                  )}
                >
                  <Icon className={cn("h-4 w-4 shrink-0", active ? "text-emerald-400" : "text-zinc-400")} />
                  <span>{label}</span>
                </Link>
              );
            })}
          </div>
        ))}
      </nav>

      {/* User Footer */}
      <div className="border-t border-zinc-200/80 p-3">
        <div className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5">
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-zinc-100 text-zinc-600">
              <User className="h-3.5 w-3.5" />
            </span>
            <div className="min-w-0">
              <div className="truncate text-xs font-medium text-zinc-900">
                {userEmail ?? (token ? "Authenticated" : "Not signed in")}
              </div>
              <div className="text-[10px] text-zinc-500">
                {token ? "Session active" : "Sign in at Onboarding"}
              </div>
            </div>
          </div>
          {token && (
            <button
              type="button"
              onClick={signOut}
              title="Sign out"
              aria-label="Sign out"
              className="rounded-md p-1.5 text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-700"
            >
              <LogOut className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#fafafa]">
      {/* Desktop Fixed Sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 border-r border-zinc-200/90 bg-white lg:block">
        {sidebarContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div
            className="fixed inset-0 bg-zinc-950/30 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="fixed inset-y-0 left-0 w-64 border-r border-zinc-200 bg-white shadow-xl">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col lg:pl-60">
        {/* Mobile Top Bar */}
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-zinc-200/80 bg-white/90 px-4 backdrop-blur-md lg:hidden">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              aria-label="Open navigation menu"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-zinc-200 p-1.5 text-zinc-700 hover:bg-zinc-100"
            >
              <Menu className="h-4 w-4" />
            </button>
            <BrandMark />
          </div>
          {activeStore && (
            <Badge variant="outline" className="text-[10px]">
              {activeStore.currency} • v{activeStore.data_version}
            </Badge>
          )}
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          {children}
        </main>
      </div>
    </div>
  );
}
