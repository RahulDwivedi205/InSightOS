import Link from "next/link";
import { HeatField } from "@/components/graphics/heat-field";
import { OrderReceipt } from "@/components/graphics/receipts";
import { Logo } from "@/components/ui";
import { DEMO_LINES } from "@/lib/demo-store";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-screen bg-white lg:grid-cols-[1.15fr_1fr]">
      <aside className="relative hidden overflow-hidden lg:block" aria-hidden="true">
        <HeatField values={DEMO_LINES.map((l) => l.minor)} />
        <OrderReceipt className="anim-print absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 rotate-[5deg] scale-[1.3]" />
      </aside>
      <div className="flex flex-col px-5 py-7 sm:px-10">
        <Link href="/" className="self-start" aria-label="InsightOS home">
          <Logo />
        </Link>
        <main className="flex flex-1 items-center justify-center py-12">{children}</main>
      </div>
    </div>
  );
}
