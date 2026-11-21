"use client";

import { useEffect, useRef } from "react";

import { createProgramAsync, fontsReady, glyphAtlas, mulberry32, textureFromCanvas, uniforms } from "../../lib/gl";
import { clamp01, damp, reducedMotion } from "../../lib/motion";

// The hero field: a stream of code glyphs moving left to right.
//
// Glyphs enter at the left edge in the gap under the copy, cross the hero at a
// steady pace and widen into a band behind the terminal. Nearer glyphs are larger,
// brighter and a little faster, which is the only depth cue. There is no swirl and
// nothing snaps into place: the stream only drifts. The copy block and the strip
// under the hero are measured, and glyphs fade out before they reach either.
//
// One instanced draw call. A glyph's position is a pure function of its seed and the
// clock, computed in the vertex shader, so there is no simulation state to step and
// any frame can be drawn on its own (which is what reduced motion needs).

const GLYPHS = [
  "0", "1", "{", "}", "(", ")", "[", "]", "<", ">", "/", "=", "+", "-", "*", ";",
  ":", ".", "_", "#", "!", "?", "&", "|", "%", "^", "~", "\\", "x", "f", "n", "a",
] as const;

const VERTEX = `#version 300 es
precision highp float;
layout(location = 0) in vec2 aCorner;
layout(location = 1) in vec4 aSeed;  // phase along the stream, lateral, depth, drift rate
layout(location = 2) in vec4 aMeta;  // glyph index, accent flag, drift phase, size jitter
uniform float uTime;
uniform vec2 uSize;     // canvas size in CSS pixels
uniform vec4 uBand;     // centre y at the left, centre y at the right, half-width at the left, half-width at the right
uniform vec4 uCopy;     // left, top, right, bottom of the copy block
uniform float uFloor;   // top of the strip under the hero
uniform vec3 uPointer;  // x, y, strength
uniform float uIntro;
out float vAlpha;
out float vGlyph;
out float vKind;
out vec2 vUv;

void main() {
  float depth = aSeed.z;

  // Left to right at a steady pace. Nearer glyphs cross sooner.
  float period = mix(54.0, 23.0, depth);
  float s = fract(aSeed.x + uTime / period);
  float u = mix(-0.04, 1.04, s);
  float x = u * uSize.x;

  // The band starts narrow under the copy and opens out behind the terminal.
  float centre = mix(uBand.x, uBand.y, smoothstep(0.0, 0.72, u));
  float halfWidth = mix(uBand.z, uBand.w, smoothstep(0.06, 0.8, u));
  float g = aSeed.y * 2.0 - 1.0;
  float lateral = sign(g) * pow(abs(g), 1.5);
  float y = centre + lateral * halfWidth;

  // A slow rise and fall, so the stream breathes without eddies.
  y += sin(uTime * (0.16 + 0.2 * aSeed.w) + aMeta.z * 6.2831853 + u * 4.0) * mix(3.0, 9.0, depth);

  // The pointer nudges nearby glyphs aside.
  vec2 pos = vec2(x, y);
  vec2 d = pos - uPointer.xy;
  float r = length(d);
  pos += (d / max(r, 0.001)) * exp(-(r * r) / 12100.0) * uPointer.z * 22.0;

  float size = mix(7.0, 14.0, depth) * aMeta.w;
  vec2 p = pos + aCorner * size;
  gl_Position = vec4(p.x / uSize.x * 2.0 - 1.0, 1.0 - p.y / uSize.y * 2.0, 0.0, 1.0);

  // Thinner at the rim of the band, and faded in and out at the two ends.
  float rim = 1.0 - smoothstep(0.55, 1.0, abs(g));
  float ends = smoothstep(0.0, 0.06, s) * (1.0 - smoothstep(0.94, 1.0, s));
  // Nothing is drawn over the copy or the strip.
  float margin = 48.0;
  float inX = smoothstep(uCopy.x - margin, uCopy.x, pos.x) * (1.0 - smoothstep(uCopy.z, uCopy.z + margin, pos.x));
  float inY = smoothstep(uCopy.y - margin, uCopy.y, pos.y) * (1.0 - smoothstep(uCopy.w, uCopy.w + margin, pos.y));
  float clear = 1.0 - inX * inY;
  float aboveFloor = 1.0 - smoothstep(uFloor - 40.0, uFloor - 4.0, pos.y);

  float packed = mix(0.6, 1.0, smoothstep(0.05, 0.6, u));
  vAlpha = mix(0.14, 0.95, depth * depth) * mix(0.35, 1.0, rim) * ends * clear * aboveFloor * packed * uIntro;
  vGlyph = aMeta.x;
  vKind = aMeta.y;
  vUv = aCorner + 0.5;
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
in vec2 vUv;
out vec4 outColor;
void main() {
  float a = texture(uAtlas, vec2((vGlyph + vUv.x) / uGlyphs, vUv.y)).a * vAlpha;
  if (a < 0.004) discard;
  vec3 colour = vKind > 0.5 ? uAccent : uInk;
  outColor = vec4(colour * a, a);
}`;

