"use client";

import { useEffect, useRef } from "react";

import { createProgramAsync, fontsReady, glyphAtlas, mulberry32, textureFromCanvas, uniforms } from "../../lib/gl";
import { clamp01, damp, reducedMotion } from "../../lib/motion";

// The hero stream: a ribbon of diff glyphs carried by a divergence-free flow field.
// It runs left to right across the whole hero, behind the copy and the terminal.
//
// Every particle's position is a pure function of its seed and the clock, evaluated
// in the vertex shader, so there is no simulation state on the CPU and nothing to
// step: one draw call per frame. White glyphs are review output; the few violet
// plus signs are the repairs that survive the gates.

const GLYPHS = ["+", "-", "+", "-", "@", "{", "}", "(", ")", ";", "=", "/", "*", "<", ">", "#"] as const;

const VERTEX = `#version 300 es
precision highp float;
layout(location = 0) in vec4 aSeed;
layout(location = 1) in vec2 aMeta;
uniform float uTime;
uniform float uAspect;
uniform float uAngle;
uniform float uLength;
uniform float uPx;
uniform vec2 uOffset;
uniform vec3 uPointer;
uniform float uIntro;
uniform float uScroll;
out float vAlpha;
out float vGlyph;
out float vKind;

// Sum of sine potentials. Each term contributes its curl, so the field has no
// sources or sinks and particles never bunch up or thin out.
vec2 swirl(vec2 p, float t) {
  vec2 v = vec2(0.0);
  vec2 k;
  k = vec2(1.3, 0.7);   v += 0.50 * cos(dot(p, k) + t * 0.31) * vec2(k.y, -k.x);
  k = vec2(-0.9, 1.9);  v += 0.32 * cos(dot(p, k) - t * 0.23 + 1.7) * vec2(k.y, -k.x);
  k = vec2(2.6, -1.4);  v += 0.20 * cos(dot(p, k) + t * 0.41 + 3.1) * vec2(k.y, -k.x);
  k = vec2(-3.1, -2.7); v += 0.12 * cos(dot(p, k) - t * 0.37 + 4.4) * vec2(k.y, -k.x);
  k = vec2(4.9, 3.8);   v += 0.07 * cos(dot(p, k) + t * 0.53 + 0.9) * vec2(k.y, -k.x);
  return v;
}

void main() {
  float t = uTime;
  float speed = 0.011 + 0.017 * aSeed.w;
  float s = fract(aSeed.x + t * speed);
  float along = mix(-uLength, uLength, s);

  float centre = 0.24 * sin(along * 1.25 + t * 0.11) + 0.09 * sin(along * 3.1 - t * 0.19 + 1.3);
  float spread = 0.16 + 0.15 * pow(sin(along * 0.9 + t * 0.13 + 0.6), 2.0);
  float g = aSeed.y * 2.0 - 1.0;
  float lateral = sign(g) * pow(abs(g), 1.7);

  vec2 p = vec2(along, centre + lateral * spread);
  vec2 w = swirl(p * 1.1, t);
  p += w * 0.08;
  p += swirl(p * 2.3 + w * 0.3, t * 1.3) * 0.024;

  float ca = cos(uAngle);
  float sa = sin(uAngle);
  p = vec2(ca * p.x - sa * p.y, sa * p.x + ca * p.y) + uOffset;

  // The pointer parts the stream and spins it slightly, like a finger in water.
  vec2 d = p - uPointer.xy;
  float r2 = dot(d, d);
  float push = exp(-r2 / 0.05) * uPointer.z;
  vec2 dn = d / max(sqrt(r2), 0.0001);
  p += (dn * 0.12 + vec2(-dn.y, dn.x) * 0.1) * push;

  // Intro gathers the stream from a scatter; scrolling away lets it go again.
  float theta = aSeed.w * 6.2831853 + aSeed.z * 3.0;
  vec2 dir = vec2(cos(theta), sin(theta)) * (0.5 + 1.2 * aSeed.z);
  float intro = clamp((uIntro - aSeed.x * 0.35) / 0.65, 0.0, 1.0);
  intro = 1.0 - pow(1.0 - intro, 4.0);
  p += dir * ((1.0 - intro) * 1.4 + uScroll * uScroll * 0.9);

  float depth = aSeed.z;
  float edge = 1.0 - smoothstep(0.45, 1.0, abs(g));
  float ends = smoothstep(0.0, 0.07, s) * (1.0 - smoothstep(0.93, 1.0, s));
  float alpha = mix(0.14, 0.86, depth * depth) * mix(0.22, 1.0, edge);
  alpha = mix(alpha, min(1.0, alpha * 1.7 + 0.22), aMeta.y);
  alpha = (alpha + push * 0.45) * ends * intro * (1.0 - uScroll);

  vAlpha = clamp(alpha, 0.0, 1.0);
  vGlyph = aMeta.x;
  vKind = aMeta.y;
  gl_Position = vec4(p.x / uAspect, p.y, 0.0, 1.0);
  gl_PointSize = uPx * mix(0.55, 1.35, depth) * mix(0.72, 1.0, edge) * (1.0 + push * 0.45);
}`;

