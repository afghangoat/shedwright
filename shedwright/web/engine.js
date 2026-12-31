// A small WebGL2 renderer for extruded framing members. No dependencies.
// One draw call; per-member position, opacity and tint live in a float texture.
"use strict";

const LOOK = {
  // role or material -> [r, g, b, kind]; kinds: 0 wood, 1 sheet, 2 metal, 3 concrete, 4 glass, 5 painted
  timber: [0.86, 0.70, 0.49, 0], treated: [0.60, 0.60, 0.42, 0], osb: [0.82, 0.68, 0.46, 1],
  cladding: [0.76, 0.51, 0.31, 0], trim: [0.25, 0.27, 0.26, 5], door: [0.24, 0.41, 0.34, 5],
  window: [0.25, 0.27, 0.26, 5], glass: [0.55, 0.70, 0.74, 4], steel: [0.27, 0.29, 0.30, 2],
  concrete: [0.72, 0.71, 0.68, 3],
};
const linear = v => Math.pow(v, 2.2);
const PAPER = [0.905, 0.885, 0.845];

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot3 = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross3 = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm3 = a => { const n = Math.hypot(...a) || 1; return [a[0] / n, a[1] / n, a[2] / n]; };
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const mix = (a, b, t) => a + (b - a) * t;
const easeOut = t => 1 - Math.pow(1 - clamp(t), 3);
const easeInOut = t => { t = clamp(t); return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; };

function mul(a, b) {
  const o = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
    let s = 0;
    for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
    o[c * 4 + r] = s;
  }
  return o;
}
function lookAt(eye, at, up) {
  const z = norm3(sub(eye, at)), x = norm3(cross3(up, z)), y = cross3(z, x);
  return new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot3(x, eye), -dot3(y, eye), -dot3(z, eye), 1]);
}
function perspective(fov, aspect, near, far) {
  const f = 1 / Math.tan(fov / 2), d = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * d, -1, 0, 0, 2 * far * near * d, 0]);
}
function ortho(r, near, far) {
  const d = 1 / (near - far);
  return new Float32Array([1 / r, 0, 0, 0, 0, 1 / r, 0, 0, 0, 0, 2 * d, 0, 0, 0, (far + near) * d, 1]);
}

const VS_COMMON = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
uniform sampler2D uMembers;
vec4 row(int id, int r) { return texelFetch(uMembers, ivec2(id, r), 0); }
`;
const VS_SOLID = VS_COMMON + `
in vec3 aPos; in vec3 aNormal; in float aId;
uniform mat4 uView; uniform int uPass;
out vec3 vWorld; out vec3 vLocal; flat out vec3 vNormal; flat out vec4 vLook; flat out vec4 vTint; flat out vec4 vAxis; flat out float vAlpha;
void main() {
  int id = int(aId + 0.5);
  vec4 move = row(id, 0); vLook = row(id, 2);
  vAlpha = move.w * (vLook.w > 3.5 && vLook.w < 4.5 ? 0.38 : 1.0);
  vTint = row(id, 1); vAxis = row(id, 3);
  vLocal = aPos; vWorld = aPos + move.xyz; vNormal = aNormal;
  gl_Position = uView * vec4(vWorld, 1.0);
  bool solid = vAlpha > 0.985;
  if (vAlpha < 0.01 || (uPass == 0 && !solid) || (uPass == 1 && solid) || (uPass == 2 && vAlpha < 0.6)) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
}`;
const FS_LIGHT = `
uniform sampler2D uSunMap, uSkyMap; uniform mat4 uSun, uSky; uniform vec3 uSunDir;
const vec2 DISK[16] = vec2[](vec2(-.94,-.40),vec2(.95,-.77),vec2(-.09,-.93),vec2(.34,.29),vec2(-.92,.46),vec2(-.82,-.88),vec2(-.38,.28),vec2(.97,.76),
  vec2(.44,-.98),vec2(.54,-.47),vec2(-.26,-.42),vec2(.79,.19),vec2(-.24,1.),vec2(-.81,.91),vec2(.20,.79),vec2(.14,-.14));
