import { IsoBox, IsoFace, IsoScene, IsoSheet, project } from "./iso";

const INK = "var(--color-ink)";
const SIGNAL = "var(--color-signal)";

/** A till printer with its answer half out. */
export function PrinterArt({ printing = false }: { printing?: boolean }) {
  return (
    <IsoScene viewBox="-135 -95 270 220">
      <IsoBox at={[0, 0, 0]} size={[120, 80, 46]} fill="#4a4f58" />
      <IsoBox at={[14, 10, 46]} size={[92, 30, 12]} fill="#2c2f35" />
      <IsoFace corners={[[18, 58, 46], [102, 58, 46], [102, 64, 46], [18, 64, 46]]} fill={INK} />
      <g className={printing ? "anim-feed" : undefined}>
        <IsoFace corners={[[24, 61, 46], [96, 61, 46], [96, 61, 118], [24, 61, 118]]} fill="#fff" />
        {[106, 94, 82, 70, 58].map((z, i) => {
          const [x1, y1] = project([34, 61, z]);
          const [x2, y2] = project([i % 2 ? 66 : 86, 61, z]);
          return (
            <line key={z} {...{ x1, y1, x2, y2 }} stroke={i === 4 ? SIGNAL : INK} strokeWidth={3} />
          );
        })}
      </g>
      <IsoBox at={[104, 66, 46]} size={[8, 8, 4]} fill={SIGNAL} />
    </IsoScene>
  );
}

export type PipelineStage = "idle" | "checking" | "errors" | "ready" | "committed";

/** Files go through the checker and only then onto the books. Reflects the real import state. */
export function PipelineArt({ stage = "idle" }: { stage?: PipelineStage }) {
  const lamp = { idle: "#a9afb8", checking: "var(--color-canary)", errors: "var(--color-crimson)", ready: "#2fa866", committed: "#2fa866" }[stage];
  const books = stage === "committed" ? 6 : 4;
  return (
    <IsoScene viewBox="-105 -80 345 270">
      <IsoBox at={[0, 0, 0]} size={[290, 60, 10]} fill="#dfe2e7" />
      <g className={stage === "checking" ? "anim-belt" : undefined}>
        <IsoSheet at={[10, 12, 12]} size={[34, 36]} />
        <IsoSheet at={[54, 12, 12]} size={[34, 36]} />
      </g>
      {Array.from({ length: books }, (_, i) => (
        <IsoBox
          key={i}
          at={[228, 10, 10 + i * 9]}
          size={[48, 40, 9]}
          fill={i === books - 1 && stage === "committed" ? SIGNAL : "#fff"}
          className={i >= 4 ? "anim-drop" : undefined}
        />
      ))}
      <IsoSheet at={[160, 12, 12]} size={[34, 36]} fill={stage === "errors" ? "var(--color-pink)" : "#fff"} />
      <IsoBox at={[104, -8, 10]} size={[44, 10, 70]} fill="#4a4f58" />
      <IsoBox at={[104, 58, 10]} size={[44, 10, 70]} fill="#4a4f58" />
      <IsoBox at={[104, -8, 80]} size={[44, 76, 18]} fill="#4a4f58" />
      <IsoBox at={[118, 24, 98]} size={[14, 14, 9]} fill={lamp} />
    </IsoScene>
  );
}

const PAST = [34, 48, 40, 62, 54];
const NEXT = [66, 60, 82];

/** Printed days, then the ones still to come. */
export function ForecastArt() {
  return (
    <IsoScene viewBox="-60 -65 290 230">
      <IsoSheet at={[-14, -10, 0]} size={[230, 52]} lines={0} />
      {PAST.map((h, i) => (
        <IsoBox key={i} at={[i * 26, 4, 0]} size={[17, 24, h]} fill={INK} stroke="#fff" />
      ))}
      {NEXT.map((h, i) => (
        <IsoBox
          key={i}
          at={[136 + i * 26, 4, 0]}
          size={[17, 24, h]}
          fill="#fff"
          strokeDasharray="4 4"
          fillOpacity={0.72}
        />
      ))}
    </IsoScene>
  );
}

const DAYS = [30, 36, 28, 33, 96, 31, 35];

/** One day that does not behave like the others. */
export function AlertArt() {
  return (
    <IsoScene viewBox="-60 -85 280 235">
      <IsoSheet at={[-14, -10, 0]} size={[206, 52]} lines={0} />
      {DAYS.map((h, i) => (
        <IsoBox key={i} at={[i * 26, 4, 0]} size={[17, 24, h]} fill={i === 4 ? SIGNAL : "#fff"} />
      ))}
    </IsoScene>
  );
}

/** Filing drawers, one pulled open. */
export function DrawersArt() {
  return (
    <IsoScene viewBox="-95 -145 230 270">
      <IsoBox at={[0, 0, 0]} size={[90, 80, 144]} fill="#fff" />
      {[96, 48, 0].map((z, i) => (
        <g key={z}>
          <IsoBox at={[90, 8, z + 6]} size={[i === 1 ? 42 : 4, 64, 36]} fill={i === 1 ? "var(--color-canary)" : "#dfe2e7"} />
          {i === 1 &&
            [98, 108, 118].map((x) => (
              <IsoBox key={x} at={[x, 14, z + 42]} size={[3, 50, 14]} fill="#fff" />
            ))}
          <IsoBox at={[i === 1 ? 132 : 94, 30, z + 20]} size={[4, 20, 6]} fill={INK} />
        </g>
      ))}
    </IsoScene>
  );
}

/** A small shop. The awning goes up once the store exists. */
export function ShopArt({ open = true }: { open?: boolean }) {
  return (
    <IsoScene viewBox="-115 -120 250 260">
      <IsoSheet at={[-16, -16, 0]} size={[152, 132]} lines={0} fill="#dfe2e7" />
      <IsoBox at={[0, 0, 0]} size={[116, 80, 88]} fill="#fff" />
      <IsoFace corners={[[12, 80, 0], [42, 80, 0], [42, 80, 56], [12, 80, 56]]} fill={open ? SIGNAL : "#a9afb8"} />
      <IsoFace corners={[[54, 80, 18], [106, 80, 18], [106, 80, 56], [54, 80, 56]]} fill="var(--color-canary)" />
      {open &&
        Array.from({ length: 6 }, (_, i) => {
          const [a, b] = [i * 20 - 2, (i + 1) * 20 - 2];
          return (
            <IsoFace
              key={i}
              className="anim-drop"
              corners={[[a, 80, 80], [b, 80, 80], [b, 106, 62], [a, 106, 62]]}
              fill={i % 2 ? "#fff" : SIGNAL}
            />
          );
        })}
    </IsoScene>
  );
}
