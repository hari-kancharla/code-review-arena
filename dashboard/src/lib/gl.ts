// Minimal WebGL2 helpers. The two canvases on the site (hero stream, footer wordmark)
// are small hand-written programs; a rendering library would add far more code than
// they contain.

/**
 * Compiles and links a program without holding the main thread while the driver
 * works. Where KHR_parallel_shader_compile exists, completion is polled between
 * frames; elsewhere this falls back to the blocking check.
 */
export function createProgramAsync(gl: WebGL2RenderingContext, vertex: string, fragment: string): Promise<WebGLProgram> {
  const make = (type: number, source: string) => {
    const shader = gl.createShader(type);
    if (!shader) throw new Error("shader allocation failed");
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    return shader;
  };
  let program: WebGLProgram;
  let vs: WebGLShader;
  let fs: WebGLShader;
  try {
    const created = gl.createProgram();
    if (!created) throw new Error("program allocation failed");
    program = created;
    vs = make(gl.VERTEX_SHADER, vertex);
    fs = make(gl.FRAGMENT_SHADER, fragment);
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
  } catch (error) {
    return Promise.reject(error);
  }
  const finish = () => {
    const linked = gl.getProgramParameter(program, gl.LINK_STATUS);
    const log = linked ? "" : `${gl.getProgramInfoLog(program)} ${gl.getShaderInfoLog(vs)} ${gl.getShaderInfoLog(fs)}`;
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!linked) {
      gl.deleteProgram(program);
      throw new Error(`program link failed: ${log}`);
    }
    return program;
  };
  const parallel = gl.getExtension("KHR_parallel_shader_compile");
  if (!parallel) {
    try {
      return Promise.resolve(finish());
    } catch (error) {
      return Promise.reject(error);
    }
  }
  return new Promise((resolve, reject) => {
    const poll = () => {
      if (gl.isContextLost()) {
        reject(new Error("context lost"));
        return;
      }
      if (!gl.getProgramParameter(program, parallel.COMPLETION_STATUS_KHR)) {
        window.setTimeout(poll, 32);
        return;
      }
      try {
        resolve(finish());
      } catch (error) {
        reject(error);
      }
    };
    poll();
  });
}

export function uniforms<T extends string>(
  gl: WebGL2RenderingContext,
  program: WebGLProgram,
  names: readonly T[],
) {
  const out = {} as Record<T, WebGLUniformLocation | null>;
  for (const name of names) out[name] = gl.getUniformLocation(program, name);
  return out;
}

/**
 * Renders a row of glyphs into a canvas for use as a texture atlas: white on
 * transparent, one square cell per glyph.
 */
export function glyphAtlas(glyphs: readonly string[], fontFamily: string, cell = 64, weight = 500) {
  const canvas = document.createElement("canvas");
  canvas.width = cell * glyphs.length;
  canvas.height = cell;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("2d context unavailable");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = "#fff";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.font = `${weight} ${Math.round(cell * 0.82)}px ${fontFamily}`;
  glyphs.forEach((glyph, index) => {
    ctx.fillText(glyph, cell * index + cell / 2, cell / 2 + cell * 0.04);
  });
  return canvas;
}

export function textureFromCanvas(gl: WebGL2RenderingContext, source: HTMLCanvasElement) {
  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
  gl.generateMipmap(gl.TEXTURE_2D);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return texture;
}

/** Resolves once web fonts are usable, or after a short timeout. */
export function fontsReady(timeoutMs = 1500) {
  const fonts = (document as Document & { fonts?: FontFaceSet }).fonts;
  if (!fonts) return Promise.resolve();
  return Promise.race([
    fonts.ready.then(() => undefined),
    new Promise<void>((resolve) => setTimeout(resolve, timeoutMs)),
  ]);
}

/** Deterministic PRNG so the field looks the same on every load. */
export function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