float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
float seen(sampler2D map, mat4 m, vec3 p, float radius, float bias) {
  vec4 q = m * vec4(p, 1.0); vec3 c = q.xyz * 0.5 + 0.5;
  if (any(lessThan(c.xy, vec2(0.0))) || any(greaterThan(c.xy, vec2(1.0)))) return 1.0;
  float a = hash(gl_FragCoord.xy) * 6.2832, s = 0.0; mat2 r = mat2(cos(a), sin(a), -sin(a), cos(a));
  for (int i = 0; i < 16; i++) s += texture(map, c.xy + r * DISK[i] * radius).r > c.z - bias ? 1.0 : 0.0;
  return s / 16.0;
}
vec3 finish(vec3 c) { c = max(c, 0.0); c = c * (1.0 + c * 0.12) / (1.0 + c * 0.34); return pow(c, vec3(1.0 / 2.2)); }
`;
const FS_SOLID = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
in vec3 vWorld; in vec3 vLocal; flat in vec3 vNormal; flat in vec4 vLook; flat in vec4 vTint; flat in vec4 vAxis; flat in float vAlpha;
uniform vec3 uEye; uniform int uPass; out vec4 color;
` + FS_LIGHT + `
float h3(vec3 p) { p = fract(p * vec3(.1031, .1030, .0973)); p += dot(p, p.yxz + 33.33); return fract((p.x + p.y) * p.z); }
float noise(vec3 p) { vec3 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(h3(i), h3(i + vec3(1,0,0)), f.x), mix(h3(i + vec3(0,1,0)), h3(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(h3(i + vec3(0,0,1)), h3(i + vec3(1,0,1)), f.x), mix(h3(i + vec3(0,1,1)), h3(i + vec3(1,1,1)), f.x), f.y), f.z); }
void main() {
  if (uPass == 2) { color = vec4(1.0); return; }
  vec3 n = normalize(vNormal), base = vLook.rgb, axis = vAxis.xyz; float kind = vLook.w, seed = vAxis.w * 17.0, gloss = 0.0;
  if (kind < 0.5 || kind > 4.5) {
    float along = dot(vLocal, axis); vec3 q = (vLocal - along * axis) * 26.0 + axis * along * 0.9 + seed;
    float rings = noise(q + noise(q * 0.5) * 1.5), fine = noise(q * vec3(4.0) + seed), end = abs(dot(n, axis));
    float g = kind < 0.5 ? 1.0 : 0.25;
    base *= 1.0 + g * ((rings - 0.5) * 0.34 + (fine - 0.5) * 0.12 + (vAxis.w - 0.5) * 0.20 - end * 0.16);
  } else if (kind < 1.5) {
    float a = noise(vLocal * vec3(60.0, 22.0, 30.0) + seed), b = noise(vLocal * vec3(20.0, 66.0, 44.0) + 9.0);
    base *= 0.86 + 0.34 * max(a, b) * step(0.35, a + b * 0.4) + (vAxis.w - 0.5) * 0.06;
  } else if (kind < 2.5) { gloss = 0.35; } else if (kind < 3.5) { base *= 0.94 + 0.12 * noise(vLocal * 90.0); } else { gloss = 1.0; }
  base = mix(base, vTint.rgb, vTint.a);
  vec3 p = vWorld + n * 0.006;
  float lit = max(dot(n, uSunDir), 0.0);
  float sun = lit > 0.0 ? lit * seen(uSunMap, uSun, p, 0.0011, 0.0009) : 0.0;
  float sky = mix(0.42, 1.0, seen(uSkyMap, uSky, p + n * 0.05, 0.030, 0.002));
  vec3 amb = mix(vec3(0.42, 0.37, 0.31), vec3(0.66, 0.74, 0.84), n.z * 0.5 + 0.5) * sky;
  vec3 view = normalize(uEye - vWorld), halfway = normalize(view + uSunDir);
  vec3 c = base * (amb * 0.95 + vec3(1.0, 0.93, 0.82) * 2.05 * sun);
  c += gloss * (0.10 + 0.5 * pow(1.0 - max(dot(n, view), 0.0), 4.0)) * vec3(0.75, 0.85, 0.95) * sky + gloss * sun * pow(max(dot(n, halfway), 0.0), 60.0);
  color = vec4(finish(c), vAlpha);
}`;
const VS_LINE = VS_COMMON + `
in vec3 aPos; in float aId; uniform mat4 uView; flat out float vA;
void main() { int id = int(aId + 0.5); vec4 m = row(id, 0); vA = m.w * (row(id, 2).w > 3.5 && row(id, 2).w < 4.5 ? 0.5 : 1.0);
  gl_Position = uView * vec4(aPos + m.xyz, 1.0); if (vA < 0.02) gl_Position = vec4(2.0, 2.0, 2.0, 1.0); }`;
