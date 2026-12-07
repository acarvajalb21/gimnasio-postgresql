// PULSAR Fitness Lab: interfaz web sobre la API del gimnasio (dirección visual «Disco»).
// Sin frameworks ni dependencias: módulos ES, fetch y SVG. Todos los permisos y reglas
// los aplica PostgreSQL; la interfaz solo refleja lo que la base permite o rechaza.

const ZONA = "America/Bogota";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const reducido = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// ------------------------------------------------------------------ formato
const fmtCOP = new Intl.NumberFormat("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const fmtNum = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 1 });
const fmtNum2 = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 2 });
const fmtHora = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const fmtFecha = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, weekday: "short", day: "numeric", month: "short" });
const fmtFechaLarga = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, weekday: "long", day: "numeric", month: "long" });
const fmtDiaSemana = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, weekday: "long", day: "numeric" });
const fmtDiaCorto = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, weekday: "short", day: "numeric" });
const fmtMesDe = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, day: "numeric", month: "long" });
const fmtDiaISO = new Intl.DateTimeFormat("en-CA", { timeZone: ZONA, year: "numeric", month: "2-digit", day: "2-digit" });
const cop = (v) => fmtCOP.format(Number(v || 0));
const hora = (iso) => fmtHora.format(new Date(iso));
const fecha = (iso) => fmtFecha.format(new Date(iso));
const diaDe = (iso) => fmtDiaISO.format(new Date(iso));
const hoy = () => fmtDiaISO.format(new Date());
const deDia = (d) => new Date(d + "T12:00:00-05:00");
const fechaCorta = (d) => fmtFecha.format(deDia(d));
const fechaLarga = (d) => fmtFechaLarga.format(deDia(d)).replace(",", "");
const sinPunto = (s) => s.replace(/\./g, "");
function sumarDias(diaISO, n) {
  const d = new Date(diaISO + "T12:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
const diasEntre = (a, b) => Math.round((Date.parse(b + "T12:00:00Z") - Date.parse(a + "T12:00:00Z")) / 864e5);
const iniciales = (t) => String(t || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("");
const yaInicio = (iso) => new Date(iso) <= new Date();
const yaTermino = (iso) => new Date(iso) <= new Date();
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
const horaDec = (iso) => { const [h, m] = hora(iso).split(":").map(Number); return h + m / 60; };

// ------------------------------------------------------------------ estado
const estado = {
  token: sessionStorage.getItem("pulsar_token"),
  usuario: JSON.parse(sessionStorage.getItem("pulsar_usuario") || "null"),
  vista: null,
  actividades: null,
  dia: null,
  filtros: { sede: "", actividad: "", conCupo: false },
  socioSel: null,
  silencioso: false,
};

const ROL_PG = { admin: "gym_admin", recepcion: "gym_recepcion", cliente: "gym_cliente" };
const ROL_TXT = { admin: "Administrador", recepcion: "Recepción", cliente: "Cliente" };

// ------------------------------------------------------------------ API + consola
class ApiError extends Error {
  constructor(status, codigo, detalle) { super(detalle || "Error"); this.status = status; this.codigo = codigo; this.detalle = detalle; }
}

// Qué objeto de PostgreSQL atiende cada operación (para la consola didáctica).
const OBJETOS = [
  ["POST", /^\/auth\/login/, "fn_autenticar()"],
  ["POST", /^\/auth\/registro/, "CALL sp_registrar_cliente() → sp_crear_usuario()"],
  ["GET", /^\/clases/, "vw_ocupacion_clases"],
  ["POST", /^\/clases\/\d+\/cancelar/, "CALL sp_cancelar_clase()"],
  ["POST", /^\/clases$/, "INSERT clases · trg_clases_validar_recursos"],
  ["PATCH", /^\/clases\//, "UPDATE clases · trg_clases_validar_cupo"],
  ["POST", /^\/reservas/, "CALL sp_reservar_clase() · trg_reservas_validar"],
  ["PATCH", /^\/reservas/, "UPDATE reservas · trg_reservas_validar · RLS"],
  ["GET", /^\/reservas/, "reservas (RLS)"],
  ["POST", /^\/membresias\/\d+\/cancelar/, "CALL sp_cancelar_membresia()"],
  ["POST", /^\/membresias/, "CALL sp_vender_membresia() · trg_membresias_condiciones"],
  ["GET", /estado-cuenta/, "vw_membresias_estado (RLS)"],
  ["GET", /^\/pagos/, "pagos (RLS)"],
  ["POST", /^\/usuarios/, "CALL sp_crear_usuario()"],
  ["GET", /^\/usuarios/, "usuarios (GRANT por columna)"],
  ["PATCH", /^\/usuarios/, "UPDATE usuarios (activo)"],
  ["PATCH", /^\/planes/, "UPDATE planes (solo gym_admin)"],
  ["GET", /^\/socios/, "socios (RLS)"],
  ["POST", /^\/socios/, "INSERT socios"],
  ["GET", /^\/(planes|sedes|actividades|instructores)/, "catálogo"],
];
const objetoBD = (m, p) => (OBJETOS.find(([mm, re]) => mm === m && re.test(p)) || [, , "—"])[2];
let operaciones = 0;

const horaConsola = () => new Date().toLocaleTimeString("es-CO", { hour12: false, timeZone: ZONA });
function agregarConsola(html, resumen, clase = "") {
  const lista = $("#consola-lista");
  const li = document.createElement("li");
  if (clase) li.className = clase;
  li.innerHTML = html;
  lista.prepend(li);
  while (lista.children.length > 60) lista.lastChild.remove();
  operaciones++;
  $("#consola-cuenta").textContent = plural(operaciones, "operación", "operaciones");
  $("#consola-ultima").textContent = resumen;
}
function registrarConsola({ metodo, ruta, status, ms, codigo, detalle }) {
  const ok = status < 400;
  const rol = estado.usuario ? `SET ROLE ${ROL_PG[estado.usuario.rol]}` : "gym_api (sin rol)";
  const r = ruta.split("?")[0], obj = objetoBD(metodo, ruta), t = horaConsola();
  agregarConsola(`
    <span class="h">${esc(t)}</span>
    <span class="m">${esc(metodo)}</span>
    <span class="s ${ok ? "ok" : "err"}">${esc(status)}</span>
    <span>${esc(r)}</span>
    <span class="obj">${esc(obj)}</span>
    <span class="rolpg">${esc(rol)} · ${Math.round(ms)} ms</span>
    ${ok ? "" : `<span class="det">${esc(codigo || "")} ${esc(detalle || "")}</span>`}`,
  `${t}  ${metodo} ${r} ${status}  ${obj}  ${rol}  ${Math.round(ms)} ms`);
}
function registrarNotify(c) {
  const t = horaConsola();
  const destino = `LISTEN → /eventos${c.id_clase ? ` · clase ${c.id_clase}` : ""}`;
  agregarConsola(`
    <span class="h">${esc(t)}</span>
    <span class="m">NOTIFY</span>
    <span class="s ok">ok</span>
    <span>${esc(c.tabla)} · ${esc(c.op)}</span>
    <span class="obj">trg_${esc(c.tabla)}_notificar → pg_notify('gym_cambios')</span>
    <span class="rolpg">${esc(destino)}</span>`,
  `${t}  NOTIFY ${c.tabla} ${c.op}  trg_${c.tabla}_notificar → pg_notify('gym_cambios')  ${destino}`, "notify");
}

async function api(metodo, ruta, cuerpo) {
  const t0 = performance.now();
  const headers = {};
  if (estado.token) headers.Authorization = `Bearer ${estado.token}`;
  if (cuerpo !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(ruta, { method: metodo, headers, body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo) });
  } catch {
    registrarConsola({ metodo, ruta, status: 0, ms: performance.now() - t0, codigo: "RED", detalle: "Sin conexión con la API" });
    throw new ApiError(0, "RED", "No hay conexión con la API.");
  }
  const datos = res.status === 204 ? null : await res.json().catch(() => null);
  const detalle = datos && typeof datos.detalle === "string" ? datos.detalle : datos?.detalle ? JSON.stringify(datos.detalle).slice(0, 160) : undefined;
  registrarConsola({ metodo, ruta, status: res.status, ms: performance.now() - t0, codigo: datos?.error, detalle });
  if (res.status === 401 && estado.token && !ruta.startsWith("/auth/")) {
    cerrarSesion("Tu sesión expiró. Vuelve a iniciar sesión.");
  }
  if (!res.ok) throw new ApiError(res.status, datos?.error, detalle);
  // La acción propia ya recarga la vista: se ignora el eco NOTIFY que llega justo después.
  if (metodo !== "GET") vivo.propioHasta = Date.now() + 1500;
  return datos;
}

// ------------------------------------------------------------------ avisos
const TITULOS_ERROR = {
  GY001: "Clase llena", GY002: "Sin membresía vigente", GY003: "No se puede en este momento",
  GY004: "Cruce de horario", GY005: "No existe", GY006: "Registro inactivo", GY007: "Condiciones congeladas",
  GY008: "Solo puedes operar sobre ti", "42501": "Permiso denegado por PostgreSQL", "23505": "Registro duplicado",
  "23P01": "Fechas u horarios solapados", "23503": "Tiene historial asociado", "23514": "Dato no válido",
};
const SVG_OK = '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8"/><path d="M6.2 10.3l2.6 2.5 5-5.3"/></svg>';
const SVG_ERR = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.5l8 14.5H2z"/><path d="M10 8v4M10 14.6v.1"/></svg>';
function avisar(tipo, titulo, texto, codigo) {
  const caja = document.createElement("div");
  caja.className = `aviso ${tipo}`;
  caja.setAttribute("role", tipo === "ok" ? "status" : "alert");
  caja.innerHTML = `<span class="icono">${tipo === "ok" ? SVG_OK : SVG_ERR}</span>
    <div><strong>${esc(titulo)}</strong><p>${esc(texto || "")}${codigo ? ` <code>${esc(codigo)}</code>` : ""}</p></div>`;
  $("#avisos").append(caja);
  setTimeout(() => { caja.classList.add("salir"); setTimeout(() => caja.remove(), 300); }, tipo === "ok" ? 3800 : 6500);
}
function avisarError(e) {
  if (e instanceof ApiError) avisar("error", TITULOS_ERROR[e.codigo] || `Error ${e.status}`, e.detalle, e.codigo);
  else { console.error(e); avisar("error", "Algo salió mal", e.message); }
}

// Ejecuta una acción con el botón en estado "cargando".
async function conBoton(boton, fn) {
  const html = boton.innerHTML;
  boton.disabled = true;
  boton.setAttribute("aria-busy", "true");
  boton.innerHTML = `<span class="giro" aria-hidden="true"></span><span class="sr">Procesando…</span>`;
  try { return await fn(); }
  catch (e) { avisarError(e); }
  finally { if (boton.isConnected) { boton.disabled = false; boton.removeAttribute("aria-busy"); boton.innerHTML = html; } }
}

// ------------------------------------------------------------------ modal
function abrirModal(titulo, html, alMontar, { ancha = false } = {}) {
  const modal = $("#modal");
  const previo = document.activeElement;
  $("#modal-titulo").textContent = titulo;
  $("#modal-cuerpo").innerHTML = html;
  $(".modal-caja", modal).classList.toggle("ancha", ancha);
  modal.hidden = false;
  let abierto = true;
  const cerrar = ({ devolverFoco = true } = {}) => {
    if (!abierto) return;
    abierto = false;
    modal.hidden = true; $("#modal-cuerpo").innerHTML = ""; document.removeEventListener("keydown", tecla);
    if (devolverFoco) (previo?.isConnected ? previo : $("#titulo-vista"))?.focus();
    if (vivo.pendiente) setTimeout(refrescoSilencioso, 400);   // cambios que llegaron con el modal abierto
  };
  const tecla = (ev) => {
    if (ev.key === "Escape") cerrar();
    else if (ev.key === "Tab") {   // el foco no sale del diálogo
      const f = $$('button:not([disabled]), input:not([disabled]), select, [href], [tabindex]:not([tabindex="-1"])', $(".modal-caja", modal)).filter((x) => x.offsetParent);
      if (!f.length) return;
      if (ev.shiftKey && document.activeElement === f[0]) { ev.preventDefault(); f[f.length - 1].focus(); }
      else if (!ev.shiftKey && document.activeElement === f[f.length - 1]) { ev.preventDefault(); f[0].focus(); }
    }
  };
  document.addEventListener("keydown", tecla);
  $("#modal-cerrar").onclick = () => cerrar();
  modal.onclick = (ev) => { if (ev.target === modal) cerrar(); };
  alMontar?.($("#modal-cuerpo"), cerrar);
  setTimeout(() => ($("#modal-cuerpo input, #modal-cuerpo select, #modal-cuerpo button") || $("#modal-cerrar"))?.focus(), 30);
  return cerrar;
}

// ------------------------------------------------------------------ actividades: código de colores de los discos
const norm = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
const ACT_CLASE = { funcional: "c-funcional", spinning: "c-spinning", pilates: "c-pilates", zumba: "c-zumba", yoga: "c-yoga" };
const ACT_VAR = { funcional: "var(--rojo)", spinning: "var(--azul)", pilates: "var(--amarillo)", zumba: "var(--verde)", yoga: "var(--blanco)" };
const claseAct = (n) => ACT_CLASE[norm(n)] || "c-otra";
const colorAct = (n) => ACT_VAR[norm(n)] || "var(--act-otra)";
const esYoga = (n) => norm(n) === "yoga";   // el blanco de Yoga se dibuja hueco para no confundirse con las marcas del disco
const chipAct = (n) => `<span class="act ${claseAct(n)}">${esc(n)}</span>`;
const sinSede = (s) => String(s || "").replace(/^Sede\s+/i, "");

async function cargarActividades() {
  if (!estado.actividades) {
    const acts = await api("GET", "/actividades?limit=100");
    estado.actividades = acts.sort((a, b) => a.id_actividad - b.id_actividad).map((a) => a.nombre);
  }
  return estado.actividades;
}

// ------------------------------------------------------------------ estados (sistema propio, siempre con texto)
const ESTADOS = {
  vigente: ["est-ok", "Vigente"], por_vencer: ["est-atencion", "Por vencer"], vencida: ["est-neutro", "Vencida"],
  futura: ["est-info", "Futura"], cancelada: ["est-neutro", "Cancelada"], confirmada: ["est-info", "Confirmada"],
  asistio: ["est-ok", "Asistió"], no_asistio: ["est-neutro", "No asistió"], programada: ["est-ok", "Programada"],
  activo: ["est-ok", "Activo"], inactivo: ["est-neutro", "Inactivo"],
};
const insignia = (k) => { const [c, t] = ESTADOS[k] || ["est-neutro", k]; return `<span class="est ${c}">${esc(t)}</span>`; };
const SVG_CANDADO = '<svg viewBox="0 0 12 12" aria-hidden="true"><rect x="2" y="5.2" width="8" height="5.6" rx="1.2"/><path d="M4 5.2V3.8a2 2 0 0 1 4 0v1.4"/></svg>';
const congeladoTag = `<span class="precio-congelado" title="Precio congelado por trg_membresias_condiciones">${SVG_CANDADO}congelado</span>`;

// ------------------------------------------------------------------ el disco (objeto de marca y lector del plan)
let discoN = 0;
const polar = (r, a) => [200 + r * Math.cos((a - 90) * Math.PI / 180), 200 + r * Math.sin((a - 90) * Math.PI / 180)];
function arco(r1, r2, a1, a2) {
  const [x1, y1] = polar(r2, a1), [x2, y2] = polar(r2, a2), [x3, y3] = polar(r1, a2), [x4, y4] = polar(r1, a1);
  const g = a2 - a1 > 180 ? 1 : 0;
  const f = (n) => n.toFixed(2);
  return `M${f(x1)} ${f(y1)}A${r2} ${r2} 0 ${g} 1 ${f(x2)} ${f(y2)}L${f(x3)} ${f(y3)}A${r1} ${r1} 0 ${g} 0 ${f(x4)} ${f(y4)}Z`;
}
// Modos: "marca" (anillo con los cinco colores de actividad y relieve) y "plan" (una marca por día o semana).
function discoHTML({ modo = "plan", total = 30, usados = 0, entrenos = {}, lectura = "", clase = "", etiqueta = "" } = {}) {
  const id = "dk" + (++discoN);
  let anillo = "";
  if (modo === "marca") {
    ["var(--rojo)", "var(--azul)", "var(--amarillo)", "var(--verde)", "var(--blanco)"].forEach((c, i) => {
      const a1 = i * 72 + 2;
      anillo += `<path class="seg" style="--i:${i};fill:${c}" d="${arco(171, 180, a1, a1 + 68)}"/>`;
    });
  } else {
    const n = Math.max(total, 1), hueco = n > 40 ? 1 : n > 20 ? 2.1 : 3;
    for (let d = 0; d < n; d++) {
      const a1 = d * (360 / n) + hueco, a2 = (d + 1) * (360 / n) - hueco;
      anillo += `<path class="seg ${d < usados ? "usado" : "resta"}" style="--i:${d}" d="${arco(158, 182, a1, a2)}"/>`;
      const act = entrenos[d];
      if (act) {
        const [cx, cy] = polar(146, (a1 + a2) / 2);
        anillo += esYoga(act)
          ? `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="3.6" style="fill:none;stroke:var(--blanco);stroke-width:2"/>`
          : `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4.4" style="fill:${colorAct(act)}"/>`;
      }
    }
  }
  return `<div class="disco ${clase}" data-modo="${modo}" style="--u:${usados}"${etiqueta ? ` role="img" aria-label="${esc(etiqueta)}"` : ""}>
    <svg viewBox="0 0 400 400" aria-hidden="true">
      <defs>
        <radialGradient id="${id}g" cx="36%" cy="30%" r="80%"><stop offset="0" stop-color="#34363b"/><stop offset=".45" stop-color="#1d1f22"/><stop offset="1" stop-color="#0c0d0f"/></radialGradient>
        <linearGradient id="${id}l" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".22"/><stop offset=".5" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".5"/></linearGradient>
        <filter id="${id}r" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency="1.4" numOctaves="2" result="t"/><feColorMatrix in="t" values="0 0 0 0 1 0 0 0 0 1 0 0 0 0 1 0 0 0 .09 0"/><feComposite in2="SourceGraphic" operator="in"/></filter>
        <path id="${id}ta" d="M 60 200 A 140 140 0 0 1 340 200"/>
        <path id="${id}tb" d="M 44 200 A 156 156 0 0 0 356 200"/>
      </defs>
      <circle cx="200" cy="200" r="199" fill="url(#${id}g)"/>
      <circle cx="200" cy="200" r="199" fill="#000" filter="url(#${id}r)"/>
      <circle cx="200" cy="200" r="196" fill="none" stroke="url(#${id}l)" stroke-width="3"/>
      <circle cx="200" cy="200" r="188" fill="none" stroke="#000" stroke-opacity=".5" stroke-width="2"/>
      <circle cx="200" cy="200" r="186.5" fill="none" stroke="#fff" stroke-opacity=".05" stroke-width="1"/>
      <g class="anillo">${anillo}</g>
      ${modo === "marca" ? `
      <g font-family="Archivo, sans-serif" font-weight="800" style="font-stretch:125%">
        <text font-size="17" letter-spacing="6" fill="#000" fill-opacity=".55" dy="1.2"><textPath href="#${id}ta" startOffset="50%" text-anchor="middle">PULSAR FITNESS LAB</textPath></text>
        <text font-size="17" letter-spacing="6" fill="#3a3d42"><textPath href="#${id}ta" startOffset="50%" text-anchor="middle">PULSAR FITNESS LAB</textPath></text>
        <text font-size="13" letter-spacing="5" fill="#000" fill-opacity=".55" dy="1.2"><textPath href="#${id}tb" startOffset="50%" text-anchor="middle">BOGOTÁ · MEDELLÍN</textPath></text>
        <text font-size="13" letter-spacing="5" fill="#3a3d42"><textPath href="#${id}tb" startOffset="50%" text-anchor="middle">BOGOTÁ · MEDELLÍN</textPath></text>
      </g>` : ""}
      <circle cx="200" cy="200" r="${modo === "marca" ? 92 : 112}" fill="none" stroke="#000" stroke-opacity=".55" stroke-width="5"/>
    </svg>
    <div class="acero" style="--d:${modo === "marca" ? 44 : 54}%"><i></i></div>${lectura}</div>`;
}
// Centra el relieve midiendo el texto: Chrome ancla "middle" sin contar el espaciado entre letras.
function centrarRelieve(raiz = document) {
  $$(".disco[data-modo='marca'] textPath", raiz).forEach((tp) => {
    const t = tp.parentNode, ruta = document.getElementById(tp.getAttribute("href").slice(1));
    tp.removeAttribute("text-anchor"); t.setAttribute("text-anchor", "start");
    const ls = Number(t.getAttribute("letter-spacing") || 0);
    const largo = t.getComputedTextLength(), total = ruta.getTotalLength();
    tp.setAttribute("startOffset", Math.max(0, (total - (largo - ls)) / 2).toFixed(1));
  });
}
const lecturaHTML = (n, txt) => `<div class="lectura" aria-hidden="true"><span class="num" data-cuenta="${n}">${n}</span><small>${esc(txt)}</small></div>`;

// Datos del disco del plan: una marca por día (hasta 45 días) o por semana.
function discoPlan(m, asistidas = []) {
  const porSemana = m.duracion_dias > 45;
  const unidad = porSemana ? 7 : 1;
  const total = Math.ceil(m.duracion_dias / unidad);
  const transcurridos = Math.max(0, m.duracion_dias - m.dias_restantes);
  const usados = Math.min(total, Math.floor(transcurridos / unidad));
  const entrenos = {};
  const enPlan = asistidas.filter((r) => { const d = diaDe(r.inicio); return d >= m.fecha_inicio && d <= m.fecha_fin; })
    .sort((a, b) => a.inicio.localeCompare(b.inicio));
  enPlan.forEach((r) => { const i = Math.floor(diasEntre(m.fecha_inicio, diaDe(r.inicio)) / unidad); if (i >= 0 && i < total) entrenos[i] ??= r.actividad; });
  return { total, usados, entrenos, porSemana, transcurridos, enPlan };
}

// La cifra del disco cuenta hasta su valor (momento firma). Con movimiento reducido o en un refresco en vivo, valor final.
function animarCifras(raiz = document) {
  $$("[data-cuenta]", raiz).forEach((el) => {
    const fin = Number(el.dataset.cuenta);
    if (estado.silencioso || reducido() || !(fin > 0)) { el.textContent = fin; return; }
    const t0 = performance.now(), dur = Math.min(1200, 300 + fin * 45);
    el.textContent = "0";
    const paso = (t) => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = Math.round(fin * e);
      if (k < 1 && el.isConnected) requestAnimationFrame(paso);
    };
    requestAnimationFrame(paso);
  });
  if (!estado.silencioso && !reducido()) $$(".disco[data-modo='plan']", raiz).forEach((d) => d.classList.add("enciende"));
}

// ------------------------------------------------------------------ cambios en vivo (NOTIFY): transición en la ocupación afectada
function capturarVivos() { return Object.fromEntries($$("#vista [data-vivo]").map((e) => [e.dataset.vivo, e.dataset.valor])); }
function marcarCambios(antes) {
  $$("#vista [data-vivo]").forEach((e) => {
    const prev = antes[e.dataset.vivo];
    if (prev === undefined || prev === e.dataset.valor) return;
    e.classList.add("cambio");
    const d = Number(e.dataset.valor) - Number(prev);
    if (!Number.isFinite(d) || d === 0 || e.dataset.delta === "no") return;
    const txt = e.dataset.formato === "cop" ? cop(Math.abs(d)) : e.dataset.formato === "pct" ? `${fmtNum.format(Math.abs(d))} pt` : fmtNum.format(Math.abs(d));
    const destino = $(".valor-vivo", e) || e;
    destino.insertAdjacentHTML("beforeend", `<span class="delta">${d > 0 ? "+" : "−"}${esc(txt)}</span>`);
  });
}

// ------------------------------------------------------------------ piezas: cupo, filas de clase, sala
function cupoHTML(c, tuyo = false) {
  const n = c.cupo_maximo, r = c.reservas_activas;
  const etq = `${r} de ${n} cupos ocupados${tuyo ? ", uno es el tuyo" : ""}`;
  const marcas = n <= 20
    ? `<span class="cupo" role="img" aria-label="${etq}">${Array.from({ length: n }, (_, i) => `<i class="${i < r ? (tuyo && i === 0 ? "on tuyo" : "on") : ""}"></i>`).join("")}</span>`
    : `<span class="cupo-barra" role="img" aria-label="${etq}"><i style="width:${n ? (100 * r) / n : 0}%"></i></span>`;
  return `<div class="fc-cupo ${claseAct(c.actividad)}" data-vivo="c${c.id_clase}" data-valor="${r}">${marcas}<span class="oc num valor-vivo">${r}/${n}</span></div>`;
}

function estadoCupo(c, idReserva) {
  const n = c.cupos_disponibles;
  if (c.estado === "cancelada") return insignia("cancelada");
  if (idReserva) return `<span class="est est-ok">Reservada</span>`;
  if (yaTermino(c.fin)) return `<span class="quedan neutro">Terminó</span>`;
  if (yaInicio(c.inicio)) return `<span class="quedan neutro">En curso</span>`;
  if (n <= 0) return `<span class="quedan atencion">Llena</span>`;
  if (n <= 2) return `<span class="quedan atencion">${n === 1 ? "Queda 1 cupo" : `Quedan ${n} cupos`}</span>`;
  return `<span class="quedan">${n} libres</span>`;
}

const BTN_SALA = (id) => `<button class="btn mini fantasma" data-sala="${id}" title="Ver la sala">Ver la sala</button>`;
function accionesClase(c, idReserva) {
  const pasada = yaInicio(c.inicio), cancelada = c.estado === "cancelada";
  const rol = estado.usuario.rol;
  if (cancelada) return "";
  let a = BTN_SALA(c.id_clase);
  if (rol === "cliente") {
    if (idReserva) a += pasada ? "" : `<button class="btn mini quitar" data-cancelar="${idReserva}">Cancelar</button>`;
    else a += `<button class="btn mini primario" data-reservar="${c.id_clase}" ${pasada ? "disabled" : ""}>Reservar</button>`;
  } else if (!pasada) {
    a += `<button class="btn mini" data-reservar="${c.id_clase}">Reservar para…</button>`;
    if (rol === "admin") a += `<button class="btn mini quitar" data-cancelar-clase="${c.id_clase}">Cancelar clase</button>`;
  }
  return a;
}

function filaClase(c, { idReserva = null, etiqueta = null, detalle = null } = {}) {
  const pasada = yaInicio(c.inicio), cancelada = c.estado === "cancelada";
  const bajo = etiqueta ?? `a ${hora(c.fin)}`;
  const det = detalle ?? `${c.instructor} · ${sinSede(c.sede)}, ${c.ciudad}`;
  return `<li class="fila-clase ${pasada ? "paso" : ""} ${cancelada ? "cancelada" : ""}">
    <div class="fc-hora"><span class="num">${hora(c.inicio)}</span><small>${esc(bajo)}</small></div>
    <div class="fc-act">${chipAct(c.actividad)}<small>${esc(det)} · intensidad ${esc(c.intensidad)}</small></div>
    ${cupoHTML(c, !!idReserva)}
    <div class="fc-estado">${estadoCupo(c, idReserva)}</div>
    <div class="fc-acc">${accionesClase(c, idReserva)}</div></li>`;
}

// «Ver la sala»: los puestos libres u ocupados según el cupo y las reservas reales.
// La base guarda cupos, no número de puesto: la disposición es ilustrativa y se dice.
const TIPO_PUESTO = { spinning: "bici", yoga: "esterilla", pilates: "reformer", funcional: "estacion", zumba: "punto" };
const NOMBRE_PUESTO = { bici: ["bici", "bicis"], esterilla: ["esterilla", "esterillas"], reformer: ["máquina", "máquinas"], estacion: ["estación", "estaciones"], punto: ["puesto", "puestos"] };
function salaSVG(c, tuyo) {
  const tipo = TIPO_PUESTO[norm(c.actividad)] || "punto";
  const n = c.cupo_maximo, ocup = Math.min(c.reservas_activas, n);
  const [cw, ch] = { bici: [74, 92], esterilla: [62, 128], reformer: [86, 150], estacion: [86, 86], punto: [70, 70] }[tipo];
  const colsBase = { bici: 4, esterilla: 5, reformer: 3, estacion: 4, punto: 5 }[tipo];
  const cols = Math.min(colsBase, n), filas = Math.ceil(n / cols);
  const px = 36, top = 92, W = Math.max(cols * cw + px * 2, 420), H = top + filas * ch + 46;
  const x0 = (W - cols * cw) / 2;
  // orden de llenado: primera fila al centro, hacia los lados y hacia atrás (ilustrativo)
  const puestos = [];
  for (let i = 0; i < n; i++) { const f = Math.floor(i / cols), k = i % cols, enFila = Math.min(cols, n - f * cols); puestos.push({ f, k, cx: (W - enFila * cw) / 2 + k * cw + cw / 2, cy: top + f * ch + ch / 2, d: Math.abs(k - (enFila - 1) / 2) }); }
  const orden = [...puestos].sort((a, b) => a.f - b.f || a.d - b.d);
  orden.forEach((p, i) => { p.ocupado = i < ocup; p.k2 = i; p.tuyo = tuyo && i === 0; });
  const libre = 'fill="#17181b" stroke="#80858c" stroke-width="1.5"';
  const lleno = 'style="fill:var(--c)" stroke="#0e0f11" stroke-width="1.5"';
  const dibujo = (p) => {
    const at = p.ocupado ? lleno : libre, x = p.cx, y = p.cy;
    switch (tipo) {
      case "bici": return `<rect x="${x - 9}" y="${y - 30}" width="18" height="58" rx="8" ${at}/>
        <circle cx="${x}" cy="${y - 26}" r="12" ${p.ocupado ? 'fill="#0e0f11" style="stroke:var(--c)" stroke-width="3"' : libre}/>
        <path d="M${x - 17} ${y - 8}h34" stroke="${p.ocupado ? "#0e0f11" : "#80858c"}" stroke-width="3" stroke-linecap="round"/>
        <rect x="${x - 6}" y="${y + 16}" width="12" height="8" rx="3" fill="${p.ocupado ? "#0e0f11" : "#2a2d32"}"/>`;
      case "esterilla": return `<rect x="${x - 21}" y="${y - 54}" width="42" height="108" rx="6" ${at}${p.ocupado ? "" : ' stroke-dasharray="5 4"'}/>
        <path d="M${x - 15} ${y - 44}h30" stroke="${p.ocupado ? "rgba(0,0,0,.35)" : "#3d424a"}" stroke-width="2"/>`;
      case "reformer": return `<rect x="${x - 26}" y="${y - 62}" width="52" height="124" rx="9" ${at}/>
        <rect x="${x - 17}" y="${y - 16}" width="34" height="40" rx="5" fill="${p.ocupado ? "rgba(0,0,0,.35)" : "#24272b"}"/>
        <path d="M${x - 20} ${y - 50}h40" stroke="${p.ocupado ? "rgba(0,0,0,.45)" : "#80858c"}" stroke-width="3" stroke-linecap="round"/>`;
      case "estacion": return `<rect x="${x - 30}" y="${y - 30}" width="60" height="60" rx="9" ${at}/>
        <circle cx="${x}" cy="${y}" r="17" fill="#141518" stroke="${p.ocupado ? "rgba(0,0,0,.6)" : "#4a4f57"}" stroke-width="2"/>
        <circle cx="${x}" cy="${y}" r="5" fill="#a9adb2"/>`;
      default: return `<circle cx="${x}" cy="${y}" r="21" ${at}/><circle cx="${x}" cy="${y}" r="6" fill="${p.ocupado ? "rgba(0,0,0,.4)" : "#2a2d32"}"/>`;
    }
  };
  // «tú»: contorno hueso pegado a la forma y etiqueta dentro, sin invadir los puestos vecinos.
  const [mx, arriba, abajo, ty] = { bici: [19, 40, 30, 5], esterilla: [21, 54, 54, 48], reformer: [26, 62, 62, 56], estacion: [30, 30, 30, 27], punto: [21, 21, 21, 18] }[tipo];
  const marcaTuya = (p) => `<rect x="${p.cx - mx - 5}" y="${p.cy - arriba - 5}" width="${2 * mx + 10}" height="${arriba + abajo + 10}" rx="10" fill="none" stroke="#efede7" stroke-width="2.5"/>
    <text x="${p.cx}" y="${p.cy + ty}" text-anchor="middle" font-size="12" font-weight="800" fill="#0e0f11">tú</text>`;
  const puestosSVG = puestos.map((p) => `<g class="puesto ${p.ocupado ? "ocupado" : "libre"}" style="--k:${p.k2}">${dibujo(p)}${p.tuyo ? marcaTuya(p) : ""}</g>`).join("");
  const conEspejo = tipo !== "bici";
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Plano ilustrativo de la sala: ${ocup} de ${n} puestos ocupados${tuyo ? ", uno es el tuyo" : ""}" font-family="Archivo, sans-serif">
    <defs><filter id="sala-grano" x="0" y="0" width="100%" height="100%"><feTurbulence type="fractalNoise" baseFrequency="1.1" numOctaves="2" seed="4"/><feColorMatrix values="0 0 0 0 1 0 0 0 0 1 0 0 0 0 1 0 0 0 .07 0"/><feComposite in2="SourceGraphic" operator="in"/></filter></defs>
    <rect x="10" y="10" width="${W - 20}" height="${H - 20}" rx="10" fill="#17181b" stroke="#3d424a" stroke-width="2"/>
    <rect x="10" y="10" width="${W - 20}" height="${H - 20}" rx="10" fill="#000" filter="url(#sala-grano)"/>
    ${conEspejo ? `<rect x="24" y="16" width="${W - 48}" height="5" rx="2" fill="#a9adb2" opacity=".55"/><text x="${W - 26}" y="38" text-anchor="end" font-size="11" fill="#8a8f96">espejo</text>` : ""}
    <rect x="${W / 2 - 70}" y="28" width="140" height="34" rx="6" fill="#24272b" stroke="#4a4f57"/>
    <text x="${W / 2}" y="50" text-anchor="middle" font-size="12" font-weight="600" fill="#a9adb2">${esc(c.instructor.split(" ")[0])} · tarima</text>
    ${puestosSVG}
    <path d="M${W - 92} ${H - 10}h60" stroke="#17181b" stroke-width="4"/><text x="${W - 62}" y="${H - 18}" text-anchor="middle" font-size="11" fill="#8a8f96">entrada</text>
  </svg>`;
}

function abrirSala(c, idReserva = null) {
  if (!c) return;
  const tipo = TIPO_PUESTO[norm(c.actividad)] || "punto";
  const [uno, varios] = NOMBRE_PUESTO[tipo];
  const pasada = yaInicio(c.inicio), cancelada = c.estado === "cancelada", rol = estado.usuario.rol;
  const libres = Math.max(c.cupo_maximo - c.reservas_activas, 0);
  let acciones = "";
  if (!cancelada && !pasada) {
    if (rol === "cliente") acciones = idReserva ? `<button class="btn peligro" id="sala-cancelar">Cancelar mi reserva</button>` : `<button class="btn primario" id="sala-reservar" ${libres ? "" : "disabled"}>Reservar ${uno}</button>`;
    else acciones = `<button class="btn" id="sala-para">Reservar para…</button>`;
  }
  abrirModal(`${c.actividad} · ${cap(fmtDiaSemana.format(new Date(c.inicio)))}, ${hora(c.inicio)}`, `
    <div class="sala ${claseAct(c.actividad)}">
      <div class="sala-cab">${chipAct(c.actividad)}<span>${esc(sinSede(c.sede))}, ${esc(c.ciudad)}</span><span>${esc(c.instructor)}</span>
        <span><span class="num">${c.reservas_activas}/${c.cupo_maximo}</span> ${varios} ocupad${tipo === "bici" || tipo === "esterilla" || tipo === "reformer" || tipo === "estacion" ? "as" : "os"}</span>
        ${cancelada ? insignia("cancelada") : estadoCupo(c, idReserva)}</div>
      <div class="sala-plano ${claseAct(c.actividad)}">${salaSVG(c, !!idReserva)}</div>
      <div class="sala-ley"><span><i class="l-ocupado"></i>Ocupad${tipo === "punto" ? "o" : "a"} (${c.reservas_activas})</span><span><i class="l-libre"></i>Libre (${libres})</span>${idReserva ? `<span><i class="l-tuyo"></i>Tu ${uno}</span>` : ""}</div>
      <p class="sala-nota">Disposición ilustrativa. PULSAR guarda el cupo de cada clase y sus reservas, no el número de ${uno}: el plano muestra cuántos puestos quedan, no cuál te toca.</p>
      ${acciones ? `<div class="pie-form">${acciones}</div>` : ""}
    </div>`, (cont, cerrar) => {
    $("#sala-reservar", cont)?.addEventListener("click", (ev) => conBoton(ev.currentTarget, async () => {
      await api("POST", "/reservas", { id_clase: c.id_clase });
      cerrar({ devolverFoco: false }); avisar("ok", "Cupo reservado", "PostgreSQL bloqueó la clase, validó tu membresía y el cupo."); await recargar();
    }));
    $("#sala-cancelar", cont)?.addEventListener("click", (ev) => conBoton(ev.currentTarget, async () => {
      await api("PATCH", `/reservas/${idReserva}`, { estado: "cancelada" });
      cerrar({ devolverFoco: false }); avisar("ok", "Reserva cancelada", "El cupo quedó libre para otra persona."); await recargar();
    }));
    $("#sala-para", cont)?.addEventListener("click", () => { cerrar({ devolverFoco: false }); modalReservarPara(c); });
  }, { ancha: true });
}
function enlazarSala(clases, reservadas = {}) {
  $$("#vista [data-sala]").forEach((b) => b.onclick = () => { const id = Number(b.dataset.sala); abrirSala(clases.find((c) => c.id_clase === id), reservadas[id]); });
}

// ------------------------------------------------------------------ vistas
const MENUS = {
  cliente: [["inicio", "Mi panel"], ["clases", "Clases"], ["reservas", "Mis reservas"], ["cuenta", "Mi cuenta"]],
  recepcion: [["inicio", "Recepción"], ["clases", "Clases"], ["socios", "Socios y caja"], ["asistencia", "Asistencia"]],
  admin: [["inicio", "Panel"], ["clases", "Clases"], ["socios", "Socios y caja"], ["asistencia", "Asistencia"], ["planes", "Planes y precios"], ["usuarios", "Usuarios"]],
};

const VISTAS = {
  inicio: { titulo: () => estado.usuario.rol === "cliente" ? `Hola, ${estado.usuario.nombre.split(" ")[0]}` : estado.usuario.rol === "admin" ? "Panel de control" : "Recepción",
            sub: () => cap(fmtFechaLarga.format(new Date()).replace(",", "")),
            render: () => (estado.usuario.rol === "cliente" ? inicioCliente() : estado.usuario.rol === "admin" ? inicioAdmin() : inicioRecepcion()) },
  clases: { titulo: () => "Clases", sub: () => "Ocupación en tiempo real desde la vista vw_ocupacion_clases", render: () => vistaClases() },
  reservas: { titulo: () => "Mis reservas", sub: () => "Solo ves las tuyas: Row Level Security filtra el resto", render: () => vistaReservas() },
  cuenta: { titulo: () => "Mi cuenta", sub: () => "Membresías, precios congelados y pagos", render: () => vistaCuenta() },
  socios: { titulo: () => "Socios y caja", sub: () => "Estado de cuenta, cobros y registro de socios", render: () => vistaSocios() },
  asistencia: { titulo: () => "Asistencia", sub: () => "Marca quién asistió una vez que la clase haya iniciado", render: () => vistaAsistencia() },
  planes: { titulo: () => "Planes y precios", sub: () => "Cambiar un precio no altera las membresías ya vendidas", render: () => vistaPlanes() },
  usuarios: { titulo: () => "Usuarios", sub: () => "Contraseñas con bcrypt generadas dentro de la base", render: () => vistaUsuarios() },
};

async function ir(vista, { silencioso = false } = {}) {
  const permitidas = MENUS[estado.usuario.rol].map(([k]) => k);
  if (!permitidas.includes(vista)) vista = "inicio";
  estado.vista = vista;
  if (location.hash !== `#${vista}`) history.replaceState(null, "", `#${vista}`);
  $$("#menu a").forEach((a) => { if (a.dataset.vista === vista) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  const v = VISTAS[vista];
  $("#titulo-vista").textContent = v.titulo();
  $("#subtitulo-vista").textContent = v.sub();
  document.title = `${v.titulo()} · PULSAR Fitness Lab`;
  const cont = $("#vista");
  estado.cargando = true;
  if (silencioso) {
    // Refresco por NOTIFY: sin spinner ni entradas, conservando el scroll; lo que cambió se marca.
    estado.silencioso = true;
    const antes = capturarVivos(), y = window.scrollY;
    cont.classList.remove("entra");
    try { await v.render(); } catch (e) { console.warn("Refresco en vivo fallido", e); }
    window.scrollTo(0, y);
    marcarCambios(antes);
    estado.silencioso = false;
  } else {
    cont.classList.remove("entra");
    cont.innerHTML = `<div class="cargando"><span class="giro" aria-hidden="true"></span><span class="sr">Cargando…</span></div>`;
    try { await v.render(); }
    catch (e) { avisarError(e); cont.innerHTML = `<div class="panel vacio">No se pudo cargar esta sección.</div>`; }
    void cont.offsetWidth; cont.classList.add("entra");
  }
  estado.cargando = false;
  if (vivo.pendiente) setTimeout(refrescoSilencioso, 200);
}
const recargar = () => ir(estado.vista);

// ---------- Cliente: el disco del plan
function planPanel(cuenta, reservas, clase = "") {
  const vig = cuenta.membresias.find((m) => m.id_membresia === cuenta.id_membresia_vigente);
  const asistidas = reservas.filter((r) => r.estado === "asistio");
  if (!vig) {
    const futura = cuenta.membresias.filter((m) => m.estado_calculado === "futura").sort((a, b) => a.fecha_inicio.localeCompare(b.fecha_inicio))[0];
    const ultima = cuenta.membresias.filter((m) => m.estado_calculado === "vencida").sort((a, b) => b.fecha_fin.localeCompare(a.fecha_fin))[0];
    const base = futura || ultima;
    const d = base ? discoPlan({ ...base, dias_restantes: futura ? base.duracion_dias : 0 }) : { total: 30, usados: 30, entrenos: {} };
    return `<section class="plan-panel panel ${clase}" aria-labelledby="t-plan">
      ${discoHTML({ total: d.total, usados: futura ? 0 : d.total, lectura: lecturaHTML(0, "días de plan"), etiqueta: "Sin días de plan vigente" })}
      <div class="datos">
        <span>${futura ? insignia("futura") : `<span class="est est-grave">Sin membresía vigente</span>`}</span>
        <h2 class="titulo-plan" id="t-plan">${futura ? `Tu plan ${esc(futura.plan)} empieza el ${esc(fechaLarga(futura.fecha_inicio))}` : "Activa tu plan para reservar"}</h2>
        <p class="rango">${ultima ? `Tu último plan, ${esc(ultima.plan)}, venció el ${esc(fechaLarga(ultima.fecha_fin))}.` : "Todavía no tienes un plan registrado."}</p>
        <div class="ritmo"><p>La base rechaza reservas sin membresía vigente en la fecha de la clase (error <b>GY002</b>). Acércate a recepción para renovarla.</p></div>
      </div></section>`;
  }
  const d = discoPlan(vig, asistidas);
  const congelado = Number(vig.precio_acordado) !== Number(vig.precio_actual_plan);
  const diasEntreno = new Set(d.enPlan.map((r) => diaDe(r.inicio))).size;
  const actsEnPlan = [...new Set(d.enPlan.map((r) => r.actividad))];
  const unidad = d.porSemana ? "semana" : "día";
  const ritmo = d.transcurridos === 0
    ? `Tu plan empieza hoy. Cada marca del disco es un ${unidad}: las claras te quedan.`
    : `Llevas <b>${plural(d.enPlan.length, "clase", "clases")} en ${diasEntreno} de los ${plural(d.transcurridos, "día", "días")}</b> que van del plan. Cada marca del disco es un ${unidad}: las claras te quedan, los puntos son lo que entrenaste.`;
  return `<section class="plan-panel panel ${clase}" aria-labelledby="t-plan">
    ${discoHTML({ total: d.total, usados: d.usados, entrenos: d.entrenos, clase: "plan-disco",
      lectura: lecturaHTML(vig.dias_restantes, vig.dias_restantes === 1 ? "día restante" : "días restantes"),
      etiqueta: `${vig.dias_restantes} de ${vig.duracion_dias} días restantes del plan` })}
    <div class="datos">
      <span>${insignia(vig.estado_calculado)}</span>
      <h2 class="titulo-plan" id="t-plan">Plan ${esc(vig.plan)}</h2>
      <p class="rango">Del ${esc(fechaLarga(vig.fecha_inicio))} al ${esc(fechaLarga(vig.fecha_fin))}${vig.estado_calculado === "por_vencer" ? ` · <b>vence en ${plural(vig.dias_restantes, "día", "días")}</b>` : ""}</p>
      <div class="cifras">
        <div><span>Pagaste</span><b class="num">${cop(vig.precio_acordado)}</b></div>
        <div><span>Saldo</span><b class="num">${cop(vig.saldo_pendiente)}</b></div>
        <div><span>Precio del plan hoy</span><b class="num ${congelado ? "tachado" : ""}">${cop(vig.precio_actual_plan)}</b></div>
      </div>
      ${congelado ? `<p class="nota">${SVG_CANDADO.replace("<svg", '<svg style="display:inline;width:12px;height:12px;fill:none;stroke:currentColor;stroke-width:2;vertical-align:-1px"')} Tu precio quedó congelado al comprar (trigger <span class="mono">trg_membresias_condiciones</span>).</p>` : ""}
      <div class="ritmo"><p>${ritmo}</p>
        <div class="leyenda">${actsEnPlan.map((a) => `<span><i class="${esYoga(a) ? "hueco" : ""} ${claseAct(a)}" style="--c:${colorAct(a)}"></i>${esc(a)}</span>`).join("")}<span><i class="marca-dia"></i>${d.porSemana ? "semanas" : "días"} por delante</span></div>
      </div>
    </div></section>`;
}

// ---------- Cliente: panel
async function inicioCliente() {
  const d = hoy();
  const [cuenta, reservas, semana] = await Promise.all([
    api("GET", "/me/estado-cuenta"), api("GET", "/reservas?limit=500"),
    api("GET", `/clases?desde=${d}&hasta=${sumarDias(d, 6)}&estado=programada&limit=500`)]);
  const proximas = reservas.filter((r) => r.estado === "confirmada" && !yaInicio(r.inicio)).sort((a, b) => a.inicio.localeCompare(b.inicio));
  const asistidas = reservas.filter((r) => r.estado === "asistio");
  const reservadas = Object.fromEntries(proximas.map((r) => [r.id_clase, r.id_reserva]));
  const clases = [...semana];
  const sig = proximas[0];
  let sigClase = sig && clases.find((c) => c.id_clase === sig.id_clase);
  if (sig && !sigClase) { sigClase = await api("GET", `/clases/${sig.id_clase}`).catch(() => null); if (sigClase) clases.push(sigClase); }

  // Sede habitual: donde más ha entrenado.
  const cuentaSedes = {};
  asistidas.forEach((r) => { cuentaSedes[r.sede] = (cuentaSedes[r.sede] || 0) + 1; });
  const habitual = Object.entries(cuentaSedes).sort((a, b) => b[1] - a[1])[0]?.[0] || sig?.sede || null;
  const libres = semana.filter((c) => !yaInicio(c.inicio) && !reservadas[c.id_clase]).sort((a, b) => a.inicio.localeCompare(b.inicio));
  let opciones = habitual ? libres.filter((c) => c.sede === habitual) : libres;
  if (!opciones.length) opciones = libres;
  opciones = opciones.slice(0, 5);
  const todasHabitual = habitual && opciones.every((c) => c.sede === habitual);

  // Historial
  const porAct = {};
  asistidas.forEach((r) => { porAct[r.actividad] = (porAct[r.actividad] || 0) + 1; });
  const actsOrden = Object.entries(porAct).sort((a, b) => b[1] - a[1]);
  const primera = asistidas.map((r) => r.inicio).sort()[0];
  const sedesAsis = Object.keys(cuentaSedes);
  const pagos = [...cuenta.pagos].sort((a, b) => a.fecha_pago.localeCompare(b.fecha_pago)).slice(-6);
  const maxPago = Math.max(...pagos.map((p) => Number(p.monto)), 1);
  const mesCorto = (iso) => sinPunto(new Intl.DateTimeFormat("es-CO", { month: "short", timeZone: ZONA }).format(new Date(iso)));
  const durMin = sigClase ? Math.round((new Date(sigClase.fin) - new Date(sigClase.inicio)) / 60000) : 0;

  $("#vista").innerHTML = `<div class="rej">
    ${planPanel(cuenta, reservas, "s7 estirar")}

    <section class="proxima panel s5 estirar" aria-labelledby="t-prox">
      <div class="cab"><h2 id="t-prox">Tu próxima clase</h2><span class="sub">${plural(proximas.length, "reservada", "reservadas")}</span></div>
      ${sig ? `
        <div class="cuando"><span class="num">${hora(sig.inicio)}</span><div><b>${esc(cap(fmtDiaSemana.format(new Date(sig.inicio))))}</b><span>de ${esc(fmtMesDe.format(new Date(sig.inicio)).split(" de ")[1] || "")}${durMin ? `, ${durMin === 60 ? "1 hora" : `${durMin} min`}` : ""}</span></div></div>
        <dl class="ficha-dl">
          <dt>Clase</dt><dd>${chipAct(sig.actividad)}${sigClase ? ` <span class="sub">intensidad ${esc(sigClase.intensidad)}</span>` : ""}</dd>
          <dt>Dónde</dt><dd>${esc(sig.sede)}${sigClase ? `, ${esc(sigClase.ciudad)}` : ""}</dd>
          ${sigClase ? `<dt>Instructor</dt><dd>${esc(sigClase.instructor)}</dd><dt>Cupos</dt><dd>${cupoHTML(sigClase, true)}</dd>` : ""}
        </dl>
        <div class="acciones"><button class="btn peligro" data-cancelar="${sig.id_reserva}">Cancelar reserva</button>${sigClase ? BTN_SALA(sig.id_clase).replace("btn mini fantasma", "btn") : ""}<small>Puedes cancelar hasta que empiece la clase.</small></div>
        ${proximas.length > 1 ? `<ul class="otras" aria-label="Otras reservas">${proximas.slice(1, 4).map((r) => `<li><span class="num">${hora(r.inicio)}</span>${esc(cap(sinPunto(fmtDiaCorto.format(new Date(r.inicio)))))} ${chipAct(r.actividad)} ${esc(sinSede(r.sede))}</li>`).join("")}${proximas.length > 4 ? `<li><button class="btn mini fantasma" data-ir="reservas">Ver todas</button></li>` : ""}</ul>` : ""}`
      : `<div class="vacio">No tienes clases reservadas.<br><br><button class="btn primario" data-ir="clases">Explorar clases</button></div>`}
    </section>

    <section class="reservar panel bloque s7" aria-labelledby="t-res">
      <div class="cab"><h2 id="t-res">${todasHabitual ? `Reserva en ${esc(habitual)}` : "Reserva tu próxima clase"}</h2><span class="sub">${todasHabitual ? "Tu sede habitual, próximos días" : "Próximos días"}</span></div>
      ${cuenta.id_membresia_vigente ? "" : `<p class="aviso-linea">Sin membresía vigente la base rechazará la reserva (GY002). Puedes probarlo.</p>`}
      ${opciones.length ? `<ul class="filas">${opciones.map((c) => filaClase(c, { etiqueta: cap(sinPunto(fmtDiaCorto.format(new Date(c.inicio)))), detalle: `${c.instructor} · ${sinSede(c.sede)}` })).join("")}</ul>`
        : `<div class="vacio">No hay clases con cupo en los próximos días.</div>`}
      <p class="nota">Si dos personas piden el último cupo a la vez, solo una lo obtiene: <span class="mono">SELECT … FOR UPDATE</span> bloquea la clase. <button class="btn mini fantasma" data-ir="clases">Ver todas las clases</button></p>
    </section>

    <div class="historial panel bloque s5">
      <section aria-labelledby="t-asis">
        <div class="cab"><h2 id="t-asis">Clases asistidas</h2><span class="sub">${primera ? `desde ${esc(new Intl.DateTimeFormat("es-CO", { month: "long", year: "numeric", timeZone: ZONA }).format(new Date(primera)))}` : "historial completo"}</span></div>
        <div class="gran"><span class="num">${asistidas.length}</span><span>${sedesAsis.length === 1 ? `todas en ${esc(sedesAsis[0])}` : sedesAsis.length ? `en ${sedesAsis.length} sedes` : "aún sin clases"}</span></div>
        ${asistidas.length ? `<div class="pila-act" aria-hidden="true">${actsOrden.map(([a, n]) => `<i class="${claseAct(a)}" style="--c:${colorAct(a)};flex:${n}"></i>`).join("")}</div>
        <div class="pila-ley">${actsOrden.map(([a, n]) => `<span><b>${n}</b> ${esc(a)}</span>`).join("")}</div>` : ""}
      </section>
      <section aria-labelledby="t-inv">
        <div class="cab"><h2 id="t-inv">Total invertido</h2><span class="sub">${plural(cuenta.pagos.length, "pago", "pagos")}</span></div>
        <div class="gran"><span class="num">${cop(cuenta.total_pagado)}</span></div>
        ${pagos.length ? `<div class="pagos" style="--n:${pagos.length}" aria-hidden="true">${pagos.map((p, i) => `<i class="${i === pagos.length - 1 ? "ult" : ""}" style="height:${Math.max(8, (100 * Number(p.monto)) / maxPago)}%"></i>`).join("")}</div>
        <div class="pagos-ley" style="--n:${pagos.length}">${pagos.map((p) => `<span><b>${esc(mesCorto(p.fecha_pago))}</b>${esc(cop(p.monto))}</span>`).join("")}</div>` : ""}
      </section>
    </div>
  </div>`;
  enlazarComunes();
  enlazarReservar(clases);
  enlazarSala(clases, reservadas);
  animarCifras();
}

// ---------- Hoy en el piso: línea de tiempo por sede, con corte visible en las horas sin clases
function lineaDelDia(clases, { titulo = "Hoy en el piso" } = {}) {
  if (!clases.length) return `<section class="piso panel bloque s8 estirar"><div class="cab"><h2 class="titulo-piso">${titulo}</h2></div><div class="vacio">No hay clases programadas hoy.</div></section>`;
  const ahoraD = new Date(), ahoraH = horaDec(ahoraD.toISOString());
  const horas = new Set();
  clases.forEach((c) => { for (let h = Math.floor(horaDec(c.inicio)); h < Math.ceil(horaDec(c.fin)); h++) horas.add(h); });
  const lista = [...horas].sort((a, b) => a - b);
  const tramos = [];
  lista.forEach((h) => { const t = tramos[tramos.length - 1]; if (t && t[1] === h) t[1] = h + 1; else tramos.push([h, h + 1]); });
  const HUECO = 0.6;
  const unidades = tramos.reduce((s, [a, b]) => s + (b - a), 0) + HUECO * (tramos.length - 1);
  const x = (h) => {   // hora decimal → fracción del ancho
    let u = 0;
    for (let i = 0; i < tramos.length; i++) {
      const [a, b] = tramos[i];
      if (h < a) return (u - HUECO / 2) / unidades;   // dentro de un corte: a su centro
      if (h <= b) return (u + (h - a)) / unidades;
      u += b - a + HUECO;
    }
    return 1;
  };
  const pct = (v) => `${(v * 100).toFixed(3)}%`;
  let eje = "", guias = "", huecos = "", u = 0;
  tramos.forEach(([a, b], i) => {
    const l = u / unidades, w = (b - a) / unidades;
    eje += `<span class="tramo" style="left:${pct(l)};width:${pct(w)};--hora:${(100 / (b - a)).toFixed(4)}%"></span>`;
    for (let h = a; h <= b; h++) {
      eje += `<span class="h${i === tramos.length - 1 && h === b ? " ult" : ""}" style="left:${pct(x(h))}">${String(h).padStart(2, "0")}:00</span>`;
      guias += `<i class="guia-h" style="left:${pct(x(h))}"></i>`;
    }
    u += b - a;
    if (i < tramos.length - 1) {
      eje += `<span class="corte" style="left:${pct((u + HUECO / 2) / unidades)}" title="Sin clases entre ${b}:00 y ${tramos[i + 1][0]}:00"></span>`;
      huecos += `<i class="hueco" style="left:${pct(u / unidades)};width:${pct(HUECO / unidades)}"></i>`;
      u += HUECO;
    }
  });
  const sedes = [...new Set(clases.map((c) => c.sede))].sort((a, b) => a.localeCompare(b));
  const porEmpezar = clases.filter((c) => c.estado !== "cancelada" && !yaInicio(c.inicio));
  const libres = porEmpezar.reduce((s, c) => s + Math.max(c.cupos_disponibles, 0), 0);
  const bloques = (sede) => clases.filter((c) => c.sede === sede).map((c) => {
    const a = x(horaDec(c.inicio)), b = x(horaDec(c.fin));
    const paso = yaTermino(c.fin), curso = !paso && yaInicio(c.inicio), cancelada = c.estado === "cancelada";
    const q = cancelada ? "cancelada" : paso ? "terminó" : curso ? "en curso" : c.instructor.split(" ")[0];
    const p = c.cupo_maximo ? (100 * c.reservas_activas) / c.cupo_maximo : 0;
    return `<button class="bloque-clase ${claseAct(c.actividad)} ${paso ? "paso" : ""} ${cancelada ? "cancelada" : ""}" data-sala="${c.id_clase}"
      data-vivo="b${c.id_clase}" data-valor="${c.reservas_activas}" style="left:calc(${pct(a)} + 2px);width:calc(${pct(b - a)} - 4px);--p:${p}%"
      title="${esc(`${c.actividad} ${hora(c.inicio)}–${hora(c.fin)} · ${c.instructor} · ${c.reservas_activas}/${c.cupo_maximo}`)}"
      aria-label="${esc(`${c.actividad}, ${hora(c.inicio)} a ${hora(c.fin)}, ${c.instructor}, ${c.reservas_activas} de ${c.cupo_maximo} cupos, ${q}. Ver la sala`)}">
      <b>${esc(c.actividad)}</b><span class="oc">${c.reservas_activas}/${c.cupo_maximo}</span><span class="q">${esc(q)}</span></button>`;
  }).join("");
  const xa = x(ahoraH);
  const fuera = ahoraH > tramos[tramos.length - 1][1] ? "fin" : ahoraH < tramos[0][0] ? "ini" : "";
  const marcaAhora = fuera
    ? `<div class="ahora-fuera ${fuera}" aria-hidden="true"><span>${fuera === "ini" ? "← " : ""}ahora ${hora(ahoraD)}${fuera === "fin" ? " →" : ""}</span></div>`
    : `<div class="ahora ${xa > .9 ? "fin" : xa < .1 ? "ini" : ""}" aria-hidden="true" style="left:calc(116px + (100% - 116px) * ${xa.toFixed(4)})"><span>ahora ${hora(ahoraD)}</span></div>`;
  return `<section class="piso panel bloque s8 estirar" aria-labelledby="t-piso">
    <div class="cab"><h2 class="titulo-piso" id="t-piso">${titulo}</h2>
      <div class="resumen"><span><b>${clases.length}</b> clases</span><span><b>${porEmpezar.length}</b> por empezar</span><span data-vivo="libres" data-valor="${libres}"><b class="valor-vivo">${libres}</b> cupos libres por delante</span></div></div>
    <div class="linea-wrap"><div class="linea" style="--min:${Math.round(116 + unidades * 80)}px">
      <div class="eje" aria-hidden="true">${eje}</div>
      ${sedes.map((s) => { const c0 = clases.find((c) => c.sede === s); return `<div class="sede-nom">${esc(sinSede(s))}<small>${esc(c0.ciudad)}</small></div><div class="carril">${guias}${huecos}${bloques(s)}</div>`; }).join("")}
      ${marcaAhora}
    </div></div>
    <div class="leyenda-piso">${fuera ? `<span>ahora, ${hora(ahoraD)}: fuera del horario de clases de hoy</span>` : `<span><i class="l-ahora"></i>ahora, ${hora(ahoraD)}</span>`}<span><i class="l-paso"></i>rayado: terminó</span>${tramos.length > 1 ? `<span><i class="l-corte"></i>corte: horas sin clases</span>` : ""}<span>Toca una clase para ver la sala</span></div>
  </section>`;
}

// ---------- Recepción: panel
async function inicioRecepcion() {
  const d = hoy();
  const [clases, cuentas, pagos] = await Promise.all([
    api("GET", `/clases?fecha=${d}&limit=500`), api("GET", "/estado-cuenta?limit=500"), api("GET", "/pagos?limit=500")]);
  const porVencer = cuentas.filter((m) => m.estado_calculado === "por_vencer").sort((a, b) => a.dias_restantes - b.dias_restantes);
  const cobrosHoy = pagos.filter((p) => diaDe(p.fecha_pago) === d);
  const totalCobros = cobrosHoy.reduce((s, p) => s + Number(p.monto), 0);
  const reservasHoy = clases.reduce((s, c) => s + c.reservas_activas, 0);
  const programadas = clases.filter((c) => c.estado === "programada");
  const siguientes = programadas.filter((c) => !yaInicio(c.inicio)).sort((a, b) => a.inicio.localeCompare(b.inicio)).slice(0, 6);
  $("#vista").innerHTML = `<div class="rej">
    ${lineaDelDia(clases)}
    <section class="metricas s4" aria-label="Indicadores de hoy">
      <div class="m1"><div class="cab"><h2>Cobros de hoy</h2><span class="sub">${plural(cobrosHoy.length, "pago", "pagos")}</span></div>
        <span class="num" data-vivo="cobros" data-valor="${totalCobros}" data-formato="cop"><span class="valor-vivo">${cop(totalCobros)}</span></span></div>
      <div class="mm"><div><span>Clases hoy</span><small>programadas en todas las sedes</small></div><span class="num">${programadas.length}</span></div>
      <div class="mm" data-vivo="reservas-hoy" data-valor="${reservasHoy}"><div><span>Reservas hoy</span><small>cupos ocupados</small></div><span class="num valor-vivo">${reservasHoy}</span></div>
      <div class="mm"><div><span>Por vencer</span><small>membresías en 7 días o menos</small></div><span class="num">${porVencer.length}</span></div>
    </section>
    <section class="panel bloque sec s7" aria-labelledby="t-sig">
      <div class="cab"><h2 id="t-sig">Próximas clases de hoy</h2><span class="sub">reserva en nombre de un socio</span></div>
      ${siguientes.length ? `<ul class="filas">${siguientes.map((c) => filaClase(c)).join("")}</ul>` : `<div class="vacio">No quedan clases por empezar hoy.</div>`}
    </section>
    ${tarjetaPorVencer(porVencer, "s5")}
  </div>`;
  enlazarComunes();
  enlazarReservar(clases);
  enlazarSala(clases);
}

function tarjetaPorVencer(lista, clase = "s4") {
  return `<section class="vencer panel bloque sec ${clase}" aria-labelledby="t-ven">
    <div class="cab"><h2 id="t-ven">Membresías por vencer</h2><span class="sub">renovar a tiempo</span></div>
    ${lista.length ? `<ul>${lista.map((m) => {
      const urgente = m.dias_restantes <= 1;
      return `<li><span class="dias-anillo ${urgente ? "urgente" : ""}"><b>${m.dias_restantes}</b><small>${m.dias_restantes === 1 ? "día" : "días"}</small></span>
        <div><b>${esc(m.socio)}</b><span>${esc(m.plan)}, vence el ${esc(fmtDiaSemana.format(deDia(m.fecha_fin)))}</span>${urgente ? ` <span class="atencion">· ${m.dias_restantes <= 0 ? "vence hoy" : "vence mañana"}</span>` : ""}</div>
        <button class="btn mini primario" data-socio="${m.id_socio}">Cobrar</button></li>`; }).join("")}</ul>`
    : `<div class="vacio">Ninguna membresía vence esta semana.</div>`}
  </section>`;
}

// ---------- Admin: panel
async function inicioAdmin() {
  const d = hoy();
  const [socios, cuentas, pagos, semana, clasesHoy] = await Promise.all([
    api("GET", "/socios?limit=500"), api("GET", "/estado-cuenta?limit=500"), api("GET", "/pagos?limit=500"),
    api("GET", `/clases?desde=${d}&hasta=${sumarDias(d, 6)}&estado=programada&limit=500`), api("GET", `/clases?fecha=${d}&limit=500`)]);
  const vigentes = cuentas.filter((m) => ["vigente", "por_vencer"].includes(m.estado_calculado));
  const porVencer = cuentas.filter((m) => m.estado_calculado === "por_vencer").sort((a, b) => a.dias_restantes - b.dias_restantes);
  const mes = d.slice(0, 7);
  const ingresosMes = pagos.filter((p) => diaDe(p.fecha_pago).startsWith(mes)).reduce((s, p) => s + Number(p.monto), 0);
  const cupos = semana.reduce((s, c) => s + c.cupo_maximo, 0), ocup = semana.reduce((s, c) => s + c.reservas_activas, 0);
  // Ingresos de los últimos 6 meses
  const meses = [];
  for (let i = 5; i >= 0; i--) { const f = new Date(d + "T12:00:00Z"); f.setUTCDate(1); f.setUTCMonth(f.getUTCMonth() - i); meses.push(f.toISOString().slice(0, 7)); }
  const serie = meses.map((m) => ({ mes: m, total: pagos.filter((p) => diaDe(p.fecha_pago).startsWith(m)).reduce((s, p) => s + Number(p.monto), 0) }));
  const anterior = serie[serie.length - 2];
  const mejor = anterior && anterior.total > 0 && anterior.total === Math.max(...serie.map((s) => s.total));
  const nombreMes = (m) => new Intl.DateTimeFormat("es-CO", { month: "long", timeZone: "UTC" }).format(new Date(m + "-15T12:00:00Z"));
  // Ocupación por actividad en la semana
  const porAct = {};
  semana.forEach((c) => { porAct[c.actividad] ??= { r: 0, c: 0 }; porAct[c.actividad].r += c.reservas_activas; porAct[c.actividad].c += c.cupo_maximo; });
  const filasAct = Object.entries(porAct).map(([n, v]) => [n, v.c ? (100 * v.r) / v.c : 0]).sort((a, b) => b[1] - a[1]);
  const maxP = Math.max(...filasAct.map(([, p]) => p), 0);
  const escala = [5, 10, 25, 50, 100].find((e) => e >= maxP) || 100;
  const pctTotal = cupos ? (100 * ocup) / cupos : 0;
  const reservasHoy = clasesHoy.reduce((t, c) => t + c.reservas_activas, 0);

  $("#vista").innerHTML = `<div class="rej">
    ${lineaDelDia(clasesHoy)}
    <section class="metricas s4" aria-label="Indicadores">
      <div class="m1"><div class="cab"><h2>Ingresos de ${esc(nombreMes(mes))}</h2><span class="sub">al día ${Number(d.slice(8))}</span></div>
        <span class="num" data-vivo="ing" data-valor="${ingresosMes}" data-formato="cop"><span class="valor-vivo">${cop(ingresosMes)}</span></span>
        ${anterior ? `<p>${esc(cap(nombreMes(anterior.mes)))} cerró en <b>${cop(anterior.total)}</b>${mejor ? ", el mejor mes de la serie" : ""}.</p>` : ""}</div>
      <div class="mm"><div><span>Socios activos</span><small>${socios.length} registrados</small></div><span class="num">${socios.filter((s) => s.activo).length}</span></div>
      <div class="mm" data-vivo="vigentes" data-valor="${vigentes.length}"><div><span>Membresías vigentes</span><small>${plural(porVencer.length, "vence", "vencen")} esta semana</small></div><span class="num valor-vivo">${vigentes.length}</span></div>
      <div class="mm" data-vivo="reservas-hoy" data-valor="${reservasHoy}"><div><span>Reservas de hoy</span><small>cupos ocupados en ${plural(clasesHoy.filter((c) => c.estado !== "cancelada").length, "clase", "clases")}</small></div><span class="num valor-vivo">${reservasHoy}</span></div>
    </section>
    <section class="panel bloque sec s5" aria-labelledby="t-ing">
      <div class="cab"><h2 id="t-ing">Ingresos por mes</h2><span class="sub">suma de pagos, pesos colombianos</span></div>
      ${graficoBarras(serie)}
    </section>
    <section class="panel bloque sec s3" aria-labelledby="t-oc">
      <div class="cab"><h2 id="t-oc">Ocupación, 7 días</h2></div>
      ${filasAct.length ? `<ol class="rieles">${filasAct.map(([n, p]) => `<li data-vivo="a${esc(n)}" data-valor="${p.toFixed(1)}" data-formato="pct"><span>${esc(n)}</span><b class="valor-vivo">${fmtNum.format(p)} %</b>
        <span class="riel ${claseAct(n)}" style="--c:${colorAct(n)}" aria-hidden="true"><i style="--w:${Math.min(100, (100 * p) / escala)}%"></i></span></li>`).join("")}</ol>
      <p class="nota" data-vivo="ocup" data-valor="${ocup}">${ocup} de ${cupos} cupos (${fmtNum.format(pctTotal)} %) en ${semana.length} clases. Escala de la barra: 0 a ${escala} %.</p>`
      : `<div class="vacio">Sin clases programadas.</div>`}
    </section>
    ${tarjetaPorVencer(porVencer, "s4")}
  </div>`;
  enlazarGrafico();
  enlazarComunes();
  enlazarSala(clasesHoy);
}

function graficoBarras(serie) {
  const W = 520, H = 220, pi = 50, ps = 22, pinf = 30;
  const max = Math.max(...serie.map((s) => s.total), 1);
  const paso = niceStep(max / 3);
  const tope = Math.max(Math.ceil(max / paso) * paso, paso);
  const ancho = (W - pi) / serie.length;
  const bw = Math.min(54, ancho * 0.62);
  const y = (v) => ps + (H - ps - pinf) * (1 - v / tope);
  const fmtCorto = (v) => (v >= 1e6 ? `${fmtNum2.format(v / 1e6)} M` : v >= 1e3 ? `${Math.round(v / 1e3)} mil` : String(v));
  const etqMes = (m) => sinPunto(new Intl.DateTimeFormat("es-CO", { month: "short", timeZone: "UTC" }).format(new Date(m + "-15T12:00:00Z")));
  const iMax = serie.reduce((im, s, i) => (s.total > serie[im].total ? i : im), 0);
  let guias = "";
  for (let v = 0; v <= tope + 1; v += paso) guias += `<line class="guia" x1="${pi}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text class="eje-t" x="${pi - 10}" y="${y(v) + 4}" text-anchor="end">${fmtCorto(v)}</text>`;
  const barras = serie.map((s, i) => {
    const x = pi + i * ancho + (ancho - bw) / 2, yt = y(s.total), base = y(0), h = Math.max(base - yt, 0);
    const r = Math.min(4, h);
    const dPath = h > 0 ? `M${x},${base} V${yt + r} Q${x},${yt} ${x + r},${yt} H${x + bw - r} Q${x + bw},${yt} ${x + bw},${yt + r} V${base} Z` : "";
    const ultimo = i === serie.length - 1;
    return `<rect class="hit" x="${pi + i * ancho}" y="${ps}" width="${ancho}" height="${H - ps - pinf}" data-i="${i}"/>
      <path class="barra-g ${ultimo ? "curso" : i === iMax ? "max" : ""}" d="${dPath}"/>
      ${s.total > 0 ? `<text class="val" x="${x + bw / 2}" y="${yt - 7}" text-anchor="middle">${fmtCorto(s.total)}</text>` : ""}
      <text class="mes" x="${x + bw / 2}" y="${H - 8}" text-anchor="middle">${esc(etqMes(s.mes))}</text>`;
  }).join("");
  return `<div class="grafico" data-serie='${esc(JSON.stringify(serie))}'>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Ingresos por mes: ${esc(serie.map((s) => `${etqMes(s.mes)} ${cop(s.total)}`).join(", "))}">
      <defs><pattern id="rayado-curso" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect class="rc1" width="7" height="7"/><rect class="rc2" width="3" height="7"/></pattern></defs>
      ${guias}${barras}</svg><div class="tooltip" hidden></div></div>
    <p class="nota">El mes en curso va rayado: suma hasta hoy.</p>
    <details class="como-tabla"><summary>Ver como tabla</summary>
      <table class="tabla"><tbody>${serie.map((s) => `<tr><td>${esc(s.mes)}</td><td class="der num">${cop(s.total)}</td></tr>`).join("")}</tbody></table></details>`;
}
function niceStep(v) { const p = 10 ** Math.floor(Math.log10(v || 1)); const n = v / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p; }
function enlazarGrafico() {
  $$(".grafico").forEach((g) => {
    const serie = JSON.parse(g.dataset.serie), tip = $(".tooltip", g), svg = $("svg", g);
    $$(".hit", g).forEach((h) => {
      h.addEventListener("mousemove", (ev) => {
        const s = serie[h.dataset.i], caja = g.getBoundingClientRect();
        tip.innerHTML = `${esc(s.mes)}<b>${cop(s.total)}</b>`;
        tip.style.left = `${ev.clientX - caja.left}px`; tip.style.top = `${ev.clientY - caja.top}px`; tip.hidden = false;
      });
      h.addEventListener("mouseleave", () => { tip.hidden = true; });
    });
    svg.addEventListener("mouseleave", () => { tip.hidden = true; });
  });
}

// ---------- Clases
async function vistaClases() {
  estado.dia ??= hoy();
  const esCliente = estado.usuario.rol === "cliente";
  const [clases, mias, sedes] = await Promise.all([
    api("GET", `/clases?fecha=${estado.dia}&limit=500`),
    esCliente ? api("GET", "/reservas?estado=confirmada&limit=500") : Promise.resolve([]),
    api("GET", "/sedes?limit=100")]);
  await cargarActividades();
  const reservadas = Object.fromEntries(mias.map((r) => [r.id_clase, r.id_reserva]));
  const f = estado.filtros;
  const visibles = clases.filter((c) => (!f.sede || c.sede === f.sede) && (!f.actividad || c.actividad === f.actividad) && (!f.conCupo || c.cupos_disponibles > 0))
    .sort((a, b) => a.inicio.localeCompare(b.inicio) || a.sede.localeCompare(b.sede));
  const dias = Array.from({ length: 7 }, (_, i) => sumarDias(hoy(), i));
  const fmtD = new Intl.DateTimeFormat("es-CO", { weekday: "short", timeZone: "UTC" });
  const libres = visibles.filter((c) => c.estado !== "cancelada" && !yaInicio(c.inicio)).reduce((s, c) => s + Math.max(c.cupos_disponibles, 0), 0);

  $("#vista").innerHTML = `
    <div class="herramientas">
      <div class="dias" role="group" aria-label="Día">${dias.map((d, i) => `<button class="dia" data-dia="${d}" aria-pressed="${d === estado.dia}">
        <span>${i === 0 ? "Hoy" : i === 1 ? "Mañana" : esc(cap(sinPunto(fmtD.format(new Date(d + "T12:00:00Z")))))}</span><b>${Number(d.slice(8))}</b></button>`).join("")}</div>
      <div class="filtros">
        <select id="f-sede" aria-label="Sede"><option value="">Todas las sedes</option>${sedes.filter((s) => s.activa).map((s) => `<option ${s.nombre === f.sede ? "selected" : ""}>${esc(s.nombre)}</option>`).join("")}</select>
        <select id="f-act" aria-label="Actividad"><option value="">Todas las actividades</option>${estado.actividades.map((a) => `<option ${a === f.actividad ? "selected" : ""}>${esc(a)}</option>`).join("")}</select>
        <div class="segmentado"><button id="f-cupo" aria-pressed="${f.conCupo}">Con cupo</button></div>
      </div>
    </div>
    <section class="panel bloque" aria-labelledby="t-dia">
      <div class="cab"><h2 id="t-dia">${esc(cap(fechaLarga(estado.dia)))}</h2><span class="sub" data-vivo="libres-dia" data-valor="${libres}">${plural(visibles.length, "clase", "clases")} · <span class="valor-vivo">${libres}</span> cupos libres por delante</span></div>
      ${visibles.length ? `<ul class="filas">${visibles.map((c) => filaClase(c, { idReserva: reservadas[c.id_clase] })).join("")}</ul>`
        : `<div class="vacio">No hay clases con esos filtros este día.</div>`}
    </section>`;

  $$(".dia").forEach((b) => b.onclick = () => { estado.dia = b.dataset.dia; recargar(); });
  $("#f-sede").onchange = (e) => { f.sede = e.target.value; recargar(); };
  $("#f-act").onchange = (e) => { f.actividad = e.target.value; recargar(); };
  $("#f-cupo").onclick = () => { f.conCupo = !f.conCupo; recargar(); };
  enlazarReservar(clases);
  $$("#vista [data-cancelar]").forEach((b) => b.onclick = () => cancelarReserva(b));
  $$("[data-cancelar-clase]").forEach((b) => b.onclick = () => modalCancelarClase(clases.find((c) => c.id_clase === Number(b.dataset.cancelarClase))));
  enlazarSala(clases, reservadas);
}

function enlazarReservar(clases) {
  const esCliente = estado.usuario.rol === "cliente";
  $$("#vista [data-reservar]").forEach((b) => b.onclick = () => {
    const id = Number(b.dataset.reservar);
    if (esCliente) conBoton(b, async () => { await api("POST", "/reservas", { id_clase: id }); avisar("ok", "Cupo reservado", "PostgreSQL bloqueó la clase, validó tu membresía y el cupo."); await recargar(); });
    else modalReservarPara(clases.find((c) => c.id_clase === id));
  });
}

async function cancelarReserva(b) {
  await conBoton(b, async () => {
    await api("PATCH", `/reservas/${b.dataset.cancelar}`, { estado: "cancelada" });
    avisar("ok", "Reserva cancelada", "El cupo quedó libre para otra persona.");
    await recargar();
  });
}

function buscadorSocios(cont, alElegir) {
  const input = $("input[data-buscar]", cont), res = $(".resultados", cont);
  let t;
  const buscar = async () => {
    try {
      const lista = await api("GET", `/socios?limit=200${input.value ? `&q=${encodeURIComponent(input.value)}` : ""}`);
      res.innerHTML = lista.map((s) => `<button type="button" class="fila-socio" data-id="${s.id_socio}" aria-pressed="${s.id_socio === estado.socioSel && res.classList.contains("lista-socios")}"><span class="avatar" aria-hidden="true">${esc(iniciales(s.nombres + " " + s.apellidos))}</span>
        <span><strong>${esc(s.nombres)} ${esc(s.apellidos)}</strong><small>Doc. ${esc(s.documento)}</small></span></button>`).join("") || `<div class="vacio">Sin resultados</div>`;
      $$(".fila-socio", res).forEach((b) => b.onclick = () => { $$(".fila-socio", res).forEach((x) => x.setAttribute("aria-pressed", "false")); b.setAttribute("aria-pressed", "true"); alElegir(Number(b.dataset.id)); });
    } catch (e) { avisarError(e); }
  };
  input.oninput = () => { clearTimeout(t); t = setTimeout(buscar, 250); };
  buscar();
}

function modalReservarPara(c) {
  if (!c) return;
  let elegido = null;
  abrirModal(`Reservar ${c.actividad} · ${hora(c.inicio)}`, `
    <div class="formulario">
      <p class="modal-texto">${chipAct(c.actividad)} ${esc(c.sede)} · ${esc(fecha(c.inicio))} · ${plural(c.cupos_disponibles, "cupo libre", "cupos libres")}</p>
      <label>Buscar socio<input data-buscar placeholder="Nombre o documento"></label>
      <div class="resultados" aria-label="Socios"></div>
      <div class="pie-form"><button class="btn primario" id="btn-ok" disabled>Confirmar reserva</button></div>
    </div>`, (cont, cerrar) => {
    buscadorSocios(cont, (id) => { elegido = id; $("#btn-ok", cont).disabled = false; });
    $("#btn-ok", cont).onclick = (ev) => conBoton(ev.currentTarget, async () => {
      await api("POST", "/reservas", { id_socio: elegido, id_clase: c.id_clase });
      cerrar(); avisar("ok", "Reserva registrada", "sp_reservar_clase validó membresía, cruces y cupo."); await recargar();
    });
  });
}

// confirmación de acciones destructivas: el botón en alerta vive aquí, no en las filas
function confirmar({ titulo, texto, accion, alConfirmar }) {
  abrirModal(titulo, `<form class="formulario"><p class="modal-texto">${texto}</p>
    <div class="pie-form"><button class="btn fantasma" type="button" data-volver>Volver</button><button class="btn peligro" type="submit">${esc(accion)}</button></div></form>`, (cont, cerrar) => {
    $("[data-volver]", cont).onclick = () => cerrar();
    $("form", cont).onsubmit = (ev) => { ev.preventDefault(); conBoton($("button[type=submit]", cont), async () => { await alConfirmar(); cerrar(); }); };
  });
}

function modalCancelarClase(c) {
  abrirModal(`Cancelar ${c.actividad} · ${fecha(c.inicio)} ${hora(c.inicio)}`, `
    <form class="formulario">
      <p class="modal-texto">Se cancelan la clase y sus ${plural(c.reservas_activas, "reserva", "reservas")} en una sola transacción (<span class="mono">sp_cancelar_clase</span>).</p>
      <label>Motivo<input name="motivo" required maxlength="200" placeholder="Ej.: mantenimiento del salón"></label>
      <div class="pie-form"><button class="btn peligro" type="submit">Cancelar clase</button></div></form>`, (cont, cerrar) => {
    $("form", cont).onsubmit = (ev) => { ev.preventDefault(); conBoton($("button[type=submit]", cont), async () => {
      const r = await api("POST", `/clases/${c.id_clase}/cancelar`, { motivo: ev.target.motivo.value });
      cerrar(); avisar("ok", "Clase cancelada", `${r.reservas_canceladas ?? 0} reservas liberadas.`); await recargar();
    }); };
  });
}

// ---------- Cliente: reservas y cuenta
async function vistaReservas() {
  const reservas = await api("GET", "/reservas?limit=500");
  const proximas = reservas.filter((r) => !yaInicio(r.inicio)).sort((a, b) => a.inicio.localeCompare(b.inicio));
  const pasadas = reservas.filter((r) => yaInicio(r.inicio)).sort((a, b) => b.inicio.localeCompare(a.inicio));
  const tabla = (lista, conAccion) => lista.length ? `<div class="desplazable"><table class="tabla"><thead><tr><th>Fecha</th><th>Clase</th><th>Sede</th><th>Estado</th>${conAccion ? '<th><span class="sr">Acciones</span></th>' : ""}</tr></thead><tbody>
    ${lista.map((r) => `<tr><td>${esc(cap(sinPunto(fecha(r.inicio))))} · <span class="num">${hora(r.inicio)}</span></td>
      <td>${chipAct(r.actividad)}</td><td>${esc(r.sede)}</td>
      <td>${insignia(r.estado_clase === "cancelada" ? "cancelada" : r.estado)}</td>
      ${conAccion ? `<td class="der">${r.estado === "confirmada" ? `<button class="btn mini quitar" data-cancelar="${r.id_reserva}">Cancelar</button>` : ""}</td>` : ""}</tr>`).join("")}
    </tbody></table></div>` : `<div class="vacio">Nada por aquí.</div>`;
  $("#vista").innerHTML = `<div class="rej">
    <section class="panel bloque s12" aria-labelledby="t-px"><div class="cab"><h2 id="t-px">Próximas</h2><span class="sub">${proximas.length}</span></div>${tabla(proximas, true)}</section>
    <section class="panel bloque s12" aria-labelledby="t-hi"><div class="cab"><h2 id="t-hi">Historial</h2><span class="sub">${pasadas.length > 40 ? `últimas 40 de ${pasadas.length}` : pasadas.length}</span></div>${tabla(pasadas.slice(0, 40), false)}</section></div>`;
  enlazarComunes();
}

function tablaMembresias(membresias, conCancelar = false) {
  const sinPlan = !membresias.some((m) => ["vigente", "por_vencer", "futura"].includes(m.estado_calculado));
  const ultimaVencida = sinPlan ? membresias.filter((m) => m.estado_calculado === "vencida").sort((a, b) => String(b.fecha_fin).localeCompare(String(a.fecha_fin)))[0] : null;
  return membresias.length ? `<div class="desplazable"><table class="tabla"><thead><tr><th>Plan</th><th>Periodo</th><th>Estado</th><th class="der">Pagado</th><th class="der">Precio hoy</th>${conCancelar ? '<th><span class="sr">Acciones</span></th>' : ""}</tr></thead><tbody>
    ${membresias.map((m) => { const dif = Number(m.precio_acordado) !== Number(m.precio_actual_plan);
      return `<tr><td><strong>${esc(m.plan)}</strong></td><td>${esc(fechaCorta(m.fecha_inicio))} → ${esc(fechaCorta(m.fecha_fin))}</td>
      <td>${m === ultimaVencida ? `<span class="est est-grave">Vencida, sin plan vigente</span>` : insignia(m.estado_calculado)}</td><td class="der"><span class="num">${cop(m.precio_acordado)}</span>${dif ? congeladoTag : ""}</td>
      <td class="der"><span class="num ${dif ? "tachado" : ""}">${cop(m.precio_actual_plan)}</span></td>
      ${conCancelar ? `<td class="der">${["vigente", "por_vencer", "futura"].includes(m.estado_calculado) ? `<button class="btn mini quitar" data-cancelar-membresia="${m.id_membresia}" data-plan="${esc(m.plan)}">Cancelar</button>` : ""}</td>` : ""}</tr>`; }).join("")}
    </tbody></table></div>` : `<div class="vacio">Sin membresías.</div>`;
}
function tablaPagos(pagos) {
  return pagos.length ? `<div class="desplazable"><table class="tabla"><thead><tr><th>Fecha</th><th>Plan</th><th>Método</th><th>Referencia</th><th class="der">Monto</th></tr></thead><tbody>
    ${pagos.map((p) => `<tr><td>${esc(cap(sinPunto(fecha(p.fecha_pago))))}</td><td>${esc(p.plan)}</td><td>${esc(cap(p.metodo))}</td>
      <td class="mono">${esc(p.referencia || "—")}</td><td class="der num">${cop(p.monto)}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="vacio">Sin pagos.</div>`;
}

async function vistaCuenta() {
  const [cuenta, reservas] = await Promise.all([api("GET", "/me/estado-cuenta"), api("GET", "/reservas?limit=500")]);
  $("#vista").innerHTML = `<div class="rej">${planPanel(cuenta, reservas, "s12")}
    <section class="panel bloque s12" aria-labelledby="t-mem"><div class="cab"><h2 id="t-mem">Membresías</h2><span class="sub">${congeladoTag} = precio congelado por el trigger</span></div>${tablaMembresias(cuenta.membresias)}</section>
    <section class="panel bloque s12" aria-labelledby="t-pag"><div class="cab"><h2 id="t-pag">Pagos</h2><span class="sub">total ${cop(cuenta.total_pagado)}</span></div>${tablaPagos(cuenta.pagos)}</section></div>`;
  animarCifras();
}

// ---------- Socios y caja
const SVG_MAS = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3v10M3 8h10"/></svg>';
async function vistaSocios() {
  $("#vista").innerHTML = `<div class="socios-layout">
    <section class="panel bloque" aria-label="Buscar socio"><div class="buscador"><input data-buscar placeholder="Buscar socio…" aria-label="Buscar socio por nombre o documento">
      <button class="btn primario" id="btn-nuevo-socio" title="Registrar socio">${SVG_MAS}<span>Nuevo</span></button></div>
      <div class="resultados lista-socios" aria-label="Socios"></div></section>
    <section id="ficha" class="panel bloque ficha" aria-live="polite"><div class="vacio">Selecciona un socio para ver su estado de cuenta.</div></section></div>`;
  buscadorSocios($("#vista"), (id) => { estado.socioSel = id; fichaSocio(id); });
  $("#btn-nuevo-socio").onclick = modalNuevoSocio;
  if (estado.socioSel) fichaSocio(estado.socioSel);
}

async function fichaSocio(id) {
  const ficha = $("#ficha");
  if (!ficha) return;
  if (!estado.silencioso && !ficha.querySelector(".ficha-cab")) ficha.innerHTML = `<div class="cargando"><span class="giro" aria-hidden="true"></span><span class="sr">Cargando…</span></div>`;
  try {
    const [cuenta, reservas] = await Promise.all([api("GET", `/socios/${id}/estado-cuenta`), api("GET", `/reservas?id_socio=${id}&limit=8`)]);
    if (!$("#ficha")) return;
    const s = cuenta.socio, vig = cuenta.membresias.find((m) => m.id_membresia === cuenta.id_membresia_vigente);
    const esAdmin = estado.usuario.rol === "admin";
    const dp = vig ? discoPlan(vig) : null;
    ficha.innerHTML = `
      <div class="ficha-cab"><span class="avatar" aria-hidden="true">${esc(iniciales(s.nombres + " " + s.apellidos))}</span>
        <div class="datos"><h2>${esc(s.nombres)} ${esc(s.apellidos)}</h2><p>Doc. ${esc(s.documento)} · ${esc(s.email)}</p></div>
        ${vig ? insignia(vig.estado_calculado) : `<span class="est est-grave">Sin membresía vigente</span>`}
        <button class="btn primario" id="btn-cobrar">Cobrar membresía</button></div>
      <div class="ficha-cifras">
        ${discoHTML({ total: dp ? dp.total : 30, usados: dp ? dp.usados : 30, lectura: lecturaHTML(vig ? vig.dias_restantes : 0, "días"), etiqueta: vig ? `${vig.dias_restantes} de ${vig.duracion_dias} días restantes` : "Sin días de plan" })}
        <div><span>Plan actual</span><b class="num">${esc(vig ? vig.plan : "—")}</b><small>${vig ? `hasta el ${esc(fechaLarga(vig.fecha_fin))}` : "renovar para reservar"}</small></div>
        <div><span>Días restantes</span><b class="num">${vig ? vig.dias_restantes : 0}</b><small>${vig ? `de ${vig.duracion_dias}` : ""}</small></div>
        <div><span>Total pagado</span><b class="num">${cop(cuenta.total_pagado)}</b><small>${plural(cuenta.pagos.length, "pago", "pagos")}</small></div>
      </div>
      <h3>Membresías</h3>${tablaMembresias(cuenta.membresias, esAdmin)}
      <h3>Pagos</h3>${tablaPagos(cuenta.pagos)}
      <h3>Últimas reservas</h3>
      ${reservas.length ? `<div class="desplazable"><table class="tabla"><tbody>${reservas.map((r) => `<tr><td>${esc(cap(sinPunto(fecha(r.inicio))))} · <span class="num">${hora(r.inicio)}</span></td><td>${chipAct(r.actividad)}</td><td>${esc(r.sede)}</td><td>${insignia(r.estado)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="vacio">Sin reservas.</div>`}`;
    $("#btn-cobrar").onclick = () => modalCobrar(s);
    $$("[data-cancelar-membresia]", ficha).forEach((b) => b.onclick = () => confirmar({
      titulo: `Cancelar la membresía ${b.dataset.plan} de ${s.nombres}`,
      texto: `Se cancela la membresía y se liberan sus reservas futuras en una sola transacción (<span class="mono">sp_cancelar_membresia</span>).`,
      accion: "Cancelar membresía",
      alConfirmar: async () => {
        const r = await api("POST", `/membresias/${b.dataset.cancelarMembresia}/cancelar`);
        avisar("ok", "Membresía cancelada", `${r.reservas_canceladas} reservas futuras liberadas (sp_cancelar_membresia).`); await fichaSocio(id);
      } }));
  } catch (e) { avisarError(e); if ($("#ficha")) ficha.innerHTML = `<div class="vacio">No se pudo cargar el socio.</div>`; }
}

async function modalCobrar(s) {
  const planes = (await api("GET", "/planes?limit=100")).filter((p) => p.activo).sort((a, b) => a.duracion_dias - b.duracion_dias);
  let plan = null, metodo = "efectivo";
  abrirModal(`Cobrar a ${s.nombres} ${s.apellidos}`, `
    <form class="formulario">
      <div class="planes" role="group" aria-label="Plan">${planes.map((p) => `<button type="button" class="plan" data-plan="${p.id_plan}" aria-pressed="false">
        <span class="dur"><b>${p.duracion_dias}</b><small>días</small></span><strong>${esc(p.nombre)}</strong>
        <span class="precio num">${cop(p.precio)}</span><p>${esc(p.descripcion || "")}</p></button>`).join("")}</div>
      <div><span class="campo" id="lbl-metodo">Método de pago</span><div class="segmentado" id="metodos" role="group" aria-labelledby="lbl-metodo" style="margin-top:7px">${["efectivo", "tarjeta", "transferencia"].map((m) => `<button type="button" data-m="${m}" aria-pressed="${m === metodo}">${cap(m)}</button>`).join("")}</div></div>
      <div class="fila2"><label>Referencia (opcional)<input name="referencia" maxlength="60" placeholder="Voucher o transferencia"></label>
        <label>Inicio (opcional)<input name="fecha_inicio" type="date" title="Vacío: renovación automática"></label></div>
      <p class="nota" style="margin:0">Si dejas el inicio vacío, la base renueva desde el día siguiente al fin de la membresía actual.</p>
      <div class="pie-form"><button class="btn primario" type="submit" disabled>Registrar cobro</button></div></form>`, (cont, cerrar) => {
    const enviar = $("button[type=submit]", cont);
    $$(".plan", cont).forEach((b) => b.onclick = () => { $$(".plan", cont).forEach((x) => x.setAttribute("aria-pressed", "false")); b.setAttribute("aria-pressed", "true"); plan = Number(b.dataset.plan); enviar.disabled = false; });
    $$("#metodos button", cont).forEach((b) => b.onclick = () => { $$("#metodos button", cont).forEach((x) => x.setAttribute("aria-pressed", "false")); b.setAttribute("aria-pressed", "true"); metodo = b.dataset.m; });
    $("form", cont).onsubmit = (ev) => { ev.preventDefault(); conBoton(enviar, async () => {
      const f = ev.target, cuerpo = { id_socio: s.id_socio, id_plan: plan, metodo_pago: metodo };
      if (f.referencia.value.trim()) cuerpo.referencia = f.referencia.value.trim();
      if (f.fecha_inicio.value) cuerpo.fecha_inicio = f.fecha_inicio.value;
      const r = await api("POST", "/membresias", cuerpo);
      cerrar(); avisar("ok", `Cobro registrado: ${cop(r.pago?.monto)}`, `Membresía y pago creados en una transacción (sp_vender_membresia).`);
      await fichaSocio(s.id_socio);
    }); };
  });
}

function modalNuevoSocio() {
  abrirModal("Registrar socio", `
    <form class="formulario">
      <div class="fila2"><label>Nombres<input name="nombres" required maxlength="60"></label><label>Apellidos<input name="apellidos" required maxlength="60"></label></div>
      <div class="fila2"><label>Documento<input name="documento" required maxlength="20"></label><label>Teléfono<input name="telefono" maxlength="20"></label></div>
      <label>Correo<input name="email" type="email" required maxlength="120"></label>
      <div class="pie-form"><button class="btn primario" type="submit">Registrar</button></div></form>`, (cont, cerrar) => {
    $("form", cont).onsubmit = (ev) => { ev.preventDefault(); conBoton($("button[type=submit]", cont), async () => {
      const f = ev.target, cuerpo = { nombres: f.nombres.value.trim(), apellidos: f.apellidos.value.trim(), documento: f.documento.value.trim(), email: f.email.value.trim() };
      if (f.telefono.value.trim()) cuerpo.telefono = f.telefono.value.trim();
      const s = await api("POST", "/socios", cuerpo);
      cerrar(); avisar("ok", "Socio registrado", `${s.nombres} ${s.apellidos} ya puede comprar su membresía.`);
      estado.socioSel = s.id_socio; await recargar();
    }); };
  });
}

// ---------- Asistencia
const SVG_SI = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8.5l3.2 3L13 4.5"/></svg>';
const SVG_NO = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>';
async function vistaAsistencia() {
  estado.diaAsis ??= hoy();
  const clases = (await api("GET", `/clases?fecha=${estado.diaAsis}&estado=programada&limit=500`)).sort((a, b) => a.inicio.localeCompare(b.inicio));
  $("#vista").innerHTML = `<div class="socios-layout">
    <section class="panel bloque" aria-label="Clases del día"><label class="campo">Día<input type="date" id="dia-asis" value="${estado.diaAsis}"></label>
      <div class="lista-socios">${clases.map((c) => `<button class="fila-socio" data-clase="${c.id_clase}" aria-pressed="false">
        <span class="avatar act-disco ${claseAct(c.actividad)}" aria-hidden="true">${esc(c.actividad[0])}</span>
        <span><strong>${esc(c.actividad)} · ${hora(c.inicio)}</strong><small>${esc(sinSede(c.sede))} · ${c.reservas_activas}/${c.cupo_maximo}${yaInicio(c.inicio) ? " · iniciada" : ""}</small></span></button>`).join("") || `<div class="vacio">Sin clases ese día.</div>`}</div></section>
    <section id="lista-asis" class="panel bloque" aria-live="polite"><div class="vacio">Elige una clase para pasar lista.</div></section></div>`;
  $("#dia-asis").onchange = (e) => { estado.diaAsis = e.target.value; estado.claseAsis = null; recargar(); };
  $$("[data-clase]").forEach((b) => b.onclick = () => {
    $$("[data-clase]").forEach((x) => x.setAttribute("aria-pressed", "false")); b.setAttribute("aria-pressed", "true");
    estado.claseAsis = Number(b.dataset.clase);
    return listaAsistencia(clases.find((c) => c.id_clase === estado.claseAsis));
  });
  // Al volver a pintar (p. ej. por un aviso en vivo) se conserva la clase elegida.
  const previa = estado.claseAsis && $(`[data-clase="${estado.claseAsis}"]`);
  if (previa) await previa.onclick();
}
async function listaAsistencia(c) {
  const cont = $("#lista-asis");
  const reservas = (await api("GET", `/reservas?id_clase=${c.id_clase}&limit=200`)).filter((r) => r.estado !== "cancelada");
  const socios = await Promise.all(reservas.map((r) => api("GET", `/socios/${r.id_socio}`).catch(() => null)));
  cont.innerHTML = `<div class="cab"><h2>${chipAct(c.actividad)} ${esc(cap(sinPunto(fecha(c.inicio))))} · ${hora(c.inicio)}</h2><span class="sub">${plural(reservas.length, "inscrito", "inscritos")}</span></div>
    ${yaInicio(c.inicio) ? "" : `<p class="aviso-linea">La clase aún no inicia: la base rechazará marcar asistencia (GY003). Puedes probarlo.</p>`}
    ${reservas.map((r, i) => { const s = socios[i]; const nom = s ? `${s.nombres} ${s.apellidos}` : `Socio ${r.id_socio}`;
      return `<div class="asis-fila"><span class="avatar" aria-hidden="true">${esc(iniciales(nom))}</span>
        <div class="nombre"><strong>${esc(nom)}</strong></div>${insignia(r.estado)}
        <button class="btn mini" data-marcar="${r.id_reserva}" data-e="asistio" aria-label="${esc(nom)}: asistió">${SVG_SI}Asistió</button>
        <button class="btn mini" data-marcar="${r.id_reserva}" data-e="no_asistio" aria-label="${esc(nom)}: no asistió">${SVG_NO}No asistió</button></div>`; }).join("") || `<div class="vacio">Nadie reservó esta clase.</div>`}`;
  $$("[data-marcar]", cont).forEach((b) => b.onclick = () => conBoton(b, async () => {
    await api("PATCH", `/reservas/${b.dataset.marcar}`, { estado: b.dataset.e });
    avisar("ok", "Asistencia registrada", ""); await listaAsistencia(c);
  }));
}

// ---------- Planes (admin)
async function vistaPlanes() {
  const [planes, cuentas] = await Promise.all([api("GET", "/planes?limit=100"), api("GET", "/estado-cuenta?limit=500")]);
  planes.sort((a, b) => a.duracion_dias - b.duracion_dias);
  const grupos = {};
  cuentas.forEach((m) => { const k = `${m.plan}|${m.precio_acordado}`; grupos[k] = (grupos[k] || 0) + 1; });
  $("#vista").innerHTML = `<div class="rej">
    <section class="panel bloque s12" aria-labelledby="t-planes"><div class="cab"><h2 id="t-planes">Planes</h2><span class="sub">${planes.length} en el catálogo</span></div>
      <ul class="planes-lista">${planes.map((p) => `<li class="plan-fila">
        <span class="dur"><b>${p.duracion_dias}</b><small>días</small></span>
        <div><strong>${esc(p.nombre)}</strong><p>${esc(p.descripcion || "")}</p><p>${p.activo ? insignia("activo") : insignia("inactivo")}</p></div>
        <span class="precio num">${cop(p.precio)}</span>
        <form class="plan-edit" data-plan="${p.id_plan}"><input name="precio" type="number" min="50" step="50" value="${Number(p.precio)}" aria-label="Nuevo precio de ${esc(p.nombre)}">
          <button class="btn mini primario" type="submit">Guardar</button></form></li>`).join("")}</ul></section>
    <section class="panel bloque s12" aria-labelledby="t-vend"><div class="cab"><h2 id="t-vend">Membresías vendidas por precio</h2><span class="sub">la prueba del precio congelado</span></div>
      <div class="desplazable"><table class="tabla"><thead><tr><th>Plan</th><th class="der">Precio pagado</th><th class="der">Precio actual</th><th class="der">Membresías</th></tr></thead><tbody>
      ${Object.entries(grupos).sort().map(([k, n]) => { const [plan, precio] = k.split("|"); const act = planes.find((p) => p.nombre === plan)?.precio;
        return `<tr><td>${esc(plan)}</td><td class="der num">${cop(precio)}</td><td class="der"><span class="num ${Number(act) !== Number(precio) ? "tachado" : ""}">${cop(act)}</span></td><td class="der num">${n}</td></tr>`; }).join("")}
      </tbody></table></div>
      <p class="nota">Sube un precio y vuelve: las membresías vendidas conservan lo que se pagó (trigger <span class="mono">trg_membresias_condiciones</span>).</p></section></div>`;
  $$(".plan-edit").forEach((f) => f.onsubmit = (ev) => { ev.preventDefault(); conBoton($("button", f), async () => {
    const p = await api("PATCH", `/planes/${f.dataset.plan}`, { precio: Number(f.precio.value) });
    avisar("ok", `Plan ${p.nombre}: ${cop(p.precio)}`, "Las membresías ya vendidas no cambian."); await recargar();
  }); });
}

// ---------- Usuarios (admin)
async function vistaUsuarios() {
  const usuarios = await api("GET", "/usuarios");
  $("#vista").innerHTML = `<section class="panel bloque" aria-labelledby="t-us"><div class="cab"><h2 id="t-us">Usuarios <span class="sub">${usuarios.length}</span></h2><button class="btn mini primario" id="btn-nuevo-usuario">${SVG_MAS}Nuevo usuario</button></div>
    <div class="desplazable"><table class="tabla"><thead><tr><th>Usuario</th><th>Rol</th><th>Rol de PostgreSQL</th><th>Creado</th><th>Estado</th><th><span class="sr">Acciones</span></th></tr></thead><tbody>
    ${usuarios.map((u) => `<tr><td><strong>${esc(u.login)}</strong></td><td>${esc(ROL_TXT[u.rol])}</td><td class="mono">${ROL_PG[u.rol]}</td>
      <td>${esc(cap(sinPunto(fecha(u.fecha_creacion))))}</td><td>${insignia(u.activo ? "activo" : "inactivo")}</td>
      <td class="der">${u.login === estado.usuario.login ? "" : `<button class="btn mini ${u.activo ? "quitar" : ""}" data-u="${u.id_usuario}" data-a="${!u.activo}" data-login="${esc(u.login)}">${u.activo ? "Desactivar" : "Activar"}</button>`}</td></tr>`).join("")}
    </tbody></table></div></section>`;
  const cambiar = async (b) => {
    await api("PATCH", `/usuarios/${b.dataset.u}`, { activo: b.dataset.a === "true" });
    avisar("ok", b.dataset.a === "true" ? "Usuario activado" : "Usuario desactivado", ""); await recargar();
  };
  $$("[data-u]").forEach((b) => b.onclick = () => b.dataset.a === "true" ? conBoton(b, () => cambiar(b)) : confirmar({
    titulo: `Desactivar a ${b.dataset.login}`,
    texto: `<b>${esc(b.dataset.login)}</b> no podrá iniciar sesión hasta que lo actives de nuevo. Sus datos, reservas y pagos se conservan.`,
    accion: "Desactivar usuario",
    alConfirmar: () => cambiar(b) }));
  $("#btn-nuevo-usuario").onclick = () => {
    let socio = null;
    abrirModal("Nuevo usuario", `<form class="formulario">
      <div class="fila2"><label>Usuario<input name="login" required maxlength="40" pattern="[A-Za-z0-9._\\-]+"></label>
        <label>Contraseña<input name="password" type="password" required minlength="8" maxlength="72"></label></div>
      <label>Rol<select name="rol"><option value="cliente">Cliente</option><option value="recepcion">Recepción</option><option value="admin">Administrador</option></select></label>
      <div id="bloque-socio" class="formulario"><label>Socio asociado<input data-buscar placeholder="Buscar socio"></label><div class="resultados" aria-label="Socios"></div></div>
      <div class="pie-form"><button class="btn primario" type="submit">Crear usuario</button></div></form>`, (cont, cerrar) => {
      const form = $("form", cont);
      buscadorSocios(cont, (id) => { socio = id; });
      form.rol.onchange = () => { $("#bloque-socio", cont).hidden = form.rol.value !== "cliente"; };
      form.onsubmit = (ev) => { ev.preventDefault(); conBoton($("button[type=submit]", cont), async () => {
        const cuerpo = { login: form.login.value.trim(), password: form.password.value, rol: form.rol.value };
        if (cuerpo.rol === "cliente") cuerpo.id_socio = socio;
        await api("POST", "/usuarios", cuerpo);
        cerrar(); avisar("ok", "Usuario creado", "Hash bcrypt generado dentro de PostgreSQL (sp_crear_usuario)."); await recargar();
      }); };
    });
  };
}

function enlazarComunes() {
  $$("#vista [data-ir]").forEach((b) => b.onclick = () => ir(b.dataset.ir));
  $$("#vista [data-cancelar]").forEach((b) => b.onclick = () => cancelarReserva(b));
  $$("#vista [data-socio]").forEach((b) => b.onclick = () => { estado.socioSel = Number(b.dataset.socio); ir("socios"); });
}

// ------------------------------------------------------------------ sesión
const DEMO = [["admin", "admin123", "Administración"], ["recepcion", "recepcion123", "Recepción"], ["ana", "ana12345", "Plan vigente"], ["bruno", "bruno123", "Plan por vencer"], ["carla", "carla123", "Plan vencido"]];

async function iniciarSesion(login, password) {
  return entrar(await api("POST", "/auth/login", { login, password }), login);
}

async function registrarse(f) {
  const d = Object.fromEntries([...new FormData(f)].map(([k, v]) => [k, k === "password" ? v : v.trim()]));
  if (!d.telefono) d.telefono = null;
  const t = await api("POST", "/auth/registro", d);
  await entrar(t, d.login);
  avisar("ok", `Bienvenido a PULSAR, ${d.nombres.split(" ")[0]}`,
    "Tu cuenta quedó guardada en PostgreSQL. Para reservar clases activa una membresía en recepción.");
}

async function entrar(t, login) {
  estado.token = t.access_token;
  estado.usuario = { rol: t.rol, id_socio: t.id_socio, login: login.toLowerCase(), nombre: t.rol === "cliente" ? cap(login.toLowerCase()) : ROL_TXT[t.rol] };
  if (t.rol === "cliente") {
    try { const c = await api("GET", "/me/estado-cuenta"); estado.usuario.nombre = `${c.socio.nombres} ${c.socio.apellidos}`; } catch { /* se usa el login */ }
  }
  sessionStorage.setItem("pulsar_token", estado.token);
  sessionStorage.setItem("pulsar_usuario", JSON.stringify(estado.usuario));
  mostrarApp();
}

function cerrarSesion(mensaje) {
  desconectarVivo();
  estado.token = null; estado.usuario = null; estado.socioSel = null; estado.claseAsis = null;
  sessionStorage.removeItem("pulsar_token"); sessionStorage.removeItem("pulsar_usuario");
  $("#pantalla-app").hidden = true; $("#consola").hidden = true; $("#pantalla-login").hidden = false;
  document.title = "PULSAR Fitness Lab · Reservas y membresías";
  history.replaceState(null, "", location.pathname);
  if (mensaje) avisar("error", "Sesión cerrada", mensaje);
}

function mostrarApp() {
  $("#pantalla-login").hidden = true; $("#pantalla-app").hidden = false; $("#consola").hidden = false;
  const u = estado.usuario;
  $("#usuario-nombre").textContent = u.nombre;
  $("#usuario-rol").textContent = `${ROL_TXT[u.rol]} · ${ROL_PG[u.rol]}`;
  $("#avatar").textContent = iniciales(u.nombre);
  $("#menu").innerHTML = MENUS[u.rol].map(([k, t]) => `<a href="#${k}" data-vista="${k}">${esc(t)}</a>`).join("");
  ir(location.hash.slice(1) || "inicio");
  conectarVivo();
}

// ------------------------------------------------------------------ tiempo real
// Los triggers trg_<tabla>_notificar hacen pg_notify('gym_cambios') al confirmar cada cambio;
// la API escucha con LISTEN y lo reenvía por GET /eventos (Server-Sent Events). Se usa fetch y
// no EventSource porque EventSource no permite enviar el encabezado Authorization.
const vivo = { ctrl: null, espera: 1000, temporizador: null, pendiente: false, propioHasta: 0 };

function indicadorVivo(est, txt) {
  const e = $("#en-vivo");
  e.dataset.estado = est;
  $("#en-vivo-txt").innerHTML = esc(txt).replace(/ · (.*)$/, "<span class=\"listen\"> · $1</span>");
}

async function conectarVivo() {
  desconectarVivo();
  const ctrl = new AbortController();
  vivo.ctrl = ctrl;
  indicadorVivo("conectando", "Conectando…");
  try {
    const res = await fetch("/eventos", { headers: { Authorization: `Bearer ${estado.token}`, Accept: "text/event-stream" }, signal: ctrl.signal, cache: "no-store" });
    if (res.status === 401) { cerrarSesion("Tu sesión expiró. Vuelve a iniciar sesión."); return; }
    if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
    const lector = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = "";
    for (;;) {
      const { value, done } = await lector.read();
      if (done) break;
      buf += value.replace(/\r/g, "");
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const bloque = buf.slice(0, i);
        buf = buf.slice(i + 2);
        let evento = "message", data = "";
        for (const l of bloque.split("\n")) {
          if (l.startsWith("event:")) evento = l.slice(6).trim();
          else if (l.startsWith("data:")) data += l.slice(5).trim();
        }
        if (evento === "listo") { vivo.espera = 1000; indicadorVivo("ok", "En vivo · LISTEN gym_cambios"); }
        else if (evento === "cambio") { try { alCambio(JSON.parse(data)); } catch { /* aviso malformado */ } }
      }
    }
    throw new Error("El flujo terminó");
  } catch {
    if (ctrl.signal.aborted || vivo.ctrl !== ctrl) return;
    indicadorVivo("caido", "Reconectando…");
    setTimeout(() => { if (vivo.ctrl === ctrl && estado.token) conectarVivo(); }, vivo.espera);
    vivo.espera = Math.min(vivo.espera * 2, 15000);
  }
}

function desconectarVivo() {
  const c = vivo.ctrl;
  vivo.ctrl = null;
  c?.abort();
  clearTimeout(vivo.temporizador);
  vivo.pendiente = false;
}

function alCambio(c) {
  registrarNotify(c);
  const pill = $("#en-vivo");
  pill.classList.remove("destello"); void pill.offsetWidth; pill.classList.add("destello");
  if (Date.now() < vivo.propioHasta) return;          // eco de una acción propia: ya se recargó
  clearTimeout(vivo.temporizador);
  vivo.temporizador = setTimeout(refrescoSilencioso, 350);  // agrupa ráfagas (un CALL toca varias tablas)
}

// No se repinta mientras el usuario escribe o tiene un modal abierto: queda pendiente.
const ocupado = () => !$("#modal").hidden || estado.cargando
  || !!document.activeElement?.matches("#vista input, #vista select, #vista textarea");

function refrescoSilencioso() {
  if (!estado.usuario || !estado.vista || !vivo.ctrl) return;
  if (ocupado()) { vivo.pendiente = true; return; }
  vivo.pendiente = false;
  if (estado.vista === "socios") {      // conserva la búsqueda escrita: solo refresca lista y ficha
    $("#vista input[data-buscar]")?.dispatchEvent(new Event("input"));
    if (estado.socioSel) { estado.silencioso = true; fichaSocio(estado.socioSel).finally(() => { estado.silencioso = false; }); }
    return;
  }
  ir(estado.vista, { silencioso: true });
}

// ------------------------------------------------------------------ tema día / noche
// El <head> ya fijó data-tema antes del primer pintado; aquí solo se sincroniza el botón y se guarda la elección.
const CLAVE_TEMA = "pulsar-tema";
const temaGuardado = () => { try { const t = localStorage.getItem(CLAVE_TEMA); return t === "dia" || t === "noche" ? t : null; } catch { return null; } };
const temaSistema = () => (matchMedia("(prefers-color-scheme: light)").matches ? "dia" : "noche");
function aplicarTema(t, { animar = false } = {}) {
  const raiz = document.documentElement;
  if (animar && !reducido()) {
    raiz.classList.add("cambiando-tema");
    clearTimeout(aplicarTema.t);
    aplicarTema.t = setTimeout(() => raiz.classList.remove("cambiando-tema"), 360);
  }
  raiz.dataset.tema = t;
  $('meta[name="theme-color"]')?.setAttribute("content", t === "dia" ? "#f2efe8" : "#141518");
  $$("[data-tema-btn]").forEach((b) => {
    b.setAttribute("aria-pressed", String(t === "dia"));
    b.title = t === "dia" ? "Cambiar a modo noche" : "Cambiar a modo día";
  });
}
function iniciarTema() {
  aplicarTema(document.documentElement.dataset.tema === "dia" ? "dia" : "noche");
  $$("[data-tema-btn]").forEach((b) => b.onclick = () => {
    const t = document.documentElement.dataset.tema === "dia" ? "noche" : "dia";
    try { localStorage.setItem(CLAVE_TEMA, t); } catch { /* sin almacenamiento: dura la sesión */ }
    aplicarTema(t, { animar: true });
  });
  matchMedia("(prefers-color-scheme: light)").addEventListener?.("change", () => { if (!temaGuardado()) aplicarTema(temaSistema(), { animar: true }); });
}

function iniciar() {
  iniciarTema();
  $("#disco-login").innerHTML = discoHTML({ modo: "marca" });
  document.fonts.ready.then(() => requestAnimationFrame(() => centrarRelieve($("#disco-login"))));
  $("#chips-demo").innerHTML = DEMO.map(([l, , d]) => `<button type="button" class="chip" data-l="${l}"><b>${l}</b><small>${d}</small></button>`).join("");
  $$("#chips-demo .chip").forEach((c) => c.onclick = () => {
    const [l, p] = DEMO.find(([x]) => x === c.dataset.l);
    const f = $("#form-login"); f.login.value = l; f.password.value = p; f.requestSubmit();
  });
  $("#form-login").onsubmit = (ev) => {
    ev.preventDefault();
    const f = ev.target, b = $("button[type=submit]", f);
    $("#error-login").textContent = "";
    conBoton(b, () => iniciarSesion(f.login.value.trim(), f.password.value).catch((e) => {
      $("#error-login").textContent = e.status === 401 ? "Usuario o contraseña incorrectos." : e.detalle || "No se pudo iniciar sesión.";
    }));
  };
  const pestanas = $$(".pestanas [role=tab]");
  const elegir = (t, foco = true) => {
    pestanas.forEach((x) => {
      const activa = x === t;
      x.setAttribute("aria-selected", activa);
      x.tabIndex = activa ? 0 : -1;
      $(`#${x.getAttribute("aria-controls")}`).hidden = !activa;
    });
    if (foco) $(`#${t.getAttribute("aria-controls")} input`)?.focus();
  };
  pestanas.forEach((t, i) => {
    t.tabIndex = t.getAttribute("aria-selected") === "true" ? 0 : -1;
    t.onclick = () => elegir(t);
    t.onkeydown = (ev) => {   // flechas entre pestañas (patrón ARIA tabs)
      if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
      ev.preventDefault();
      const s = pestanas[(i + (ev.key === "ArrowRight" ? 1 : -1) + pestanas.length) % pestanas.length];
      elegir(s, false); s.focus();
    };
  });
  $("#form-registro").onsubmit = (ev) => {
    ev.preventDefault();
    const f = ev.target, b = $("button[type=submit]", f);
    $("#error-registro").textContent = "";
    if (!f.reportValidity()) return;
    conBoton(b, () => registrarse(f).catch((e) => {
      $("#error-registro").textContent = e.detalle || "No se pudo crear la cuenta.";
      if (e.codigo) $("#error-registro").insertAdjacentHTML("beforeend", ` <code>${esc(e.codigo)}</code>`);
    }));
  };
  document.addEventListener("focusout", () => { if (vivo.pendiente) setTimeout(refrescoSilencioso, 300); });
  $("#btn-salir").onclick = () => cerrarSesion();
  $("#consola-tirador").onclick = () => {
    const c = $("#consola"); c.classList.toggle("abierta");
    $("#consola-tirador").setAttribute("aria-expanded", c.classList.contains("abierta"));
  };
  window.addEventListener("hashchange", () => { if (estado.usuario && location.hash.slice(1) !== estado.vista) ir(location.hash.slice(1)); });
  const fmtReloj = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  const reloj = () => { const t = new Date(); $("#reloj").textContent = fmtReloj.format(t); $("#reloj").setAttribute("datetime", t.toISOString()); };
  $("#reloj").title = "Hora de Bogotá";
  reloj(); setInterval(reloj, 1000);

  if (estado.token && estado.usuario) {
    api("GET", "/auth/yo").then(mostrarApp).catch(() => cerrarSesion());
  } else {
    $("#pantalla-login").hidden = false;
  }
}

iniciar();
