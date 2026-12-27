import type { ReactNode, SVGProps } from "react";

/* A tiny isometric drawing kit. Every illustration, and the weekly rhythm chart, is built from it,
   so they share one angle, one light direction and one line weight. */

const COS = Math.cos(Math.PI / 6);

export type Point = [x: number, y: number, z: number];

export const project = ([x, y, z]: Point) =>
  [(x - y) * COS, (x + y) * 0.5 - z].map((n) => Math.round(n * 100) / 100) as [number, number];

const points = (corners: Point[]) => corners.map((c) => project(c).join(",")).join(" ");
const shade = (fill: string, amount: number) => `color-mix(in oklab, ${fill}, #121316 ${amount}%)`;

type Shape = Omit<SVGProps<SVGPolygonElement>, "points" | "fill">;
const LINE = { stroke: "var(--color-ink)", strokeWidth: 1.6, strokeLinejoin: "round" } as const;

export function IsoFace({
  corners,
  fill,
  ...rest
}: { corners: Point[]; fill: string } & Shape) {
  return <polygon points={points(corners)} fill={fill} {...LINE} {...rest} />;
}

/** A box at (x, y, z), lit from the upper left. */
export function IsoBox({
  at: [x, y, z],
  size: [w, d, h],
  fill,
  ...rest
}: {
  at: Point;
  size: [w: number, d: number, h: number];
  fill: string;
} & Shape) {
  const [X, Y, Z] = [x + w, y + d, z + h];
  return (
    <>
      <IsoFace corners={[[x, Y, z], [X, Y, z], [X, Y, Z], [x, Y, Z]]} fill={shade(fill, 14)} {...rest} />
      <IsoFace corners={[[X, y, z], [X, Y, z], [X, Y, Z], [X, y, Z]]} fill={shade(fill, 30)} {...rest} />
      <IsoFace corners={[[x, y, Z], [X, y, Z], [X, Y, Z], [x, Y, Z]]} fill={fill} {...rest} />
    </>
  );
}

/** A flat sheet of paper with printed lines, lying at height z. */
export function IsoSheet({
  at: [x, y, z],
  size: [w, d],
  fill = "#fff",
  lines = 4,
  ink = "var(--color-ink)",
}: {
  at: Point;
  size: [w: number, d: number];
  fill?: string;
  lines?: number;
  ink?: string;
}) {
  return (
    <>
      <IsoFace corners={[[x, y, z], [x + w, y, z], [x + w, y + d, z], [x, y + d, z]]} fill={fill} />
      {Array.from({ length: lines }, (_, i) => {
        const row = y + (d * (i + 1)) / (lines + 1);
        const [x1, y1] = project([x + w * 0.14, row, z]);
        const [x2, y2] = project([x + w * (i % 2 ? 0.62 : 0.86), row, z]);
        return <line key={i} {...{ x1, y1, x2, y2 }} stroke={ink} strokeWidth={2.4} />;
      })}
    </>
  );
}

export function IsoScene({
  viewBox,
  children,
  className = "w-full",
  label,
}: {
  viewBox: string;
  children: ReactNode;
  className?: string;
  label?: string;
}) {
  return (
    <svg
      viewBox={viewBox}
      className={`block overflow-visible ${className}`}
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
    >
      {children}
    </svg>
  );
}