const FS_LINE = `#version 300 es
precision highp float; flat in float vA; uniform float uInk; out vec4 color; void main() { color = vec4(0.10, 0.07, 0.04, vA * uInk); }`;
const VS_GROUND = `#version 300 es
precision highp float; in vec3 aPos; uniform mat4 uView; out vec3 vWorld; void main() { vWorld = aPos; gl_Position = uView * vec4(aPos, 1.0); }`;
const FS_GROUND = `#version 300 es
precision highp float; precision highp sampler2D; in vec3 vWorld; uniform vec3 uPaper; uniform vec2 uCentre; out vec4 color;
` + FS_LIGHT + `
float grid(vec2 p, float s, float w) { vec2 q = p / s, d = fwidth(q); vec2 g = abs(fract(q - 0.5) - 0.5) / d; return (1.0 - clamp(min(g.x, g.y) - w, 0.0, 1.0)) * clamp(0.35 / max(d.x, d.y), 0.0, 1.0); }
void main() {
  float far = smoothstep(3.0, 11.0, length(vWorld.xy - uCentre));
  float sun = seen(uSunMap, uSun, vWorld, 0.0016, 0.0009), sky = seen(uSkyMap, uSky, vWorld + vec3(0, 0, 0.02), 0.040, 0.002);
  vec3 c = uPaper * mix(vec3(0.50, 0.54, 0.60), vec3(1.0), sun) * mix(0.62, 1.0, sky);
  float ink = grid(vWorld.xy, 1.0, 0.6) * 0.20 + grid(vWorld.xy, 0.25, 0.1) * 0.07;
  c = mix(c, vec3(0.30, 0.38, 0.45), ink * (1.0 - far));
  color = vec4(mix(c, uPaper, far), 1.0);
}`;

