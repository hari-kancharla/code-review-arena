"use client";

import { useEffect, useRef } from "react";

import { createProgramAsync, fontsReady, glyphAtlas, textureFromCanvas, uniforms } from "../../lib/gl";
import { clamp01, damp, reducedMotion } from "../../lib/motion";

// The footer wordmark: ARENA set in live characters.
//
// One full-screen quad. The fragment shader divides the canvas into character cells,
// looks up how much of the wordmark covers each cell, and draws a character whose
// weight follows a slow interference pattern. Cells inside the letters shimmer
// between white and purple; the pointer stirs whatever is near it.

const RAMP = ["·", ":", "-", "+", "=", "x", "#", "@"] as const;

const VERTEX = `#version 300 es
in vec2 aPos;
void main() { gl_Position = vec4(aPos, 0.0, 1.0); }`;

const FRAGMENT = `#version 300 es
precision highp float;
uniform vec2 uRes;
uniform float uCell;
uniform float uTime;
uniform float uReveal;
uniform vec3 uPointer;
uniform sampler2D uMask;
uniform sampler2D uAtlas;
uniform float uGlyphs;
out vec4 outColor;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

void main() {
  vec2 frag = vec2(gl_FragCoord.x, uRes.y - gl_FragCoord.y);
  vec2 cell = floor(frag / uCell);
  vec2 local = fract(frag / uCell);
  vec2 centre = (cell + 0.5) * uCell;
  // One mask texel per cell, so this is the share of the cell the wordmark covers.
  float cover = texture(uMask, centre / uRes).r;
  float inside = smoothstep(0.22, 0.68, cover);

  float t = uTime;
  float f = sin(cell.x * 0.21 + t * 0.7 + sin(cell.y * 0.33 - t * 0.45) * 1.6)
          + sin(cell.y * 0.27 - t * 0.55 + sin(cell.x * 0.12 + t * 0.3) * 2.1)
          + sin((cell.x + cell.y) * 0.09 + t * 0.35);
  f = f / 6.0 + 0.5;

  // The wordmark types itself in from the left with a ragged leading edge.
  float cols = uRes.x / uCell;
  float gate = step(cell.x / cols + (hash(cell) - 0.5) * 0.14, uReveal * 1.2 - 0.07);

  vec2 pd = (centre - uPointer.xy) / uCell;
  float near = exp(-dot(pd, pd) / 70.0) * uPointer.z;

  float level = inside * mix(0.42, 1.0, f) * gate;
  float dust = step(0.966, hash(cell + 3.7)) * (0.14 + 0.2 * f) * (1.0 - inside);
  level = clamp(max(level, dust) + near * (0.25 + 0.5 * inside), 0.0, 1.0);

  float idx = floor(level * (uGlyphs - 1.0) + 0.5);
  float tick = floor(t * 8.0);
  float scramble = step(0.94 - near * 0.5, hash(cell + tick * 0.37)) * max(inside, near);
  idx = mix(idx, floor(hash(cell + tick) * uGlyphs), scramble);
  idx = clamp(idx, 0.0, uGlyphs - 1.0);

  float a = texture(uAtlas, vec2((local.x + idx) / uGlyphs, local.y)).a;
  float strength = step(0.03, level) * mix(0.3, 1.0, max(inside * gate, near));
  float purple = max(smoothstep(0.7, 0.92, f) * inside, near * 0.9);
  vec3 colour = mix(vec3(0.96, 0.96, 0.97), vec3(0.698, 0.525, 0.973), purple);
  float alpha = a * strength * mix(0.55, 1.0, level);
  outColor = vec4(colour * alpha, alpha);
}`;

const UNIFORMS = ["uRes", "uCell", "uTime", "uReveal", "uPointer", "uMask", "uAtlas", "uGlyphs"] as const;

/**
 * Draws the wordmark and reduces it to one texel per character cell.
 *
 * The text is drawn large and then scaled down. Small canvas text snaps each glyph
 * to whole pixels, which shifts its width; drawn large, the geometry is exact and
 * the downscale averages coverage per cell.
 */