const UNIFORMS = [
  "uTime",
  "uSize",
  "uBand",
  "uCopy",
  "uFloor",
  "uPointer",
  "uIntro",
  "uAtlas",
  "uGlyphs",
  "uInk",
  "uAccent",
] as const;

const STRIDE = 8;

/** One row per glyph: where it rides in the stream and which character it is. */
function buildInstances(count: number) {
  const random = mulberry32(20261121);
  const out = new Float32Array(count * STRIDE);
  for (let i = 0; i < count; i++) {
    const at = i * STRIDE;
    out[at] = random(); // phase along the stream
    out[at + 1] = random(); // lateral position in the band
    out[at + 2] = random(); // depth
    out[at + 3] = random(); // drift rate
    out[at + 4] = Math.floor(random() * GLYPHS.length);
    out[at + 5] = random() < 0.03 ? 1 : 0; // a few in the accent colour
    out[at + 6] = random(); // drift phase
    out[at + 7] = 0.85 + random() * 0.3; // size jitter
  }
  return out;
}

export function HeroField({ className }: { className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const host = canvas.parentElement ?? canvas;
    let cleanup = () => {};
    let disposed = false;

    const start = async () => {
      // The glyphs are drawn in the site's mono face, so wait until it is usable.
      await fontsReady();
      if (disposed) return;
      const gl = canvas.getContext("webgl2", {
        alpha: true,
        antialias: false,
        depth: false,
        stencil: false,
        premultipliedAlpha: true,
        powerPreference: "low-power",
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
      setup(gl, program);
    };

    const setup = (gl: WebGL2RenderingContext, program: WebGLProgram) => {
      const u = uniforms(gl, program, UNIFORMS);
      const still = reducedMotion();

      const vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      const quad = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, quad);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-0.5, -0.5, 0.5, -0.5, -0.5, 0.5, 0.5, 0.5]), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
      const instances = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, instances);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 4, gl.FLOAT, false, STRIDE * 4, 0);
      gl.vertexAttribDivisor(1, 1);
      gl.enableVertexAttribArray(2);
      gl.vertexAttribPointer(2, 4, gl.FLOAT, false, STRIDE * 4, 16);
      gl.vertexAttribDivisor(2, 1);

      const family = getComputedStyle(canvas).fontFamily || "monospace";
      const atlas = textureFromCanvas(gl, glyphAtlas(GLYPHS, family, 48, 500));

      gl.useProgram(program);
      gl.disable(gl.DEPTH_TEST);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.clearColor(0, 0, 0, 0);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, atlas);
      gl.uniform1i(u.uAtlas, 0);
      gl.uniform1f(u.uGlyphs, GLYPHS.length);
      gl.uniform3f(u.uInk, 0.96, 0.96, 0.97);
      gl.uniform3f(u.uAccent, 0.698, 0.525, 0.973);

      let count = 0;
      let builtFor = 0;
      let box = canvas.getBoundingClientRect();

      // Where the stream runs, read from the hero's own layout so it follows any breakpoint.
      const layout = () => {
        const rect = canvas.getBoundingClientRect();
        box = rect;
        const part = (name: string) => host.querySelector<HTMLElement>(`[data-hero="${name}"]`)?.getBoundingClientRect();
        const copy = part("copy");
        const terminal = part("terminal");
        const strip = part("strip");
        const floor = strip ? strip.top - rect.top : rect.height;

        // The copy block as it is actually filled: its column is wider than its text.
        let copyBox = [-1, -1, -1, -1];
        if (copy) {
          let right = copy.left;
          for (const el of host.querySelectorAll<HTMLElement>('[data-hero="copy"] [data-hero-text]')) {
            right = Math.max(right, el.getBoundingClientRect().right);
          }
          if (right === copy.left) right = copy.right;
          copyBox = [copy.left - rect.left - 8, copy.top - rect.top - 8, right - rect.left + 8, copy.bottom - rect.top + 8];
        }

        const sideBySide = Boolean(copy && terminal && terminal.left >= copy.left + copy.width * 0.5);
        let band: [number, number, number, number];
        if (terminal && sideBySide && copy) {
          // Starts in the gap between the copy and the strip, rises to the terminal.
          const gapTop = copy.bottom - rect.top;
          const gap = Math.max(60, floor - gapTop);
          const end = terminal.top - rect.top + terminal.height / 2;
          band = [gapTop + gap * 0.5, end, Math.max(18, gap * 0.36), terminal.height * 0.66];
        } else if (terminal) {
          // Stacked layout: the stream runs level, behind and around the terminal.
          const mid = terminal.top - rect.top + terminal.height / 2;
          band = [mid, mid, terminal.height * 0.62, terminal.height * 0.62];
        } else {
          band = [rect.height * 0.72, rect.height * 0.5, rect.height * 0.08, rect.height * 0.24];
        }

        gl.uniform2f(u.uSize, rect.width, rect.height);
        gl.uniform4f(u.uBand, band[0], band[1], band[2], band[3]);
        gl.uniform4f(u.uCopy, copyBox[0], copyBox[1], copyBox[2], copyBox[3]);
        gl.uniform1f(u.uFloor, floor);
      };

      const resize = () => {
        const rect = canvas.getBoundingClientRect();
        if (rect.width < 2 || rect.height < 2) return;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        const width = Math.round(rect.width * dpr);
        const height = Math.round(rect.height * dpr);
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width;
          canvas.height = height;
        }
        // Density follows the area, so a phone gets a lighter stream than a desktop.
        const wanted = Math.round(Math.max(420, Math.min(2800, (rect.width * rect.height) / 520)));
        if (wanted !== builtFor) {
          builtFor = wanted;
          count = wanted;
          gl.bindBuffer(gl.ARRAY_BUFFER, instances);
          gl.bufferData(gl.ARRAY_BUFFER, buildInstances(wanted), gl.STATIC_DRAW);
        }
        gl.viewport(0, 0, width, height);
        layout();
        if (!running) draw(performance.now());
      };

      // Pointer state, eased on the CPU so the stream closes behind the cursor.
      const pointer = { x: -9999, y: -9999, tx: -9999, ty: -9999, strength: 0, target: 0, moved: 0 };
      const onPointer = (event: PointerEvent) => {
        if (event.pointerType === "touch") return;
        pointer.tx = event.clientX - box.left;
        pointer.ty = event.clientY - box.top;
        pointer.target = 1;
        pointer.moved = performance.now();
        if (pointer.strength < 0.02) {
          pointer.x = pointer.tx;
          pointer.y = pointer.ty;
        }
      };
      // The canvas scrolls with the page, so its box is re-read after scrolling.
      const onScroll = () => {
        box = canvas.getBoundingClientRect();
      };

      let running = false;
      let lost = false;
      let raf = 0;
      let visible = true;
      let last = 0;
      // Reduced motion draws one settled frame. Otherwise the clock starts mid-stream,
      // so the first frame is already a full band and not an empty one filling up.
      let clock = 41.5;
      let intro = still ? 1 : 0;
      const born = performance.now();

      function draw(now: number) {
        const dt = Math.min(64, last ? now - last : 16);
        last = now;
        if (!still) {
          clock += dt / 1000;
          intro = clamp01((now - born) / 1400);
          if (now - pointer.moved > 1400) pointer.target = 0;
          pointer.strength = damp(pointer.strength, pointer.target, dt, pointer.target ? 180 : 620);
          pointer.x = damp(pointer.x, pointer.tx, dt, 110);
          pointer.y = damp(pointer.y, pointer.ty, dt, 110);
        }
        gl.uniform1f(u.uTime, clock);
        gl.uniform1f(u.uIntro, intro);
        gl.uniform3f(u.uPointer, pointer.x, pointer.y, pointer.strength);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, count);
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

      // The copy and terminal settle after their entrance, and fonts can reflow them:
      // observing the host and its measured parts keeps the band where the layout is.
      const resizeObserver = new ResizeObserver(resize);
      resizeObserver.observe(canvas);
      for (const el of host.querySelectorAll<HTMLElement>("[data-hero]")) resizeObserver.observe(el);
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
      // The terminal rises into place for a second and a half; measure again once it has landed.
      const settle = window.setTimeout(layout, 2200);

      resize();
      draw(performance.now());
      canvas.dataset.state = "ready";
      play();

      cleanup = () => {
        pause();
        window.clearTimeout(settle);
        resizeObserver.disconnect();
        io.disconnect();
        document.removeEventListener("visibilitychange", onVisibility);
        host.removeEventListener("pointermove", onPointer as EventListener);
        window.removeEventListener("scroll", onScroll);
        canvas.removeEventListener("webglcontextlost", onLost);
        gl.deleteTexture(atlas);
        gl.deleteBuffer(quad);
        gl.deleteBuffer(instances);
        gl.deleteVertexArray(vao);
        gl.deleteProgram(program);
      };
    };

    // Let the headline paint first; the field is decoration and can arrive a beat later.
    const hasIdle = typeof window.requestIdleCallback === "function";
    const handle = hasIdle ? window.requestIdleCallback(() => void start(), { timeout: 900 }) : window.setTimeout(() => void start(), 120);

    return () => {
      disposed = true;
      if (hasIdle) window.cancelIdleCallback(handle);
      else window.clearTimeout(handle);
      cleanup();
    };
  }, []);

  return <canvas aria-hidden="true" className={className} ref={ref} />;
}
