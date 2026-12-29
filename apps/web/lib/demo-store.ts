/* The bundled mini_store demo (apps/api/app/demo_data/mini_store), so the site and the app agree. */

export interface DemoLine {
  order: string;
  item: string;
  amount: string;
  minor: number;
  discount: number;
  /** What a refund on this line would give back. */
  refund?: number;
  canceled?: boolean;
}

export const DEMO_LINES: DemoLine[] = [
  { order: "1001", item: "2 × Ceramic Mug", amount: "1,000.00", minor: 100000, discount: 5000, refund: 20000 },
  { order: "1002", item: "1 × French Press", amount: "1,200.00", minor: 120000, discount: 0 },
  { order: "1003", item: "3 × Ceramic Mug", amount: "1,500.00", minor: 150000, discount: 0, canceled: true },
  { order: "1004", item: "1 × Ceramic Mug", amount: "500.00", minor: 50000, discount: 0 },
  { order: "1004", item: "2 × Filter Pack", amount: "600.00", minor: 60000, discount: 6000 },
];