function drawMask(text: string, family: string, cols: number, rows: number) {
  const SCALE = 8;
  const big = document.createElement("canvas");
  big.width = Math.max(16, cols) * SCALE;
  big.height = Math.max(8, rows) * SCALE;
  const small = document.createElement("canvas");
  small.width = Math.max(16, cols);
  small.height = Math.max(8, rows);
  const ctx = big.getContext("2d");
  const out = small.getContext("2d");
  if (!ctx || !out) return small;
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, big.width, big.height);
  ctx.fillStyle = "#fff";
  ctx.textBaseline = "alphabetic";
  ctx.textAlign = "center";

  // The ink of the first and last letters meets the edges of the content column,
  // unless the band is too short for that, in which case the word is centred.
  const ref = 200;
  ctx.font = `900 ${ref}px ${family}`;
  const metrics = ctx.measureText(text);
  const capEm = (metrics.actualBoundingBoxAscent || ref * 0.72) / ref;
  const inkLeft = (metrics.actualBoundingBoxLeft ?? metrics.width / 2) / ref;
  const inkRight = (metrics.actualBoundingBoxRight ?? metrics.width / 2) / ref;
  const size = Math.min(big.width / (inkLeft + inkRight), (big.height * 0.96) / capEm);
  ctx.font = `900 ${size}px ${family}`;
  const inkWidth = (inkLeft + inkRight) * size;
  // textAlign is "center": x is the midpoint of the advance, the ink box is offset from it.
  const x = (big.width - inkWidth) / 2 + inkLeft * size;
  ctx.fillText(text, x, big.height / 2 + (capEm * size) / 2);

  out.imageSmoothingEnabled = true;
  out.imageSmoothingQuality = "high";
  out.drawImage(big, 0, 0, small.width, small.height);
  return small;
}