class Scene {
  constructor(canvas, options = {}) {
    this.canvas = canvas;
    const gl = this.gl = canvas.getContext("webgl2", { antialias: true, preserveDrawingBuffer: !!options.keep, alpha: false });
    if (!gl) throw new Error("This viewer needs WebGL 2.");
    this.solid = this.program(VS_SOLID, FS_SOLID); this.line = this.program(VS_LINE, FS_LINE); this.ground = this.program(VS_GROUND, FS_GROUND);
    this.sun = this.depthMap(options.shadow || 2048); this.sky = this.depthMap(1024);
    this.sunDir = norm3([-0.62, -0.72, 0.95]);
    this.quad = this.buffer(new Float32Array([-40, -40, 0, 40, -40, 0, -40, 40, 0, 40, 40, 0]));
    this.models = [];
  }
  program(vs, fs) {
    const gl = this.gl, p = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    }
    ["aPos", "aNormal", "aId"].forEach((n, i) => gl.bindAttribLocation(p, i, n));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    const u = {};
    for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) { const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n); }
    return { p, u };
  }
  buffer(data) { const gl = this.gl, b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW); return b; }
  depthMap(size) {
    const gl = this.gl, tex = gl.createTexture(), fbo = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.DEPTH_COMPONENT24, size, size, 0, gl.DEPTH_COMPONENT, gl.UNSIGNED_INT, null);
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
    for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE);
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, tex, 0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    return { tex, fbo, size };
  }

  // members: [{p: convex parts, a: axis, l, h, e: outline edges, m: material, d: long axis}] in mm
  add(members) {
    const gl = this.gl, V = [], E = [], n = members.length, state = new Float32Array(n * 16);
    const plane = { x: [1, 2, 0], y: [0, 2, 1], z: [0, 1, 2] };
    members.forEach((m, id) => {
      const [ia, ib, ic] = plane[m.a], flip = m.a === "y" ? -1 : 1;
      const at = (q, c) => { const v = [0, 0, 0]; v[ia] = q[0] / 1000; v[ib] = q[1] / 1000; v[ic] = c / 1000; return v; };
      const tri = (a, b, c, k) => { for (const v of [a, b, c]) V.push(...v, ...k, id); };
      for (const part of m.p) for (const [c, s] of [[m.l, -1], [m.h, 1]]) {
        const k = [0, 0, 0]; k[ic] = s;
        for (let i = 1; i + 1 < part.length; i++) tri(at(part[0], c), at(part[i], c), at(part[i + 1], c), k);
      }
      const corners = new Map();
      for (const [a, b] of m.e) {
        const dx = b[0] - a[0], dy = b[1] - a[1], len = Math.hypot(dx, dy), k = [0, 0, 0];
        k[ia] = dy / len; k[ib] = -dx / len;
        const p = [at(a, m.l), at(b, m.l), at(b, m.h), at(a, m.h)];
        tri(p[0], p[1], p[2], k); tri(p[0], p[2], p[3], k);
        if (m.r === "roof deck") continue;   // its outline would show through the thin steel above
        E.push(...p[0], id, ...p[1], id, ...p[3], id, ...p[2], id);
        for (const q of [a, b]) {
          const key = q.map(v => v.toFixed(1)).join(), d = [dx / len, dy / len], old = corners.get(key);
          if (!old) corners.set(key, { q, d, sharp: false }); else if (Math.abs(old.d[0] * d[1] - old.d[1] * d[0]) > 0.02) old.sharp = true;
        }
      }
      for (const { q, sharp } of corners.values()) if (sharp) E.push(...at(q, m.l), id, ...at(q, m.h), id);
      const look = [...LOOK[m.m].slice(0, 3).map(linear), LOOK[m.m][3]], seed = ((id * 0.6180339) % 1);
      state.set([0, 0, 0, 1], id * 4); state.set([0, 0, 0, 0], (n + id) * 4);
      state.set(look, (2 * n + id) * 4); state.set([...m.d, seed], (3 * n + id) * 4);
    });
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, n, 4, 0, gl.RGBA, gl.FLOAT, state);
    const model = { members, n, state, tex, solids: this.buffer(new Float32Array(V)), count: V.length / 7, lines: this.buffer(new Float32Array(E)), edges: E.length / 4, visible: true };
    model.pose = (id, dx, dy, dz, alpha) => { state[id * 4] = dx; state[id * 4 + 1] = dy; state[id * 4 + 2] = dz; state[id * 4 + 3] = alpha; };
    model.tint = (id, rgb, amount) => { const o = (n + id) * 4; state[o] = linear(rgb[0]); state[o + 1] = linear(rgb[1]); state[o + 2] = linear(rgb[2]); state[o + 3] = amount; };
    this.models.push(model);
    return model;
  }

  camera({ target, yaw, pitch, dist, fov = 0.5, shift = [0, 0] }) {
    const eye = [target[0] + dist * Math.cos(pitch) * Math.cos(yaw), target[1] + dist * Math.cos(pitch) * Math.sin(yaw), target[2] + dist * Math.sin(pitch)];
    const proj = perspective(fov, this.canvas.width / this.canvas.height, 0.2, 80);
    proj[8] = -shift[0]; proj[9] = -shift[1];
    this.eye = eye; this.view = mul(proj, lookAt(eye, target, [0, 0, 1])); this.target = target;
  }
  project(p) {
    const v = this.view, q = [0, 1, 3].map(r => v[r] * p[0] + v[4 + r] * p[1] + v[8 + r] * p[2] + v[12 + r]);
    return [(q[0] / q[2] * 0.5 + 0.5), (0.5 - q[1] / q[2] * 0.5)];
  }
  attach(buffer, stride, layout) {
    const gl = this.gl;
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    for (let i = 0; i < 3; i++) gl.disableVertexAttribArray(i);
    for (const [slot, size, offset] of layout) { gl.enableVertexAttribArray(slot); gl.vertexAttribPointer(slot, size, gl.FLOAT, false, stride * 4, offset * 4); }
  }
  solids(prog, view, pass) {
    const gl = this.gl;
    gl.uniformMatrix4fv(prog.u.uView, false, view); gl.uniform1i(prog.u.uPass, pass);
    for (const m of this.models) if (m.visible) {
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, m.tex);
      this.attach(m.solids, 7, [[0, 3, 0], [1, 3, 3], [2, 1, 6]]);
      gl.drawArrays(gl.TRIANGLES, 0, m.count);
    }
  }
  lights(prog) {
    const gl = this.gl, u = prog.u;
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, this.sun.tex); gl.uniform1i(u.uSunMap, 1);
    gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, this.sky.tex); gl.uniform1i(u.uSkyMap, 2);
    gl.uniformMatrix4fv(u.uSun, false, this.sunView); gl.uniformMatrix4fv(u.uSky, false, this.skyView);
    if (u.uSunDir) gl.uniform3fv(u.uSunDir, this.sunDir);
  }
  render({ ink = 0.5, centre = [2, 1.5], reach = 5.2 } = {}) {
    const gl = this.gl, c = [centre[0], centre[1], 1.2];
    for (const m of this.models) if (m.visible) {
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, m.tex);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, m.n, 4, gl.RGBA, gl.FLOAT, m.state);
    }
    const from = d => [c[0] + d[0] * 14, c[1] + d[1] * 14, c[2] + d[2] * 14];
    this.sunView = mul(ortho(reach, 1, 30), lookAt(from(this.sunDir), c, [0, 0, 1]));
    this.skyView = mul(ortho(reach, 1, 30), lookAt(from([0, 0, 1]), c, [0, 1, 0]));
    gl.enable(gl.DEPTH_TEST); gl.disable(gl.BLEND); gl.depthMask(true);
    gl.useProgram(this.solid.p); gl.uniform1i(this.solid.u.uMembers, 0);
    gl.uniform1i(this.solid.u.uSunMap, 1); gl.uniform1i(this.solid.u.uSkyMap, 2);
    for (const k of [gl.TEXTURE1, gl.TEXTURE2]) { gl.activeTexture(k); gl.bindTexture(gl.TEXTURE_2D, null); }
    for (const [map, view] of [[this.sun, this.sunView], [this.sky, this.skyView]]) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, map.fbo); gl.viewport(0, 0, map.size, map.size); gl.clear(gl.DEPTH_BUFFER_BIT);
      this.solids(this.solid, view, 2);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, this.canvas.width, this.canvas.height);

    const paper = PAPER;
    gl.clearColor(...paper, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

    gl.useProgram(this.ground.p); this.lights(this.ground);
    gl.uniformMatrix4fv(this.ground.u.uView, false, this.view); gl.uniform3fv(this.ground.u.uPaper, paper); gl.uniform2fv(this.ground.u.uCentre, centre);
    this.attach(this.quad, 3, [[0, 3, 0]]); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

    gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(0.5, 1);
    gl.useProgram(this.solid.p); this.lights(this.solid); gl.uniform3fv(this.solid.u.uEye, this.eye);
    this.solids(this.solid, this.view, 0);
    gl.disable(gl.POLYGON_OFFSET_FILL);
    gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false);
    gl.useProgram(this.line.p); gl.uniform1i(this.line.u.uMembers, 0); gl.uniformMatrix4fv(this.line.u.uView, false, this.view); gl.uniform1f(this.line.u.uInk, ink);
    for (const m of this.models) if (m.visible) {
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, m.tex);
      this.attach(m.lines, 4, [[0, 3, 0], [2, 1, 3]]); gl.drawArrays(gl.LINES, 0, m.edges);
    }
    gl.useProgram(this.solid.p); this.solids(this.solid, this.view, 1);
    gl.depthMask(true);
  }
  // Nearest member under a canvas point, by casting a ray against every convex part.
  pick(model, fx, fy) {
    const inv = invert(this.view), un = z => { const p = [fx * 2 - 1, 1 - fy * 2, z, 1], o = [0, 0, 0, 0];
      for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) o[r] += inv[k * 4 + r] * p[k]; return [o[0] / o[3], o[1] / o[3], o[2] / o[3]]; };
    const a = un(-1), d = norm3(sub(un(1), a)), plane = { x: [1, 2, 0], y: [0, 2, 1], z: [0, 1, 2] };
    let best = null, near = 1e9;
    model.members.forEach((m, id) => {
      if (model.state[id * 4 + 3] < 0.5) return;
      const [ia, ib, ic] = plane[m.a], o = [0, 1, 2].map(i => (a[i] - model.state[id * 4 + i]) * 1000);
      for (const part of m.p) {
        let t0 = -1e9, t1 = 1e9;
        const cut = (dist, slope) => { if (Math.abs(slope) < 1e-9) { if (dist > 0) t0 = 1e9; } else if (slope > 0) t1 = Math.min(t1, -dist / slope); else t0 = Math.max(t0, -dist / slope); };
        cut(o[ic] - m.h, d[ic]); cut(m.l - o[ic], -d[ic]);
        for (let i = 0; i < part.length; i++) {
          const p = part[i], q = part[(i + 1) % part.length], nx = q[1] - p[1], ny = p[0] - q[0], len = Math.hypot(nx, ny);
          if (len > 1e-6) cut(((o[ia] - p[0]) * nx + (o[ib] - p[1]) * ny) / len, (d[ia] * nx + d[ib] * ny) / len);
        }
        if (t0 < t1 && t0 > 0 && t0 < near) { near = t0; best = id; }
      }
    });
    return best;
  }
}

