import {
  BellRing,
  ChartColumn,
  ChartPie,
  FlaskConical,
  Lightbulb,
  Package,
  Users,
  Database,
  MessageSquareText,
  Settings2,
  TrendingUp,
} from "lucide-react";

/** `tab` is the colour of the area's form copy; see PageHeader. */
export const NAV_LINKS = [
  { href: "/dashboard", label: "Dashboard", icon: ChartColumn, tab: "bg-ember" },
  { href: "/insights", label: "Insights", icon: Lightbulb, tab: "bg-ember" },
  { href: "/analytics", label: "Analytics", icon: ChartPie, tab: "bg-ember" },
  { href: "/customers", label: "Customers", icon: Users, tab: "bg-mint" },
  { href: "/inventory", label: "Inventory", icon: Package, tab: "bg-mint" },
  { href: "/data", label: "Data & Imports", icon: Database, tab: "bg-mint" },
  { href: "/forecasts", label: "Forecasts", icon: TrendingUp, tab: "bg-canary" },
  { href: "/alerts", label: "Alerts", icon: BellRing, tab: "bg-pink" },
  { href: "/analyst", label: "AI Analyst", icon: MessageSquareText, tab: "bg-white" },
  { href: "/models", label: "Models", icon: FlaskConical, tab: "bg-canary" },
  { href: "/settings", label: "Settings", icon: Settings2, tab: "bg-white" },
];
