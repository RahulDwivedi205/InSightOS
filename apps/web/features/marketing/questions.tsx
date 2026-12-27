import { Plus } from "lucide-react";

const FAQ = [
  {
    q: "Which files do I need?",
    a: "CSV files for orders, order items, products and refunds. Upload them together or one at a time; nothing is saved to your store until you confirm the validated preview.",
  },
  {
    q: "How are cancelled and refunded orders treated?",
    a: "Cancelled and pending orders are left out of sales, order counts and units. Refunds are subtracted on the day of the original sale, so a late refund corrects the day it belongs to.",
  },
  {
    q: "Can I undo an import?",
    a: "Yes. Remove it in Settings and the orders it added go with it. Anything it changed goes back to how it was before.",
  },
  {
    q: "How far ahead can I forecast?",
    a: "7, 14 or 30 days, for the whole store, one category or one SKU. When there is enough history you also get an 80% interval and an error score against a simple baseline.",
  },
  {
    q: "Can other workspaces see my data?",
    a: "No. Every request is checked against your workspace membership, and the database itself hides rows from other workspaces.",
  },
  {
    q: "Can I try it without my own data?",
    a: "Yes. Create a store in INR during setup and load the mini store demo. It has the same four orders you can switch on and off on this page.",
  },
];

export function Questions() {
  return (
    <section className="relative bg-paper">
      <div className="mx-auto grid max-w-[1440px] gap-12 px-5 py-24 sm:px-8 lg:grid-cols-[1fr_1.4fr] lg:py-36">
        <h2 className="headline text-[clamp(48px,6.6vw,104px)] lg:sticky lg:top-12 lg:self-start">
          Fair questions
        </h2>
        <div className="border-b-2 border-ink">
          {FAQ.map((f) => (
            <details key={f.q} name="faq" className="group border-t-2 border-ink">
              <summary className="flex list-none items-center justify-between gap-6 py-6 [&::-webkit-details-marker]:hidden">
                <span className="title text-[22px]">{f.q}</span>
                <Plus className="h-7 w-7 shrink-0 transition-transform duration-300 group-open:rotate-45" aria-hidden="true" />
              </summary>
              <p className="max-w-[60ch] pb-7 text-[17px] leading-relaxed text-smoke">{f.a}</p>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}