export function FooterWordmark({ className, text = "ARENA" }: { className?: string; text?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    let disposed = false;
    let cleanup = () => {};

    const start = async () => {
      await fontsReady();
      if (disposed) return;
      const gl = canvas.getContext("webgl2", {
        alpha: true,
        antialias: false,
        premultipliedAlpha: true,
        powerPreference: "low-power",
      });
      if (!gl) {
        canvas.dataset.state = "unsupported";
        return;
      }
      let program: WebGLProgram;
      try {
        // Compiled off the main thread where the browser allows it.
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
      const style = getComputedStyle(canvas);
      const mono = style.fontFamily || "monospace";
      const sans = style.getPropertyValue("--wordmark-font").trim() || "sans-serif";

      const quad = gl.createBuffer();
      const vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, quad);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      const loc = gl.getAttribLocation(program, "aPos");
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

      gl.useProgram(program);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.clearColor(0, 0, 0, 0);

      gl.activeTexture(gl.TEXTURE0);
      const atlas = textureFromCanvas(gl, glyphAtlas(RAMP, mono, 48, 600));
      gl.uniform1i(u.uAtlas, 0);
      gl.uniform1f(u.uGlyphs, RAMP.length);

      let mask: WebGLTexture | null = null;
      const still = reducedMotion();
      let dpr = 1;
      let cell = 10;

      const resize = () => {
        const rect = canvas.getBoundingClientRect();
        if (rect.width < 2 || rect.height < 2) return;
        dpr = Math.min(window.devicePixelRatio || 1, 2);
        const width = Math.round(rect.width * dpr);
        const height = Math.round(rect.height * dpr);
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width;
          canvas.height = height;
        }
        // Around 150 columns on a desktop, fewer on a phone so characters stay legible.
        const cellCss = Math.max(5.5, Math.min(10, rect.width / 150));
        cell = cellCss * dpr;
        gl.viewport(0, 0, width, height);
        gl.uniform2f(u.uRes, width, height);
        gl.uniform1f(u.uCell, cell);
        if (mask) gl.deleteTexture(mask);
        gl.activeTexture(gl.TEXTURE1);
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
        mask = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, mask);
        gl.texImage2D(
          gl.TEXTURE_2D,
          0,
          gl.RGBA,
          gl.RGBA,
          gl.UNSIGNED_BYTE,
          drawMask(text, sans, Math.ceil(rect.width / cellCss), Math.ceil(rect.height / cellCss)),
        );
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.uniform1i(u.uMask, 1);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, atlas);
        if (!running) draw(performance.now());
      };

      const pointer = { x: -9999, y: -9999, tx: -9999, ty: -9999, strength: 0, target: 0, moved: 0 };
      const onPointer = (event: PointerEvent) => {
        if (event.pointerType === "touch") return;
        const rect = canvas.getBoundingClientRect();
        pointer.tx = (event.clientX - rect.left) * dpr;
        pointer.ty = (event.clientY - rect.top) * dpr;
        if (pointer.strength < 0.02) {
          pointer.x = pointer.tx;
          pointer.y = pointer.ty;
        }
        pointer.target = 1;
        pointer.moved = performance.now();
      };
      const onLeave = () => {
        pointer.target = 0;
      };

      let running = false;
      let raf = 0;
      let visible = false;
      let last = 0;
      let clock = 3;
      let reveal = still ? 1 : 0;
      let revealStart = 0;

      function draw(now: number) {
        const dt = Math.min(64, last ? now - last : 16);
        last = now;
        if (!still) {
          clock += dt / 1000;
          if (revealStart) reveal = clamp01((now - revealStart) / 1700);
          if (now - pointer.moved > 1600) pointer.target = 0;
          pointer.strength = damp(pointer.strength, pointer.target, dt, pointer.target ? 160 : 520);
          pointer.x = damp(pointer.x, pointer.tx, dt, 90);
          pointer.y = damp(pointer.y, pointer.ty, dt, 90);
        }
        const eased = 1 - Math.pow(1 - reveal, 3);
        gl!.uniform1f(u.uTime, clock);
        gl!.uniform1f(u.uReveal, eased);
        gl!.uniform3f(u.uPointer, pointer.x, pointer.y, pointer.strength);
        gl!.clear(gl!.COLOR_BUFFER_BIT);
        gl!.drawArrays(gl!.TRIANGLE_STRIP, 0, 4);
      }
      const loop = (now: number) => {
        raf = 0;
        if (!running) return;
        draw(now);
        raf = requestAnimationFrame(loop);
      };
      const play = () => {
        if (still || running || !visible || document.hidden) return;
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
      const io = new IntersectionObserver(
        ([entry]) => {
          visible = entry.isIntersecting;
          if (visible) {
            if (!revealStart) revealStart = performance.now();
            play();
          } else pause();
        },
        { threshold: 0.15 },
      );
      io.observe(canvas);
      const onVisibility = () => (document.hidden ? pause() : play());
      document.addEventListener("visibilitychange", onVisibility);
      canvas.addEventListener("pointermove", onPointer, { passive: true });
      canvas.addEventListener("pointerleave", onLeave, { passive: true });

      resize();
      draw(performance.now());
      canvas.dataset.state = "ready";

      cleanup = () => {
        pause();
        resizeObserver.disconnect();
        io.disconnect();
        document.removeEventListener("visibilitychange", onVisibility);
        canvas.removeEventListener("pointermove", onPointer);
        canvas.removeEventListener("pointerleave", onLeave);
        gl.deleteTexture(atlas);
        if (mask) gl.deleteTexture(mask);
        gl.deleteBuffer(quad);
        gl.deleteVertexArray(vao);
        gl.deleteProgram(program);
      };
    };

    // The footer is far below the fold: build it only when it is about to be seen.
    const gate = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        gate.disconnect();
        void start();
      },
      { rootMargin: "600px 0px" },
    );
    gate.observe(canvas);

    return () => {
      disposed = true;
      gate.disconnect();
      cleanup();
    };
  }, [text]);

  return <canvas aria-hidden="true" className={className} ref={ref} />;
}
