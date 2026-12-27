"use client";

import { useEffect, useRef } from "react";
import { prefersReducedMotion, runWhileVisible } from "@/lib/motion";

const SAMPLES = 24;

const VERTEX = `attribute vec2 p; varying vec2 uv; void main(){ uv = p * .5 + .5; gl_Position = vec4(p, 0., 1.); }`;

/* Heat gathers along a ridge drawn from real values, drifts slowly, and is printed in fine rows. */
const FRAGMENT = `
precision highp float;
varying vec2 uv;
uniform float time;
uniform vec2 size;
uniform float values[${SAMPLES}];

float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p){
  vec2 i = floor(p), f = fract(p); f = f*f*(3.-2.*f);
  return mix(mix(hash(i), hash(i+vec2(1.,0.)), f.x), mix(hash(i+vec2(0.,1.)), hash(i+vec2(1.,1.)), f.x), f.y);
}
float ridge(float x){
  float at = clamp(x, 0., .9999) * ${SAMPLES - 1}.0;
  float a = 0., b = 0.;
  for (int i = 0; i < ${SAMPLES}; i++) {
    if (float(i) == floor(at)) a = values[i];
    if (float(i) == floor(at) + 1.) b = values[i];
  }
  return mix(a, b, smoothstep(0., 1., fract(at)));
}
void main(){
  float drift = noise(vec2(uv.x * 2.2 - time * .05, uv.y * 1.6 + time * .04));
  float line = .12 + ridge(uv.x + (drift - .5) * .07) * .62;
  float d = uv.y - line + (drift - .5) * .22;
  float heat = exp(-d * d * (d > 0. ? 15. : 5.));
  heat = clamp(heat * .92 + noise(uv * 3.5 + time * .06) * .2 - .06, 0., 1.);
  vec3 low = vec3(.925,.255,.09), mid = vec3(1.,.48,.17), high = vec3(1.,.875,.37), peak = vec3(1.,.97,.8);
  vec3 c = mix(low, mid, smoothstep(0., .45, heat));
  c = mix(c, high, smoothstep(.42, .86, heat));
  c = mix(c, peak, smoothstep(.9, 1.08, heat));
  float row = step(.5, fract(uv.y * size.y / 6.));
  c *= 1. - row * .035;
  c += (hash(uv * size + fract(time)) - .5) * .05;
  gl_FragColor = vec4(c, 1.);
}`;

/** Stretches the values to fill the ridge, so the shape of the days shows even when all are busy. */
function resample(values: number[]): Float32Array {
  const max = Math.max(...values);
  const min = Math.min(...values);
  if (values.length === 0 || max === min) return new Float32Array(SAMPLES).fill(0.45);
  return Float32Array.from({ length: SAMPLES }, (_, i) => {
    const at = (i / (SAMPLES - 1)) * (values.length - 1);
    const lo = Math.floor(at);
    const hi = Math.min(values.length - 1, lo + 1);
    return (values[lo] + (values[hi] - values[lo]) * (at - lo) - min) / (max - min);
  });
}

function compile(gl: WebGLRenderingContext): WebGLProgram | null {
  const program = gl.createProgram();
  for (const [type, source] of [
    [gl.VERTEX_SHADER, VERTEX],
    [gl.FRAGMENT_SHADER, FRAGMENT],
  ] as const) {
    const shader = gl.createShader(type);
    if (!shader) return null;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  return gl.getProgramParameter(program, gl.LINK_STATUS) ? program : null;
}

/**
 * A gradient that is also a reading: its bright ridge follows `values`, left to right.
 * It is decoration for a figure shown nearby, so it is hidden from screen readers.
 */
export function HeatField({ values, className = "" }: { values: number[]; className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const target = useRef<Float32Array>(resample(values));
  const redraw = useRef<() => void>(() => {});

  const key = values.join();
  useEffect(() => {
    target.current = resample(key ? key.split(",").map(Number) : []);
    redraw.current();
  }, [key]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const gl = canvas?.getContext("webgl", { antialias: false, powerPreference: "low-power" });
    const program = gl && compile(gl);
    if (!canvas || !gl || !program) return; // the CSS gradient underneath stays visible

    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const position = gl.getAttribLocation(program, "p");
    gl.enableVertexAttribArray(position);
    gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
    const uniform = (name: string) => gl.getUniformLocation(program, name);
    const [uTime, uSize, uValues] = [uniform("time"), uniform("size"), uniform("values")];
    const shown = Float32Array.from(target.current);

    const draw = (seconds: number) => {
      const width = Math.max(1, Math.round(canvas.clientWidth * 0.75));
      const height = Math.max(1, Math.round(canvas.clientHeight * 0.75));
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      gl.viewport(0, 0, width, height);
      gl.uniform1f(uTime, seconds % 1000);
      gl.uniform2f(uSize, width, height);
      gl.uniform1fv(uValues, shown);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };

    if (prefersReducedMotion()) {
      const still = () => {
        shown.set(target.current);
        draw(4);
      };
      redraw.current = still;
      const observer = new ResizeObserver(still);
      observer.observe(canvas);
      return () => observer.disconnect();
    }
    return runWhileVisible(canvas, (seconds) => {
      for (let i = 0; i < SAMPLES; i++) shown[i] += (target.current[i] - shown[i]) * 0.05;
      draw(seconds);
    });
  }, []);

  return (
    <div aria-hidden="true" className={`heat-fallback absolute inset-0 overflow-hidden ${className}`}>
      <canvas ref={canvasRef} className="block h-full w-full" />
    </div>
  );
}
