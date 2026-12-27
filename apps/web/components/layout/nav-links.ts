import {
  BellRing,
  ChartColumn,
  Database,
  MessageSquareText,
  Settings2,
  TrendingUp,
} from "lucide-react";

/** `tab` is the colour of the area's form copy; see PageHeader. */
export const NAV_LINKS = [
  { href: "/dashboard", label: "Dashboard", icon: ChartColumn, tab: "bg-ember" },
  { href: "/data", label: "Data & Imports", icon: Database, tab: "bg-mint" },
  { href: "/forecasts", label: "Forecasts", icon: TrendingUp, tab: "bg-canary" },
  { href: "/alerts", label: "Alerts", icon: BellRing, tab: "bg-pink" },
  { href: "/analyst", label: "AI Analyst", icon: MessageSquareText, tab: "bg-white" },
  { href: "/settings", label: "Settings", icon: Settings2, tab: "bg-white" },
];
