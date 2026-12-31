import { BenchProvider } from "@/features/marketing/bench";
import { FormParts } from "@/features/marketing/form-parts";
import { Hero } from "@/features/marketing/hero";
import { OrderBench } from "@/features/marketing/order-bench";
import { Questions } from "@/features/marketing/questions";
import { SiteFooter } from "@/features/marketing/site-footer";
import { fetchApiHealth } from "@/lib/api";

export default async function HomePage() {
  const health = await fetchApiHealth();
  return (
    <>
      <Hero apiStatus={health?.status ?? null} />
      <main>
        <BenchProvider>
          <OrderBench />
          <FormParts />
        </BenchProvider>
        <Questions />
      </main>
      <SiteFooter />
    </>
  );
}
