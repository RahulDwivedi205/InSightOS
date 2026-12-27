import type { Metadata } from "next";
import "./globals.css";
import { AppProvider } from "@/components/app-context";
import { AppShell } from "@/components/app-shell";

export const metadata: Metadata = {
  title: "InsightOS — E-Commerce AI Intelligence",
  description:
    "Turn merchant transaction data into trustworthy decisions: verified dashboards, demand forecasts, anomaly alerts, and grounded conversational insights.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased">
        <AppProvider>
          <AppShell>{children}</AppShell>
        </AppProvider>
      </body>
    </html>
  );
}
