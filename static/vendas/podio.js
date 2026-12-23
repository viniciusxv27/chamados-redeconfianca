/* O fundo vivo do pódio do BSC (23/12/2026): placas de vidro hexagonais, a logo traçada em luz e a malha da capa.
   Desenhado na placa de vídeo (WebGL), então o vidro distorce de verdade o que passa atrás. Reage: o ponteiro vira uma lente
   que se funde às placas, o clique solta uma onda e cada lugar do pódio acende o hexágono dele na logo (1º em cima, 2º à
   esquerda, 3º à direita). Sem WebGL, em computador lento, na impressão ou com "reduzir movimento", fica a imagem parada
   de podio/podio-hex-*.webp, que é um retrato desta mesma cena. */
(() => {
  "use strict";
  const app = document.getElementById("pnApp");
  if (!app || !app.querySelector(".pn-podio")) return;
  const calmo = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches), raiz = document.documentElement;

  // os três traços da logo (medidos em logo-simbolo.png, 440 × 464), do começo da linha até o ponto
  const LOGO = [[66, 188, 66, 108, 220, 20, 365, 106, 365, 254, 262, 278], [214, 402, 144, 444, 18, 376, 18, 228, 144, 158, 216, 206], [365, 184, 422, 200, 422, 376, 298, 444, 152, 354, 170, 278]];
  // placas: canto (x, y), distância até ele, raio, cor (1 roxo, -1 laranja, 0 claro) e profundidade; vizinhas em favo, a 60°
  const PLACAS = [[-1, -1, 74, 92, 84, 1, 1], [-1, -1, 203, 40, 46, .2, .6], [-1, -1, 148, 214, 40, .5, .7], [-1, 1, 52, 66, 62, .7, .9], [-1, 1, 154, 34, 34, 0, .5],
    [1, 1, 78, 96, 88, -1, 1], [1, 1, 210, 42, 46, -.2, .6], [1, 1, 146, 222, 38, -.5, .7], [1, -1, 56, 70, 60, -.6, .9], [1, -1, 158, 38, 32, 0, .5]];
  const N = PLACAS.length;

  const VERT = "attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
  const FRAG = `
precision highp float;
uniform vec2 R, M; uniform float D, T, E, A, MR; uniform vec4 P[${N}]; uniform vec2 V[18]; uniform vec3 F, W[3], L;
const vec3 ROXO = vec3(.486,.227,.929), LARANJA = vec3(.957,.376,.165), LILAS = vec3(.655,.545,.98);
float hex(vec2 p, float r) {              // hexágono de pé, como o da logo, com o canto arredondado
  float c = r * .2; r -= c; p = abs(p.yx);
  const vec3 k = vec3(-.8660254, .5, .5773503);
  p -= 2. * min(dot(k.xy, p), 0.) * k.xy;
  p -= vec2(clamp(p.x, -k.z * r, k.z * r), r);
  return length(p) * sign(p.y) - c;
}
float une(float a, float b, float k) { float h = max(k - abs(a - b), 0.) / k; return min(a, b) - h * h * k * .25; }
float vidro(vec2 p) {
  float d = 1e4;
  for (int i = 0; i < ${N}; i++) d = une(d, hex(p - P[i].xy, P[i].z), 30.);
  if (MR > 2.) d = une(d, hex(p - M, MR), 44.);
  return d;
}
vec3 fundo(vec2 p) {
  vec2 u = p / R.y, q = p;
  vec3 c = mix(vec3(.978,.966,.995), vec3(.082,.035,.145), E);
  float t = T * .16;
  float g1 = exp(-dot(u - vec2(-.78 + .1 * sin(t), -.1 + .12 * cos(t * 1.3)), u - vec2(-.78 + .1 * sin(t), -.1 + .12 * cos(t * 1.3))) * 3.4);
  float g2 = exp(-dot(u - vec2(.82 + .1 * cos(t), .16 + .12 * sin(t * 1.2)), u - vec2(.82 + .1 * cos(t), .16 + .12 * sin(t * 1.2))) * 3.2);
  float g3 = exp(-dot(u - vec2(.12 * sin(t * .8), -.42), u - vec2(.12 * sin(t * .8), -.42)) * 4.);
  c = mix(c, mix(vec3(.80,.70,1.), vec3(.40,.17,.80), E), g1 * mix(.85, .8, E));
  c = mix(c, mix(vec3(1.,.77,.66), vec3(.80,.29,.13), E), g2 * mix(.85, .66, E));
  c = mix(c, mix(vec3(.93,.88,1.), vec3(.30,.13,.56), E), g3 * .6);
  float onda = 0.;
  for (int i = 0; i < 3; i++) if (W[i].z >= 0.) {
    float d = hex(p - W[i].xy, 20. + W[i].z * 620.), f = (1. - W[i].z) * exp(-d * d / 900.);
    onda += f; q -= normalize(p - W[i].xy + .01) * f * 14.;
  }
  // a malha da capa; acende perto do ponteiro e por onde a onda passa
  vec2 m = abs(fract(q / 46. + .5) - .5) * 46.;
  float malha = 1. - smoothstep(.3, 1.3, min(m.x, m.y)), perto = MR > 2. ? exp(-dot(p - M, p - M) / 26000.) : 0.;
  c = mix(c, mix(ROXO, LILAS, E), malha * (.1 + .32 * perto + .5 * onda));
  c += mix(vec3(.0), vec3(.14,.08,.2), E) * onda;
  // a logo: cada traço se desenha até o ponto, e a luz corre por ele
  for (int i = 0; i < 3; i++) {
    float foco = i == 0 ? F.x : i == 1 ? F.y : F.z, s = 0., total = 0., melhor = 1e4, onde = 0.;
    for (int j = 0; j < 5; j++) total += distance(V[i * 6 + j], V[i * 6 + j + 1]);
    for (int j = 0; j < 5; j++) {
      vec2 a = L.xy + V[i * 6 + j] * L.z, b = L.xy + V[i * 6 + j + 1] * L.z, ab = b - a, ap = q - a;
      float h = clamp(dot(ap, ab) / dot(ab, ab), 0., 1.), d = length(ap - ab * h), lj = length(ab) / L.z;
      if (d < melhor && s + h * lj <= A * total + 1.) { melhor = d; onde = (s + h * lj) / total; }
      s += lj;
    }
    vec2 fim = L.xy + V[i * 6 + 5] * L.z;
    float esp = 8. * L.z, linha = 1. - smoothstep(esp - 1., esp + 1., melhor), pt = 1. - smoothstep(24. * L.z - 1., 24. * L.z + 1., length(q - fim)) ;
    linha = max(linha, pt * smoothstep(.92, 1., A));
    float x = fract(T * .17 + float(i) * .333) * 1.5 - .2, pulso = exp(-pow((onde - x) * 9., 2.));
    vec3 metal = i == 0 ? vec3(.98,.72,.10) : i == 1 ? mix(vec3(.36,.47,.68), vec3(.72,.80,.92), E) : vec3(.86,.50,.24);
    vec3 cor = mix(mix(ROXO, LARANJA, smoothstep(-.42, .46, u.x + u.y * .35)), LILAS, E * .35);
    cor = mix(cor, metal, foco);
    float halo = exp(-max(melhor - esp, 0.) / mix(9., 15., E));
    c = mix(c, cor, linha * (mix(.24, .42, E) + .42 * pulso + .5 * foco));
    c = mix(c, cor, halo * (1. - linha) * (.05 + .3 * pulso + .3 * foco) * mix(.8, 1., E));
    float m2 = min(melhor, max(length(q - fim) - 24. * L.z + esp, 0.)), tubo = clamp(m2 / esp, 0., 1.);   // volume: miolo claro, beirada marcada
    c = mix(c, vec3(1.), linha * ((1. - tubo) * (1. - tubo) * mix(.5, .3, E) + pulso * .3));
    c = mix(c, cor, linha * smoothstep(.55, 1., tubo) * .45);
  }
  return c;
}
void main() {
  vec2 p = vec2(gl_FragCoord.x, R.y * D - gl_FragCoord.y) / D - R * .5;
  float d = vidro(p);
  vec3 c;
  if (d > 1.) {
    float s = vidro(p - vec2(0., 13.));
    c = fundo(p);
    c = mix(c, mix(vec3(.30,.13,.55), vec3(.02,.0,.05), E), exp(-max(s, 0.) / 15.) * mix(.2, .5, E));
  } else {
    vec2 n = normalize(vec2(vidro(p + vec2(1., 0.)) - d, vidro(p + vec2(0., 1.)) - d) + 1e-5);
    float b = clamp(1. + d / 30., 0., 1.), dobra = b * b * b;      // a borda grossa do vidro é onde ele mais entorta
    vec2 o = -n * dobra * 46.;
    c = vec3(fundo(p + o).r, fundo(p + o * 1.1).g, fundo(p + o * 1.2).b);
    float tinta = 0., peso = 1e-4;
    for (int i = 0; i < ${N}; i++) { float w = exp(-max(hex(p - P[i].xy, P[i].z), -40.) / 14.); tinta += w * P[i].w; peso += w; }
    tinta /= peso;
    vec3 cor = tinta > 0. ? ROXO : LARANJA;
    c = mix(c, mix(vec3(1.), vec3(.78,.70,1.), E), mix(.34, .07, E));
    c = mix(c, cor, abs(tinta) * mix(.2, .3, E) * (.55 + .6 * dobra));
    vec2 luz = normalize(MR > 2. ? mix(vec2(-.5, -.86), (M - p) / 160., .7) : vec2(-.5, -.86));
    float f = dot(n, luz), fio = smoothstep(-2.6, -.9, d), brilho = pow(max(f, 0.), 2.5) + .55 * pow(max(-f, 0.), 4.);
    c += vec3(1.) * fio * (brilho * .85 + mix(.3, .14, E));
    c += vec3(1.) * dobra * max(f, 0.) * mix(.26, .15, E);
    c -= vec3(.10,.13,.05) * dobra * max(-f, 0.) * mix(.9, .3, E);
    c = mix(c, fundo(p), smoothstep(-.4, 1., d));
  }
  gl_FragColor = vec4(c, 1.);
}`;

  const tela = document.createElement("canvas");
  tela.className = "pn-podio-cena";
  tela.setAttribute("aria-hidden", "true");
  const gl = tela.getContext("webgl", { alpha: false, antialias: false, powerPreference: "low-power", failIfMajorPerformanceCaveat: true });
  if (!gl) return;
  const u = {};
  function preparar() {
    const pr = gl.createProgram();
    for (const [t, src] of [[gl.VERTEX_SHADER, VERT], [gl.FRAGMENT_SHADER, FRAG]]) {
      const s = gl.createShader(t);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      gl.attachShader(pr, s);
    }
    gl.linkProgram(pr);
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) { if (window.console) console.warn("pódio:", gl.getProgramInfoLog(pr)); return false; }
    gl.useProgram(pr);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const a = gl.getAttribLocation(pr, "a");
    gl.enableVertexAttribArray(a);
    gl.vertexAttribPointer(a, 2, gl.FLOAT, false, 0, 0);
    for (const n of ["R", "M", "D", "T", "E", "A", "MR", "P", "V", "F", "W", "L"]) u[n] = gl.getUniformLocation(pr, n);
    gl.uniform2fv(u.V, new Float32Array(LOGO.flat().map((v, i) => i % 2 ? v - 232 : v - 220)));
    return true;
  }
  if (!preparar()) return;

  let bloco = null, w = 0, h = 0, qual = Math.min(window.devicePixelRatio || 1, 1.5), visivel = false, quadro = 0, antes = 0, t = 0, parou = calmo;
  let abre = calmo ? 1 : 0, escuro = raiz.classList.contains("dark") ? 1 : 0, lentos = 0, feitos = 0;
  const mouse = { x: 0, y: 0, ax: 0, ay: 0, r: 0, alvo: 0 }, foco = [0, 0, 0], ondas = [[0, 0, -1], [0, 0, -1], [0, 0, -1]];
  const placas = PLACAS.map(() => ({ x: 0, y: 0, vx: 0, vy: 0, r: 0 })), dados = new Float32Array(N * 4);
  let vez = 0, lugar = 0;
  const escala = () => Math.max(.46, Math.min(1.2, w / 1120));
  const casa = i => { const [sx, sy, dx, dy] = PLACAS[i], k = escala(); return [sx * (w / 2 - dx * k), sy * (h / 2 - dy * k)]; };

  function medir() {
    if (!bloco) return;
    const nw = bloco.clientWidth, nh = Math.max(bloco.clientHeight, bloco.scrollHeight);
    if (!nw || !nh) return;
    const novo = !w;
    w = nw; h = nh;
    tela.style.height = `${h}px`;
    tela.width = Math.round(w * qual); tela.height = Math.round(h * qual);
    if (novo) placas.forEach((p, i) => { const [x, y] = casa(i); p.x = calmo ? x : x * 1.35; p.y = calmo ? y : y * 1.35; p.r = calmo ? PLACAS[i][4] * escala() : 0; });
    if (parou) desenhar();
  }
  function onda(x, y) { ondas[vez] = [x, y, 0]; vez = (vez + 1) % 3; }

  function mover(dt) {
    const k = escala(), s = Math.min(dt, .05);
    t += dt;
    abre = Math.min(1, abre + dt / 1.9);
    escuro += ((raiz.classList.contains("dark") ? 1 : 0) - escuro) * Math.min(1, dt * 5);
    mouse.x += (mouse.ax - mouse.x) * Math.min(1, dt * 9); mouse.y += (mouse.ay - mouse.y) * Math.min(1, dt * 9);
    mouse.r += (mouse.alvo * 40 * k - mouse.r) * Math.min(1, dt * 6);
    for (let i = 0; i < 3; i++) foco[i] += ((lugar === i + 1 ? 1 : 0) - foco[i]) * Math.min(1, dt * 7);
    ondas.forEach(o => { if (o[2] >= 0 && (o[2] += dt / 1.25) > 1) o[2] = -1; });
    placas.forEach((p, i) => {
      const [, , , , r, , fundo] = PLACAS[i], [cx, cy] = casa(i), par = mouse.alvo * fundo * 14;
      const ax = cx + Math.sin(t * .5 + i * 1.7) * 7 * k - mouse.x / (w / 2) * par, ay = cy + Math.cos(t * .42 + i * 2.3) * 8 * k - mouse.y / (h / 2) * par;
      let fx = (ax - p.x) * 26, fy = (ay - p.y) * 26;
      if (mouse.r > 4) {   // a lente empurra de leve quem está perto; encostou, o vidro se junta
        const dx = p.x - mouse.x, dy = p.y - mouse.y, d = Math.hypot(dx, dy) || 1, f = Math.max(0, 1 - d / (r * k + 120)) * 900;
        fx += dx / d * f; fy += dy / d * f;
      }
      ondas.forEach(o => {
        if (o[2] < 0) return;
        const dx = p.x - o[0], dy = p.y - o[1], d = Math.hypot(dx, dy) || 1, f = Math.exp(-Math.pow((d - o[2] * 620) / 70, 2)) * (1 - o[2]) * 2600;
        fx += dx / d * f; fy += dy / d * f;
      });
      p.vx = (p.vx + fx * s) * Math.exp(-s * 5.5); p.vy = (p.vy + fy * s) * Math.exp(-s * 5.5);
      p.x += p.vx * s; p.y += p.vy * s;
      const quando = Math.max(0, Math.min(1, (abre * 1.9 - i * .07) / .9));
      p.r = r * k * (1 - Math.pow(1 - quando, 3));
    });
  }
  function desenhar() {
    placas.forEach((p, i) => dados.set([p.x, p.y, p.r, PLACAS[i][5]], i * 4));
    gl.viewport(0, 0, tela.width, tela.height);
    gl.uniform2f(u.R, w, h); gl.uniform1f(u.D, tela.height / h); gl.uniform1f(u.T, t); gl.uniform1f(u.E, escuro);
    gl.uniform1f(u.A, 1 - Math.pow(1 - abre, 2)); gl.uniform2f(u.M, mouse.x, mouse.y); gl.uniform1f(u.MR, mouse.r);
    gl.uniform4fv(u.P, dados); gl.uniform3fv(u.F, foco); gl.uniform3fv(u.W, ondas.flat());
    gl.uniform3f(u.L, 0, h * .02, Math.min(h * .92 / 464, w * .8 / 440));
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    tela.classList.add("pronta");
  }
  function passo(agora) {
    quadro = 0;
    if (!visivel || document.hidden || parou) { antes = 0; return; }
    quadro = requestAnimationFrame(passo);
    const dt = antes ? (agora - antes) / 1000 : 1 / 60;
    if (antes && dt < .021) return;   // uns 40 quadros por segundo bastam
    antes = agora;
    if (dt < .5) {   // computador lento: menos pontos; se ainda assim pesar, fica parado
      feitos++; lentos += dt > .045;
      if (feitos === 60) {
        if (lentos > 25) { if (qual > .75) { qual = .7; w && medir(); } else parou = true; }
        feitos = lentos = 0;
      }
    }
    mover(Math.min(dt, .1));
    if (parou) { abre = 1; mouse.r = 0; }
    desenhar();
  }
  const rodar = () => { if (!quadro && visivel && !parou) { antes = 0; quadro = requestAnimationFrame(passo); } };

  // ── no bloco: ponteiro, toque, clique e qual lugar está em foco ───
  const ro = window.ResizeObserver ? new ResizeObserver(medir) : null;
  const io = window.IntersectionObserver ? new IntersectionObserver(es => { visivel = es[es.length - 1].isIntersecting; rodar(); }) : null;
  const ponto = e => { const r = bloco.getBoundingClientRect(); return [e.clientX - r.left - w / 2, e.clientY - r.top + bloco.scrollTop - h / 2]; };
  function acender(e) {
    const d = e.target.closest && e.target.closest(".pn-degrau"), m = d && /\bp([123])\b/.exec(d.className);
    lugar = m ? Number(m[1]) : 0;
    bloco.querySelectorAll(".pn-degrau").forEach(x => { if (x !== d) { x.style.removeProperty("--gx"); x.style.removeProperty("--gy"); } });
    if (d && e.pointerType === "mouse" && !calmo) {
      const r = d.getBoundingClientRect();
      d.style.setProperty("--gx", ((e.clientX - r.left) / r.width - .5).toFixed(3)); d.style.setProperty("--gy", ((e.clientY - r.top) / r.height - .5).toFixed(3));
    }
  }
  function sair() { mouse.alvo = 0; lugar = 0; bloco && bloco.querySelectorAll(".pn-degrau").forEach(x => { x.style.removeProperty("--gx"); x.style.removeProperty("--gy"); }); }
  function ligar() {
    const novo = document.querySelector("#pnConteudo .pn-podio");
    if (!novo || novo === bloco) return;
    if (bloco) { ro && ro.unobserve(bloco); io && io.unobserve(bloco); }
    bloco = novo;
    bloco.prepend(tela);
    bloco.classList.add("tem-cena");
    bloco.addEventListener("pointermove", e => {
      const [x, y] = ponto(e);
      if (!mouse.alvo) { mouse.x = x; mouse.y = y; }
      mouse.ax = x; mouse.ay = y; mouse.alvo = 1;
      acender(e);
    }, { passive: true });
    bloco.addEventListener("pointerdown", e => { if (!e.target.closest(".pn-foco")) { onda(...ponto(e)); acender(e); } }, { passive: true });
    bloco.addEventListener("pointerup", e => { if (e.pointerType !== "mouse") sair(); });
    bloco.addEventListener("pointercancel", sair);
    bloco.addEventListener("pointerleave", sair);
    medir();
    ro && ro.observe(bloco);
    if (io) io.observe(bloco); else { visivel = true; rodar(); }
  }
  tela.addEventListener("webglcontextlost", e => { e.preventDefault(); tela.classList.remove("pronta"); parou = true; });
  tela.addEventListener("webglcontextrestored", () => { parou = calmo; if (preparar()) { medir(); rodar(); } });
  document.addEventListener("visibilitychange", rodar);
  new MutationObserver(() => { if (parou && w) { escuro = raiz.classList.contains("dark") ? 1 : 0; desenhar(); } }).observe(raiz, { attributes: true, attributeFilter: ["class"] });
  // a página se atualiza sozinha e troca o miolo: a mesma cena passa para o pódio novo, sem recomeçar
  new MutationObserver(() => { if (!tela.isConnected) ligar(); }).observe(app, { childList: true, subtree: true });
  ligar();
})();