const FRAGMENT = `#version 300 es
precision mediump float;
uniform sampler2D uAtlas;
uniform float uGlyphs;
uniform vec3 uInk;
uniform vec3 uAccent;
in float vAlpha;
in float vGlyph;
in float vKind;
out vec4 outColor;
void main() {
  vec2 uv = vec2((gl_PointCoord.x + vGlyph) / uGlyphs, gl_PointCoord.y);
  float a = texture(uAtlas, uv).a * vAlpha;
  if (a < 0.004) discard;
  vec3 colour = mix(uInk, uAccent, vKind);
  outColor = vec4(colour * a, a);
}`;

const UNIFORMS = [
  "uTime",
  "uAspect",
  "uAngle",
  "uLength",
  "uPx",
  "uOffset",
  "uPointer",
  "uIntro",
  "uScroll",
  "uAtlas",
  "uGlyphs",
  "uInk",
  "uAccent",
] as const;

export function HeroField({ className }: { className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const host = canvas.parentElement ?? canvas;
    let disposed = false;
    let cleanup = () => {};

    const start = async () => {
      await fontsReady();
      if (disposed) return;
      const gl = canvas.getContext("webgl2", {
        alpha: true,
        antialias: false,
        depth: false,
        stencil: false,
        premultipliedAlpha: true,
      });
      if (!gl) {
        canvas.dataset.state = "unsupported";
        return;
      }

      let program: WebGLProgram;
      try {
        // The shaders compile off the main thread where the browser allows it.
        program = await createProgramAsync(gl, VERTEX, FRAGMENT);
      } catch {
        canvas.dataset.state = "unsupported";
        return;
      }
      if (disposed) {
        gl.deleteProgram(program);
        return;
      }
      const u = uniforms(gl, program, UNIFORMS);

      const family = getComputedStyle(canvas).fontFamily || "monospace";
      const atlas = textureFromCanvas(gl, glyphAtlas(GLYPHS, family, 64, 500));

      const still = reducedMotion();
      const coarse = window.matchMedia("(pointer: coarse)").matches;
      const rect0 = canvas.getBoundingClientRect();
      const count = Math.round(
        Math.min(coarse ? 5200 : 12500, Math.max(3200, (rect0.width * rect0.height) / 92)),
      );

      const random = mulberry32(20261121);
      const data = new Float32Array(count * 6);
      for (let i = 0; i < count; i++) {
        const o = i * 6;
        data[o] = random();
        data[o + 1] = random();
        data[o + 2] = random();
        data[o + 3] = random();
        const accent = random() < 0.055;
        // Accent particles are always a plus sign; the rest draw from the whole set,
        // weighted toward plus and minus so the stream reads as a diff.
        const pick = random();
        data[o + 4] = accent ? 0 : pick < 0.5 ? Math.floor(random() * 4) : 4 + Math.floor(random() * 12);
        data[o + 5] = accent ? 1 : 0;
      }
      const vao = gl.createVertexArray();
      const buffer = gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 24, 0);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 24, 16);

      gl.useProgram(program);
      gl.disable(gl.DEPTH_TEST);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.clearColor(0, 0, 0, 0);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, atlas);
      gl.uniform1i(u.uAtlas, 0);
      gl.uniform1f(u.uGlyphs, GLYPHS.length);
      gl.uniform3f(u.uInk, 1, 1, 1);
      gl.uniform3f(u.uAccent, 0.67, 0.56, 1.0);

      let width = 1;
      let height = 1;
      let dpr = 1;
      let aspect = 1;
      const resize = () => {
        const rect = canvas.getBoundingClientRect();
        dpr = Math.min(window.devicePixelRatio || 1, 2);
        width = Math.max(1, Math.round(rect.width * dpr));
        height = Math.max(1, Math.round(rect.height * dpr));
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width;
          canvas.height = height;
        }
        aspect = width / height;
        const portrait = aspect < 0.95;
        gl.viewport(0, 0, width, height);
        gl.uniform1f(u.uAspect, aspect);
        gl.uniform1f(u.uAngle, portrait ? 1.08 : 0.2);
        gl.uniform1f(u.uLength, Math.hypot(aspect, 1) * 1.1);
        gl.uniform2f(u.uOffset, portrait ? 0.0 : aspect * 0.14, portrait ? -0.18 : -0.04);
        gl.uniform1f(u.uPx, (rect.width < 700 ? 10.5 : 12.5) * dpr);
        if (still || !running) draw(performance.now());
      };

      // Pointer state, eased on the CPU so the stream closes behind the cursor.
      const pointer = { x: 0, y: 0, tx: 0, ty: 0, strength: 0, target: 0, lastMove: 0 };
      const onPointer = (event: PointerEvent) => {
        if (event.pointerType === "touch") return;
        const rect = canvas.getBoundingClientRect();
        pointer.tx = ((event.clientX - rect.left) / rect.width) * 2 * aspect - aspect;
        pointer.ty = -(((event.clientY - rect.top) / rect.height) * 2 - 1);
        pointer.target = 1;
        pointer.lastMove = performance.now();
        if (pointer.strength < 0.02) {
          pointer.x = pointer.tx;
          pointer.y = pointer.ty;
        }
      };

      let scrollTarget = 0;
      let scroll = 0;
      const onScroll = () => {
        const rect = canvas.getBoundingClientRect();
        scrollTarget = clamp01(-rect.top / Math.max(1, rect.height * 0.85));
      };

      let running = false;
      let lost = false;
      let raf = 0;
      let visible = true;
      let last = 0;
      let clock = still ? 41.5 : 7.0;
      let intro = still ? 1 : 0;
      const born = performance.now();

      function draw(now: number) {
        const dt = Math.min(64, last ? now - last : 16);
        last = now;
        if (!still) {
          clock += dt / 1000;
          intro = clamp01((now - born - 150) / 2600);
          if (now - pointer.lastMove > 1400) pointer.target = 0;
          pointer.strength = damp(pointer.strength, pointer.target, dt, pointer.target ? 180 : 620);
          pointer.x = damp(pointer.x, pointer.tx, dt, 110);
          pointer.y = damp(pointer.y, pointer.ty, dt, 110);
          scroll = damp(scroll, scrollTarget, dt, 160);
        }
        gl!.uniform1f(u.uTime, clock);
        gl!.uniform1f(u.uIntro, intro);
        gl!.uniform1f(u.uScroll, scroll);
        gl!.uniform3f(u.uPointer, pointer.x, pointer.y, pointer.strength);
        gl!.clear(gl!.COLOR_BUFFER_BIT);
        gl!.drawArrays(gl!.POINTS, 0, count);
      }

      const loop = (now: number) => {
        raf = 0;
        if (!running) return;
        draw(now);
        raf = requestAnimationFrame(loop);
      };
      const play = () => {
        if (lost || still || running || !visible || document.hidden) return;
        running = true;
        last = 0;
        raf = requestAnimationFrame(loop);
      };
      const pause = () => {
        running = false;
        if (raf) cancelAnimationFrame(raf);
        raf = 0;
      };

      const resizeObserver = new ResizeObserver(resize);
      resizeObserver.observe(canvas);
      const io = new IntersectionObserver(([entry]) => {
        visible = entry.isIntersecting;
        if (visible) play();
        else pause();
      });
      io.observe(canvas);
      const onVisibility = () => (document.hidden ? pause() : play());
      document.addEventListener("visibilitychange", onVisibility);
      host.addEventListener("pointermove", onPointer as EventListener, { passive: true });
      window.addEventListener("scroll", onScroll, { passive: true });
      const onLost = (event: Event) => {
        event.preventDefault();
        lost = true;
        pause();
        canvas.dataset.state = "unsupported";
      };
      canvas.addEventListener("webglcontextlost", onLost);

      resize();
      onScroll();
      draw(performance.now());
      canvas.dataset.state = "ready";
      play();

      cleanup = () => {
        pause();
        resizeObserver.disconnect();
        io.disconnect();
        document.removeEventListener("visibilitychange", onVisibility);
        host.removeEventListener("pointermove", onPointer as EventListener);
        window.removeEventListener("scroll", onScroll);
        canvas.removeEventListener("webglcontextlost", onLost);
        gl.deleteBuffer(buffer);
        gl.deleteVertexArray(vao);
        gl.deleteTexture(atlas);
        gl.deleteProgram(program);
      };
    };

    // Let the headline paint first; the stream is decoration and can arrive a beat later.
    const hasIdle = typeof window.requestIdleCallback === "function";
    const handle = hasIdle
      ? window.requestIdleCallback(() => void start(), { timeout: 900 })
      : window.setTimeout(() => void start(), 120);

    return () => {
      disposed = true;
      if (hasIdle) window.cancelIdleCallback(handle);
      else window.clearTimeout(handle);
      cleanup();
    };
  }, []);

  return <canvas aria-hidden="true" className={className} ref={ref} />;
}
