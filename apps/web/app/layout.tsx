import type { Metadata } from "next";
import { Red_Hat_Display, Red_Hat_Mono, Red_Hat_Text } from "next/font/google";
import "./globals.css";

const display = Red_Hat_Display({ subsets: ["latin"], variable: "--font-rh-display" });
const text = Red_Hat_Text({ subsets: ["latin"], variable: "--font-rh-text" });
const mono = Red_Hat_Mono({ subsets: ["latin"], variable: "--font-rh-mono" });

export const metadata: Metadata = {
  title: {
    default: "InsightOS — E-Commerce Intelligence",
    template: "%s — InsightOS",
  },
  description:
    "Turn merchant transaction data into trustworthy decisions: dashboards, demand forecasts, anomaly alerts, and grounded conversational insights.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${display.variable} ${text.variable} ${mono.variable}`}>
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