function invert(m) {
  const a = Array.from({ length: 4 }, (_, r) => Array.from({ length: 8 }, (_, c) => c < 4 ? m[c * 4 + r] : +(c - 4 === r)));
  for (let i = 0; i < 4; i++) {
    let p = i; for (let r = i + 1; r < 4; r++) if (Math.abs(a[r][i]) > Math.abs(a[p][i])) p = r;
    [a[i], a[p]] = [a[p], a[i]]; const d = a[i][i];
    for (let c = 0; c < 8; c++) a[i][c] /= d;
    for (let r = 0; r < 4; r++) if (r !== i) { const k = a[r][i]; for (let c = 0; c < 8; c++) a[r][c] -= k * a[i][c]; }
  }
  const o = new Float32Array(16);
  for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) o[c * 4 + r] = a[r][c + 4];
  return o;
}

// Where each piece flies in from, and in what order it lands inside its step.
function choreograph(members) {
  const steps = {};
  members.forEach((m, id) => (steps[m.s] = steps[m.s] || []).push(id));
  const plan = members.map(() => null);
  for (const ids of Object.values(steps)) {
    const key = id => { const m = members[id], c = m.c; return m.s === 9 || m.s === 6 ? c[2] * 4 + c[0] + c[1] : m.s === 4 ? ["bottom plate", "stud", "king stud", "jack stud", "header", "sill", "cripple", "noggin", "top plate"].indexOf(m.r) * 1500 + c[0] + c[1] : c[0] + c[1] * 0.4 + (m.r === "bearer" || m.r === "covering" || m.r === "flashing" || m.r === "blocking" || m.r === "tie" ? 9000 : 0); };
    ids.sort((a, b) => key(a) - key(b));
    ids.forEach((id, i) => {
      const m = members[id], out = { front: [0, -1.1, 0.25], back: [0, 1.1, 0.25], left: [-1.1, 0, 0.25], right: [1.1, 0, 0.25] }[m.w];
      plan[id] = { step: m.s, order: ids.length > 1 ? i / (ids.length - 1) : 0, from: m.s >= 6 && out ? out : [0, 0, m.s <= 3 ? 0.7 : 1.1] };
    });
  }
  return plan;
}
// progress p runs 0..10; a piece in step s lands somewhere inside s-1..s
function pose(model, plan, p, extra) {
  let landed = 0;
  plan.forEach((k, id) => {
    const t = clamp((p - (k.step - 1) - k.order * 0.62) / 0.36), e = 1 - easeOut(t), off = extra ? extra(id) : null;
    if (t > 0.5) landed++;
    model.pose(id, k.from[0] * e + (off ? off[0] : 0), k.from[1] * e + (off ? off[1] : 0), k.from[2] * e + (off ? off[2] : 0), clamp(t * 3) * (off && off.length > 3 ? off[3] : 1));
  });
  return landed;
}
