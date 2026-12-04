// PULSAR Fitness Lab: interfaz web sobre la API del gimnasio.
// Sin frameworks ni dependencias: módulos ES, fetch y SVG. Todos los permisos y reglas
// los aplica PostgreSQL; la interfaz solo refleja lo que la base permite o rechaza.

const ZONA = "America/Bogota";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ------------------------------------------------------------------ formato
const fmtCOP = new Intl.NumberFormat("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const fmtNum = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 1 });
const fmtHora = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, hour: "2-digit", minute: "2-digit", hour12: false });
const fmtFecha = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, weekday: "short", day: "numeric", month: "short" });
const fmtFechaLarga = new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, weekday: "long", day: "numeric", month: "long" });
const fmtDiaISO = new Intl.DateTimeFormat("en-CA", { timeZone: ZONA, year: "numeric", month: "2-digit", day: "2-digit" });
const cop = (v) => fmtCOP.format(Number(v || 0));
const hora = (iso) => fmtHora.format(new Date(iso));
const fecha = (iso) => fmtFecha.format(new Date(iso));
const diaDe = (iso) => fmtDiaISO.format(new Date(iso));
const hoy = () => fmtDiaISO.format(new Date());
const fechaCorta = (d) => fmtFecha.format(new Date(d + "T12:00:00-05:00"));
function sumarDias(diaISO, n) {
  const d = new Date(diaISO + "T12:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
const iniciales = (t) => String(t || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("");
const yaInicio = (iso) => new Date(iso) <= new Date();

// ------------------------------------------------------------------ estado
const estado = {
  token: sessionStorage.getItem("pulsar_token"),
  usuario: JSON.parse(sessionStorage.getItem("pulsar_usuario") || "null"),
  vista: null,
  actividades: null,
  dia: null,
  filtros: { sede: "", actividad: "", conCupo: false },
  socioSel: null,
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

const horaConsola = () => esc(new Date().toLocaleTimeString("es-CO", { hour12: false }));
function agregarConsola(html, clase = "") {
  const lista = $("#consola-lista");
  const li = document.createElement("li");
  if (clase) li.className = clase;
  li.innerHTML = html;
  lista.prepend(li);
  while (lista.children.length > 60) lista.lastChild.remove();
  operaciones++;
  $("#consola-cuenta").textContent = `${operaciones} operaciones`;
}
function registrarConsola({ metodo, ruta, status, ms, codigo, detalle }) {
  const ok = status < 400;
  const rol = estado.usuario ? `SET ROLE ${ROL_PG[estado.usuario.rol]}` : "gym_api (sin rol)";
  agregarConsola(`
    <span class="num">${horaConsola()}</span>
    <span class="m">${esc(metodo)}</span>
    <span class="s ${ok ? "ok" : "err"}">${esc(status)}</span>
    <span>${esc(ruta.split("?")[0])}</span>
    <span class="obj">${esc(objetoBD(metodo, ruta))}</span>
    <span class="rolpg">${esc(rol)} · ${Math.round(ms)} ms</span>
    ${ok ? "" : `<span class="det">${esc(codigo || "")} ${esc(detalle || "")}</span>`}`);
}
function registrarNotify(c) {
  agregarConsola(`
    <span class="num">${horaConsola()}</span>
    <span class="m">NOTIFY</span>
    <span class="s ok">⚡</span>
    <span>${esc(c.tabla)} · ${esc(c.op)}</span>
    <span class="obj">trg_${esc(c.tabla)}_notificar → pg_notify('gym_cambios')</span>
    <span class="rolpg">LISTEN → /eventos${c.id_clase ? ` · clase ${esc(c.id_clase)}` : ""}</span>`, "notify");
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
function avisar(tipo, titulo, texto, codigo) {
  const caja = document.createElement("div");
  caja.className = `aviso ${tipo}`;
  caja.innerHTML = `<span class="icono">${tipo === "ok" ? "✓" : "⚠"}</span>
    <div><strong>${esc(titulo)}</strong><p>${esc(texto || "")} ${codigo ? `<code>${esc(codigo)}</code>` : ""}</p></div>`;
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
  boton.innerHTML = `<span class="giro"></span>`;
  try { return await fn(); }
  catch (e) { avisarError(e); }
  finally { if (boton.isConnected) { boton.disabled = false; boton.innerHTML = html; } }
}

// ------------------------------------------------------------------ modal
function abrirModal(titulo, html, alMontar) {
  const modal = $("#modal");
  $("#modal-titulo").textContent = titulo;
  $("#modal-cuerpo").innerHTML = html;
  modal.hidden = false;
  const cerrar = () => {
    modal.hidden = true; $("#modal-cuerpo").innerHTML = ""; document.removeEventListener("keydown", tecla);
    if (vivo.pendiente) setTimeout(refrescoSilencioso, 400);   // cambios que llegaron con el modal abierto
  };
  const tecla = (ev) => { if (ev.key === "Escape") cerrar(); };
  document.addEventListener("keydown", tecla);
  $("#modal-cerrar").onclick = cerrar;
  modal.onclick = (ev) => { if (ev.target === modal) cerrar(); };
  alMontar?.($("#modal-cuerpo"), cerrar);
  setTimeout(() => $("#modal-cuerpo input, #modal-cuerpo select, #modal-cuerpo button")?.focus(), 30);
  return cerrar;
}

// ------------------------------------------------------------------ piezas visuales
function anillo(pct, centroHTML, clase = "") {
  const r = 32, c = 2 * Math.PI * r;
  const off = c * (1 - Math.min(Math.max(pct, 0), 1));
  return `<div class="anillo ${clase}">
    <svg viewBox="0 0 78 78"><circle class="pista" cx="39" cy="39" r="${r}"/>
      <circle class="arco" cx="39" cy="39" r="${r}" stroke-dasharray="${c}" stroke-dashoffset="${c}" data-off="${off}"/></svg>
    <div class="centro">${centroHTML}</div></div>`;
}
function animarAnillos(raiz = document) {
  requestAnimationFrame(() => requestAnimationFrame(() => {
    $$(".arco[data-off]", raiz).forEach((a) => { a.style.strokeDashoffset = a.dataset.off; });
    $$(".relleno[data-w]", raiz).forEach((b) => { b.style.width = b.dataset.w; });
  }));
}
const ESTADOS = {
  vigente: ["e-ok", "Vigente"], por_vencer: ["e-aviso", "Por vencer"], vencida: ["e-grave", "Vencida"],
  futura: ["e-info", "Futura"], cancelada: ["e-neutro", "Cancelada"], confirmada: ["e-info", "Confirmada"],
  asistio: ["e-ok", "Asistió"], no_asistio: ["e-grave", "No asistió"], programada: ["e-ok", "Programada"],
  activo: ["e-ok", "Activo"], inactivo: ["e-neutro", "Inactivo"],
};
const insignia = (k) => { const [c, t] = ESTADOS[k] || ["e-neutro", k]; return `<span class="estado ${c}">${esc(t)}</span>`; };

async function colorActividad(nombre) {
  if (!estado.actividades) {
    const acts = await api("GET", "/actividades?limit=100");
    estado.actividades = acts.sort((a, b) => a.id_actividad - b.id_actividad).map((a) => a.nombre);
  }
  const i = estado.actividades.indexOf(nombre);
  return `var(--act-${(i < 0 ? 0 : i % 5) + 1})`;
}
async function mapaColores() {
  await colorActividad("");
  return Object.fromEntries(estado.actividades.map((n, i) => [n, `var(--act-${(i % 5) + 1})`]));
}

const ICONOS = {
  inicio: '<path d="M3 11l9-8 9 8v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
  clases: '<rect x="3" y="4" width="18" height="17" rx="3"/><path d="M3 9h18M8 2v4M16 2v4"/>',
  reservas: '<path d="M9 11l3 3 8-8"/><path d="M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9"/>',
  cuenta: '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M2 10h20M6 15h4"/>',
  socios: '<circle cx="9" cy="8" r="4"/><path d="M1 21c0-4 4-6 8-6s8 2 8 6M17 4a4 4 0 0 1 0 8M23 21c0-3-2-5-5-5.6"/>',
  asistencia: '<path d="M4 12l5 5L20 6"/>',
  planes: '<path d="M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z"/>',
  usuarios: '<rect x="3" y="11" width="18" height="11" rx="3"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
};
const icono = (k) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONOS[k]}</svg>`;

// ------------------------------------------------------------------ vistas
const MENUS = {
  cliente: [["inicio", "Mi panel"], ["clases", "Clases"], ["reservas", "Mis reservas"], ["cuenta", "Mi cuenta"]],
  recepcion: [["inicio", "Recepción"], ["clases", "Clases"], ["socios", "Socios y caja"], ["asistencia", "Asistencia"]],
  admin: [["inicio", "Panel"], ["clases", "Clases"], ["socios", "Socios y caja"], ["asistencia", "Asistencia"], ["planes", "Planes y precios"], ["usuarios", "Usuarios"]],
};

const VISTAS = {
  inicio: { titulo: () => estado.usuario.rol === "cliente" ? `Hola, ${estado.usuario.nombre.split(" ")[0]}` : estado.usuario.rol === "admin" ? "Panel de control" : "Recepción",
            sub: () => cap(fmtFechaLarga.format(new Date())),
            render: () => (estado.usuario.rol === "cliente" ? inicioCliente() : estado.usuario.rol === "admin" ? inicioAdmin() : inicioRecepcion()) },
  clases: { titulo: () => "Clases", sub: () => "Ocupación en tiempo real desde la vista vw_ocupacion_clases", render: () => vistaClases() },
  reservas: { titulo: () => "Mis reservas", sub: () => "Solo ves las tuyas: Row Level Security filtra el resto", render: () => vistaReservas() },
  cuenta: { titulo: () => "Mi cuenta", sub: () => "Membresías, precios congelados y pagos", render: () => vistaCuenta() },
  socios: { titulo: () => "Socios y caja", sub: () => "Estado de cuenta, cobros y registro de socios", render: () => vistaSocios() },
  asistencia: { titulo: () => "Asistencia", sub: () => "Marca quién asistió una vez que la clase haya iniciado", render: () => vistaAsistencia() },
  planes: { titulo: () => "Planes y precios", sub: () => "Cambiar un precio no altera las membresías ya vendidas", render: () => vistaPlanes() },
  usuarios: { titulo: () => "Usuarios", sub: () => "Contraseñas con bcrypt generadas dentro de la base", render: () => vistaUsuarios() },
};
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

async function ir(vista, { silencioso = false } = {}) {
  const permitidas = MENUS[estado.usuario.rol].map(([k]) => k);
  if (!permitidas.includes(vista)) vista = "inicio";
  estado.vista = vista;
  if (location.hash !== `#${vista}`) history.replaceState(null, "", `#${vista}`);
  $$("#menu button").forEach((b) => { if (b.dataset.vista === vista) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
  const v = VISTAS[vista];
  $("#titulo-vista").textContent = v.titulo();
  $("#subtitulo-vista").textContent = v.sub();
  const cont = $("#vista");
  estado.cargando = true;
  if (silencioso) {
    // Refresco por NOTIFY: sin spinner ni animaciones, conservando el scroll.
    const scroll = [document.scrollingElement, $(".principal"), cont].map((el) => [el, el?.scrollTop || 0]);
    cont.classList.add("sin-animacion");
    try { await v.render(); } catch (e) { console.warn("Refresco en vivo fallido", e); }
    scroll.forEach(([el, y]) => { if (el) el.scrollTop = y; });
    setTimeout(() => cont.classList.remove("sin-animacion"), 120);
  } else {
    cont.style.animation = "none"; void cont.offsetWidth; cont.style.animation = "";
    cont.innerHTML = `<div class="vacio"><span class="giro" style="display:inline-block;width:22px;height:22px;border:2px solid var(--cian);border-right-color:transparent;border-radius:50%;animation:girar .7s linear infinite"></span></div>`;
    try { await v.render(); }
    catch (e) { avisarError(e); cont.innerHTML = `<div class="tarjeta vacio">No se pudo cargar esta sección.</div>`; }
  }
  estado.cargando = false;
  if (vivo.pendiente) setTimeout(refrescoSilencioso, 200);
}
const recargar = () => ir(estado.vista);

// ---------- Cliente: panel
async function membresiaHero(cuenta) {
  const vig = cuenta.membresias.find((m) => m.id_membresia === cuenta.id_membresia_vigente);
  if (!vig) {
    return `<div class="tarjeta membresia-hero">${anillo(0, "<b>0</b><small>días</small>", "grande")}
      <div><span class="estado e-grave">Sin membresía vigente</span>
      <h2 style="margin:12px 0 6px">Activa tu plan para reservar</h2>
      <p style="color:var(--texto-2);margin:0">La base rechaza reservas sin membresía vigente en la fecha de la clase (error GY002). Acércate a recepción para renovarla.</p></div></div>`;
  }
  const pct = vig.dias_restantes / vig.duracion_dias;
  const congelado = Number(vig.precio_acordado) !== Number(vig.precio_actual_plan);
  return `<div class="tarjeta membresia-hero">
    ${anillo(pct, `<b class="num">${vig.dias_restantes}</b><small>días</small>`, "grande")}
    <div>
      ${insignia(vig.estado_calculado)}
      <h2 style="margin:12px 0 4px">Plan ${esc(vig.plan)}</h2>
      <p style="color:var(--texto-2);margin:0">Del ${esc(fechaCorta(vig.fecha_inicio))} al ${esc(fechaCorta(vig.fecha_fin))}</p>
      <div class="dato-lista">
        <div><span>Pagaste</span><b>${cop(vig.precio_acordado)}</b></div>
        <div><span>Precio actual del plan</span><b class="${congelado ? "" : ""}">${cop(vig.precio_actual_plan)}</b></div>
        <div><span>Saldo</span><b>${cop(vig.saldo_pendiente)}</b></div>
      </div>
      ${congelado ? `<p style="font-size:13px;color:var(--texto-2);margin:12px 0 0">🔒 Tu precio quedó congelado al comprar (trigger <span class="mono">trg_membresias_condiciones</span>).</p>` : ""}
    </div></div>`;
}

async function inicioCliente() {
  const [cuenta, reservas] = await Promise.all([api("GET", "/me/estado-cuenta"), api("GET", "/reservas?limit=500")]);
  const proximas = reservas.filter((r) => r.estado === "confirmada" && !yaInicio(r.inicio)).sort((a, b) => a.inicio.localeCompare(b.inicio));
  const asistidas = reservas.filter((r) => r.estado === "asistio").length;
  const colores = await mapaColores();
  $("#vista").innerHTML = `
    <div class="dos-col">
      <div class="pila">${await membresiaHero(cuenta)}
        <div class="tarjeta"><h3>Próximas clases <small>${proximas.length} reservadas</small></h3>
          ${proximas.length ? `<div class="desplazable"><table class="tabla"><tbody>${proximas.slice(0, 6).map((r) => `
            <tr><td><span class="etiqueta-act" style="--act:${colores[r.actividad]}">${esc(r.actividad)}</span></td>
            <td>${esc(fecha(r.inicio))} · <span class="mono">${hora(r.inicio)}</span></td><td>${esc(r.sede)}</td>
            <td class="der"><button class="btn mini peligro" data-cancelar="${r.id_reserva}">Cancelar</button></td></tr>`).join("")}</tbody></table></div>`
          : `<div class="vacio">No tienes clases reservadas.<br><br><button class="btn primario" data-ir="clases">Explorar clases</button></div>`}
        </div></div>
      <div class="pila">
        <div class="tarjeta kpi"><div class="etiqueta">Clases asistidas</div><div class="valor">${asistidas}</div><div class="pie">historial completo</div></div>
        <div class="tarjeta kpi"><div class="etiqueta">Total invertido</div><div class="valor">${cop(cuenta.total_pagado)}</div><div class="pie">${cuenta.pagos.length} pagos registrados</div></div>
        <div class="tarjeta"><h3>Reglas que te protegen</h3>
          <ul style="margin:0;padding-left:18px;color:var(--texto-2);font-size:14px;display:grid;gap:8px">
            <li>Si dos personas piden el último cupo a la vez, solo una lo obtiene (<span class="mono">FOR UPDATE</span>).</li>
            <li>No puedes tener dos clases que se crucen (GY004).</li>
            <li>Tus datos solo los ves tú: Row Level Security.</li></ul></div>
      </div></div>`;
  enlazarComunes();
  animarAnillos();
}

// ---------- Recepción: panel
async function inicioRecepcion() {
  const d = hoy();
  const [clases, cuentas, pagos] = await Promise.all([
    api("GET", `/clases?fecha=${d}&limit=500`), api("GET", "/estado-cuenta?limit=500"), api("GET", "/pagos?limit=500")]);
  const porVencer = cuentas.filter((m) => m.estado_calculado === "por_vencer").sort((a, b) => a.dias_restantes - b.dias_restantes);
  const cobrosHoy = pagos.filter((p) => diaDe(p.fecha_pago) === d);
  const reservasHoy = clases.reduce((s, c) => s + c.reservas_activas, 0);
  const colores = await mapaColores();
  $("#vista").innerHTML = `
    <div class="rejilla-kpi">
      ${kpi("Clases hoy", clases.filter((c) => c.estado === "programada").length, "programadas en todas las sedes")}
      ${kpi("Reservas hoy", reservasHoy, "cupos ocupados")}
      ${kpi("Cobros de hoy", cop(cobrosHoy.reduce((s, p) => s + Number(p.monto), 0)), `${cobrosHoy.length} pagos`)}
      ${kpi("Por vencer", porVencer.length, "membresías en ≤ 7 días")}
    </div>
    <div class="dos-col">
      ${tarjetaClasesDia(clases, colores)}
      ${tarjetaPorVencer(porVencer)}
    </div>`;
  enlazarComunes();
  animarAnillos();
}
const kpi = (etq, val, pie) => `<div class="tarjeta kpi"><div class="etiqueta">${esc(etq)}</div><div class="valor">${typeof val === "number" ? val : esc(val)}</div><div class="pie">${esc(pie)}</div></div>`;
function tarjetaClasesDia(clases, colores) {
  return `<div class="tarjeta"><h3>Clases de hoy <small>${clases.length}</small></h3>
    ${clases.length ? `<div class="desplazable"><table class="tabla"><thead><tr><th>Hora</th><th>Clase</th><th>Sede</th><th>Ocupación</th></tr></thead><tbody>
    ${clases.map((c) => `<tr><td class="mono">${hora(c.inicio)}</td>
      <td><span class="etiqueta-act" style="--act:${colores[c.actividad]}">${esc(c.actividad)}</span></td><td>${esc(c.sede)}</td>
      <td>${c.estado === "cancelada" ? insignia("cancelada") : `<span class="num">${c.reservas_activas}/${c.cupo_maximo}</span> · ${fmtNum.format(c.porcentaje_ocupacion)} %`}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="vacio">No hay clases hoy.</div>`}</div>`;
}
function tarjetaPorVencer(lista) {
  return `<div class="tarjeta"><h3>Membresías por vencer <small>renovar a tiempo</small></h3>
    ${lista.length ? lista.map((m) => `<div class="asis-fila"><div class="avatar" style="width:34px;height:34px;font-size:12px;border-radius:10px">${esc(iniciales(m.socio))}</div>
      <div class="nombre"><strong>${esc(m.socio)}</strong><br><small style="color:var(--texto-3)">${esc(m.plan)} · vence ${esc(fechaCorta(m.fecha_fin))}</small></div>
      <span class="estado e-aviso">${m.dias_restantes} d</span>
      <button class="btn mini" data-socio="${m.id_socio}">Cobrar</button></div>`).join("")
    : `<div class="vacio">Ninguna membresía vence esta semana.</div>`}</div>`;
}

// ---------- Admin: panel
async function inicioAdmin() {
  const d = hoy();
  const [socios, cuentas, pagos, semana] = await Promise.all([
    api("GET", "/socios?limit=500"), api("GET", "/estado-cuenta?limit=500"), api("GET", "/pagos?limit=500"),
    api("GET", `/clases?desde=${d}&hasta=${sumarDias(d, 6)}&estado=programada&limit=500`)]);
  const vigentes = cuentas.filter((m) => ["vigente", "por_vencer"].includes(m.estado_calculado));
  const porVencer = cuentas.filter((m) => m.estado_calculado === "por_vencer").sort((a, b) => a.dias_restantes - b.dias_restantes);
  const mes = d.slice(0, 7);
  const ingresosMes = pagos.filter((p) => diaDe(p.fecha_pago).startsWith(mes)).reduce((s, p) => s + Number(p.monto), 0);
  const cupos = semana.reduce((s, c) => s + c.cupo_maximo, 0), ocup = semana.reduce((s, c) => s + c.reservas_activas, 0);
  // Ingresos de los últimos 6 meses
  const meses = [];
  for (let i = 5; i >= 0; i--) { const f = new Date(d + "T12:00:00Z"); f.setUTCDate(1); f.setUTCMonth(f.getUTCMonth() - i); meses.push(f.toISOString().slice(0, 7)); }
  const serie = meses.map((m) => ({ mes: m, total: pagos.filter((p) => diaDe(p.fecha_pago).startsWith(m)).reduce((s, p) => s + Number(p.monto), 0) }));
  // Ocupación por actividad en la semana
  const colores = await mapaColores();
  const porAct = {};
  semana.forEach((c) => { porAct[c.actividad] ??= { r: 0, c: 0 }; porAct[c.actividad].r += c.reservas_activas; porAct[c.actividad].c += c.cupo_maximo; });
  const clasesHoy = semana.filter((c) => diaDe(c.inicio) === d);

  $("#vista").innerHTML = `
    <div class="rejilla-kpi">
      ${kpi("Socios activos", socios.filter((s) => s.activo).length, `${socios.length} registrados`)}
      ${kpi("Membresías vigentes", vigentes.length, `${porVencer.length} por vencer esta semana`)}
      ${kpi("Ingresos del mes", cop(ingresosMes), cap(new Intl.DateTimeFormat("es-CO", { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(mes + "-15T12:00:00Z"))))}
      ${kpi("Ocupación 7 días", `${cupos ? fmtNum.format((100 * ocup) / cupos) : 0} %`, `${ocup} de ${cupos} cupos · ${semana.length} clases`)}
    </div>
    <div class="dos-col">
      <div class="tarjeta"><h3>Ingresos por mes <small>suma de pagos, COP</small></h3>${graficoBarras(serie)}</div>
      <div class="tarjeta"><h3>Ocupación por actividad <small>próximos 7 días</small></h3>
        <div class="barras-h">${Object.entries(porAct).sort((a, b) => b[1].r / b[1].c - a[1].r / a[1].c).map(([n, v]) => {
          const p = v.c ? (100 * v.r) / v.c : 0;
          return `<div class="fila" style="--act:${colores[n]}"><span class="etiqueta-act">${esc(n)}</span>
            <div class="pistah"><div class="relleno" data-w="${p}%"></div></div><span class="num der">${fmtNum.format(p)} %</span></div>`; }).join("") || `<div class="vacio">Sin clases programadas.</div>`}
        </div></div>
    </div>
    <div class="dos-col" style="margin-top:16px">${tarjetaClasesDia(clasesHoy, colores)}${tarjetaPorVencer(porVencer)}</div>`;
  enlazarGrafico();
  enlazarComunes();
  animarAnillos();
}

function graficoBarras(serie) {
  const W = 560, H = 220, pi = 56, ps = 12, pinf = 28;
  const max = Math.max(...serie.map((s) => s.total), 1);
  const paso = niceStep(max / 4);
  const tope = Math.ceil(max / paso) * paso;
  const ancho = (W - pi - 10) / serie.length;
  const bw = Math.min(46, ancho * 0.56);
  const y = (v) => ps + (H - ps - pinf) * (1 - v / tope);
  const fmtCorto = (v) => (v >= 1e6 ? `${fmtNum.format(v / 1e6)} M` : v >= 1e3 ? `${Math.round(v / 1e3)} k` : String(v));
  const etqMes = (m) => new Intl.DateTimeFormat("es-CO", { month: "short", timeZone: "UTC" }).format(new Date(m + "-15T12:00:00Z")).replace(".", "");
  let guias = "";
  for (let v = 0; v <= tope; v += paso) guias += `<line class="guia" x1="${pi}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text class="eje" x="${pi - 8}" y="${y(v) + 4}" text-anchor="end">${fmtCorto(v)}</text>`;
  const barras = serie.map((s, i) => {
    const x = pi + i * ancho + (ancho - bw) / 2, yt = y(s.total), base = y(0), h = Math.max(base - yt, 0);
    const r = Math.min(4, h);
    const d = h > 0 ? `M${x},${base} V${yt + r} Q${x},${yt} ${x + r},${yt} H${x + bw - r} Q${x + bw},${yt} ${x + bw},${yt + r} V${base} Z` : "";
    return `<rect class="hit" x="${pi + i * ancho}" y="${ps}" width="${ancho}" height="${H - ps - pinf}" data-i="${i}"/>
      <path class="barra-g ${i === serie.length - 1 ? "actual" : ""}" d="${d}"/>
      <text class="eje" x="${x + bw / 2}" y="${H - 8}" text-anchor="middle">${esc(etqMes(s.mes))}</text>`;
  }).join("");
  return `<div class="grafico" data-serie='${esc(JSON.stringify(serie))}'>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Ingresos por mes">
      <defs><linearGradient id="grad-barra" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#22d3ee"/><stop offset="1" stop-color="#a78bfa"/></linearGradient></defs>
      ${guias}${barras}</svg><div class="tooltip" hidden></div></div>
    <details style="margin-top:8px;font-size:13px;color:var(--texto-2)"><summary style="cursor:pointer">Ver como tabla</summary>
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
  const colores = await mapaColores();
  const reservadas = Object.fromEntries(mias.map((r) => [r.id_clase, r.id_reserva]));
  const f = estado.filtros;
  const visibles = clases.filter((c) => (!f.sede || c.sede === f.sede) && (!f.actividad || c.actividad === f.actividad) && (!f.conCupo || c.cupos_disponibles > 0));
  const dias = Array.from({ length: 7 }, (_, i) => sumarDias(hoy(), i));
  const fmtD = new Intl.DateTimeFormat("es-CO", { weekday: "short", timeZone: "UTC" });

  $("#vista").innerHTML = `
    <div class="herramientas">
      <div class="dias" role="group" aria-label="Día">${dias.map((d, i) => `<button class="dia" data-dia="${d}" aria-pressed="${d === estado.dia}">
        <span>${i === 0 ? "Hoy" : i === 1 ? "Mañana" : esc(fmtD.format(new Date(d + "T12:00:00Z")).replace(".", ""))}</span><b>${Number(d.slice(8))}</b></button>`).join("")}</div>
      <div class="filtros">
        <select id="f-sede" aria-label="Sede"><option value="">Todas las sedes</option>${sedes.filter((s) => s.activa).map((s) => `<option ${s.nombre === f.sede ? "selected" : ""}>${esc(s.nombre)}</option>`).join("")}</select>
        <select id="f-act" aria-label="Actividad"><option value="">Todas las actividades</option>${estado.actividades.map((a) => `<option ${a === f.actividad ? "selected" : ""}>${esc(a)}</option>`).join("")}</select>
        <div class="segmentado"><button id="f-cupo" aria-pressed="${f.conCupo}">Con cupo</button></div>
      </div>
    </div>
    ${visibles.length ? `<div class="clases">${visibles.map((c) => tarjetaClase(c, colores[c.actividad], reservadas[c.id_clase])).join("")}</div>`
      : `<div class="tarjeta vacio">No hay clases con esos filtros este día.</div>`}`;

  $$(".dia").forEach((b) => b.onclick = () => { estado.dia = b.dataset.dia; recargar(); });
  $("#f-sede").onchange = (e) => { f.sede = e.target.value; recargar(); };
  $("#f-act").onchange = (e) => { f.actividad = e.target.value; recargar(); };
  $("#f-cupo").onclick = () => { f.conCupo = !f.conCupo; recargar(); };
  $$("[data-reservar]").forEach((b) => b.onclick = () => {
    const id = Number(b.dataset.reservar);
    if (esCliente) conBoton(b, async () => { await api("POST", "/reservas", { id_clase: id }); avisar("ok", "¡Cupo reservado!", "PostgreSQL bloqueó la clase, validó tu membresía y el cupo."); await recargar(); });
    else modalReservarPara(clases.find((c) => c.id_clase === id));
  });
  $$("[data-cancelar]").forEach((b) => b.onclick = () => cancelarReserva(b));
  $$("[data-cancelar-clase]").forEach((b) => b.onclick = () => modalCancelarClase(clases.find((c) => c.id_clase === Number(b.dataset.cancelarClase))));
  animarAnillos();
}

function tarjetaClase(c, color, idReserva) {
  const pasada = yaInicio(c.inicio), cancelada = c.estado === "cancelada", llena = c.cupos_disponibles <= 0;
  const pct = c.cupo_maximo ? c.reservas_activas / c.cupo_maximo : 0;
  const rol = estado.usuario.rol;
  let acciones = "";
  if (cancelada) acciones = insignia("cancelada");
  else if (rol === "cliente") {
    acciones = idReserva
      ? `<span class="estado e-info">Reservada</span>${pasada ? "" : `<button class="btn mini peligro" data-cancelar="${idReserva}">Cancelar</button>`}`
      : `<span class="estado ${llena ? "e-grave" : pasada ? "e-neutro" : "e-ok"}">${llena ? "Llena" : pasada ? "Finalizada" : `${c.cupos_disponibles} libres`}</span>
         <button class="btn mini primario" data-reservar="${c.id_clase}" ${pasada ? "disabled" : ""}>Reservar</button>`;
  } else {
    acciones = `<span class="estado ${llena ? "e-grave" : "e-ok"}">${llena ? "Llena" : `${c.cupos_disponibles} libres`}</span>
      ${pasada ? "" : `<button class="btn mini" data-reservar="${c.id_clase}">Reservar para…</button>`}
      ${rol === "admin" && !pasada ? `<button class="btn mini peligro" data-cancelar-clase="${c.id_clase}">Cancelar clase</button>` : ""}`;
  }
  return `<article class="clase ${cancelada ? "cancelada" : ""}" style="--act:${color}">
    <div><span class="etiqueta-act">${esc(c.actividad)} · ${esc(c.intensidad)}</span>
      <h4>${esc(c.actividad)}</h4>
      <div class="hora">${hora(c.inicio)} – ${hora(c.fin)}</div>
      <div class="meta"><span>👤 ${esc(c.instructor)}</span><span>📍 ${esc(c.sede)}, ${esc(c.ciudad)}</span></div></div>
    ${anillo(pct, `<b class="num">${c.reservas_activas}/${c.cupo_maximo}</b><small>${fmtNum.format(c.porcentaje_ocupacion)}%</small>`)}
    <div class="acciones">${acciones}</div></article>`;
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
      res.innerHTML = lista.map((s) => `<button type="button" class="fila-socio" data-id="${s.id_socio}"><div class="avatar">${esc(iniciales(s.nombres + " " + s.apellidos))}</div>
        <div><strong>${esc(s.nombres)} ${esc(s.apellidos)}</strong><small>Doc. ${esc(s.documento)}</small></div></button>`).join("") || `<div class="vacio">Sin resultados</div>`;
      $$(".fila-socio", res).forEach((b) => b.onclick = () => { $$(".fila-socio", res).forEach((x) => x.setAttribute("aria-pressed", "false")); b.setAttribute("aria-pressed", "true"); alElegir(Number(b.dataset.id)); });
    } catch (e) { avisarError(e); }
  };
  input.oninput = () => { clearTimeout(t); t = setTimeout(buscar, 250); };
  buscar();
}

function modalReservarPara(c) {
  let elegido = null;
  abrirModal(`Reservar ${c.actividad} · ${hora(c.inicio)}`, `
    <div class="formulario">
      <p style="margin:0;color:var(--texto-2);font-size:14px">${esc(c.sede)} · ${esc(fecha(c.inicio))} · ${c.cupos_disponibles} cupos libres</p>
      <label>Buscar socio<input data-buscar placeholder="Nombre o documento"></label>
      <div class="resultados"></div>
      <div class="pie-form"><button class="btn primario" id="btn-ok" disabled>Confirmar reserva</button></div>
    </div>`, (cont, cerrar) => {
    buscadorSocios(cont, (id) => { elegido = id; $("#btn-ok", cont).disabled = false; });
    $("#btn-ok", cont).onclick = (ev) => conBoton(ev.currentTarget, async () => {
      await api("POST", "/reservas", { id_socio: elegido, id_clase: c.id_clase });
      cerrar(); avisar("ok", "Reserva registrada", "sp_reservar_clase validó membresía, cruces y cupo."); await recargar();
    });
  });
}

function modalCancelarClase(c) {
  abrirModal(`Cancelar ${c.actividad} · ${fecha(c.inicio)} ${hora(c.inicio)}`, `
    <form class="formulario">
      <p style="margin:0;color:var(--texto-2);font-size:14px">Se cancelan la clase y sus ${c.reservas_activas} reservas en una sola transacción (<span class="mono">sp_cancelar_clase</span>).</p>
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
  const [reservas, colores] = await Promise.all([api("GET", "/reservas?limit=500"), mapaColores()]);
  const proximas = reservas.filter((r) => !yaInicio(r.inicio)).sort((a, b) => a.inicio.localeCompare(b.inicio));
  const pasadas = reservas.filter((r) => yaInicio(r.inicio));
  const tabla = (lista, conAccion) => lista.length ? `<div class="desplazable"><table class="tabla"><thead><tr><th>Fecha</th><th>Clase</th><th>Sede</th><th>Estado</th><th></th></tr></thead><tbody>
    ${lista.map((r) => `<tr><td>${esc(fecha(r.inicio))} · <span class="mono">${hora(r.inicio)}</span></td>
      <td><span class="etiqueta-act" style="--act:${colores[r.actividad]}">${esc(r.actividad)}</span></td><td>${esc(r.sede)}</td>
      <td>${insignia(r.estado_clase === "cancelada" ? "cancelada" : r.estado)}</td>
      <td class="der">${conAccion && r.estado === "confirmada" ? `<button class="btn mini peligro" data-cancelar="${r.id_reserva}">Cancelar</button>` : ""}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="vacio">Nada por aquí.</div>`;
  $("#vista").innerHTML = `<div class="pila">
    <div class="tarjeta"><h3>Próximas <small>${proximas.length}</small></h3>${tabla(proximas, true)}</div>
    <div class="tarjeta"><h3>Historial <small>${pasadas.length}</small></h3>${tabla(pasadas.slice(0, 40), false)}</div></div>`;
  enlazarComunes();
}

function tablaMembresias(membresias, conCancelar = false) {
  return membresias.length ? `<div class="desplazable"><table class="tabla"><thead><tr><th>Plan</th><th>Periodo</th><th>Estado</th><th class="der">Pagado</th><th class="der">Precio hoy</th><th></th></tr></thead><tbody>
    ${membresias.map((m) => { const dif = Number(m.precio_acordado) !== Number(m.precio_actual_plan);
      return `<tr><td><strong>${esc(m.plan)}</strong></td><td>${esc(fechaCorta(m.fecha_inicio))} → ${esc(fechaCorta(m.fecha_fin))}</td>
      <td>${insignia(m.estado_calculado)}</td><td class="der num">${cop(m.precio_acordado)}${dif ? " 🔒" : ""}</td>
      <td class="der num ${dif ? "tachado" : ""}">${cop(m.precio_actual_plan)}</td>
      <td class="der">${conCancelar && ["vigente", "por_vencer", "futura"].includes(m.estado_calculado) ? `<button class="btn mini peligro" data-cancelar-membresia="${m.id_membresia}">Cancelar</button>` : ""}</td></tr>`; }).join("")}
    </tbody></table></div>` : `<div class="vacio">Sin membresías.</div>`;
}
function tablaPagos(pagos) {
  return pagos.length ? `<div class="desplazable"><table class="tabla"><thead><tr><th>Fecha</th><th>Plan</th><th>Método</th><th>Referencia</th><th class="der">Monto</th></tr></thead><tbody>
    ${pagos.map((p) => `<tr><td>${esc(fecha(p.fecha_pago))}</td><td>${esc(p.plan)}</td><td style="text-transform:capitalize">${esc(p.metodo)}</td>
      <td class="mono" style="font-size:12px">${esc(p.referencia || "—")}</td><td class="der num">${cop(p.monto)}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="vacio">Sin pagos.</div>`;
}

async function vistaCuenta() {
  const cuenta = await api("GET", "/me/estado-cuenta");
  $("#vista").innerHTML = `<div class="pila">${await membresiaHero(cuenta)}
    <div class="tarjeta"><h3>Membresías <small>🔒 = precio congelado por el trigger</small></h3>${tablaMembresias(cuenta.membresias)}</div>
    <div class="tarjeta"><h3>Pagos <small>total ${cop(cuenta.total_pagado)}</small></h3>${tablaPagos(cuenta.pagos)}</div></div>`;
  animarAnillos();
}

// ---------- Socios y caja
async function vistaSocios() {
  $("#vista").innerHTML = `<div class="socios-layout">
    <div class="tarjeta"><div style="display:flex;gap:8px"><input data-buscar placeholder="Buscar socio…" style="flex:1" aria-label="Buscar socio">
      <button class="btn primario" id="btn-nuevo-socio" title="Registrar socio">＋</button></div>
      <div class="resultados lista-socios"></div></div>
    <div id="ficha" class="tarjeta"><div class="vacio">Selecciona un socio para ver su estado de cuenta.</div></div></div>`;
  buscadorSocios($("#vista"), (id) => { estado.socioSel = id; fichaSocio(id); });
  $("#btn-nuevo-socio").onclick = modalNuevoSocio;
  if (estado.socioSel) fichaSocio(estado.socioSel);
}

async function fichaSocio(id) {
  const ficha = $("#ficha");
  if (!ficha) return;
  ficha.innerHTML = `<div class="vacio">Cargando…</div>`;
  try {
    const [cuenta, reservas] = await Promise.all([api("GET", `/socios/${id}/estado-cuenta`), api("GET", `/reservas?id_socio=${id}&limit=8`)]);
    const s = cuenta.socio, vig = cuenta.membresias.find((m) => m.id_membresia === cuenta.id_membresia_vigente);
    const esAdmin = estado.usuario.rol === "admin";
    ficha.innerHTML = `
      <div class="ficha-cab"><div class="avatar">${esc(iniciales(s.nombres + " " + s.apellidos))}</div>
        <div class="datos"><h2>${esc(s.nombres)} ${esc(s.apellidos)}</h2><p>Doc. ${esc(s.documento)} · ${esc(s.email)}</p></div>
        ${vig ? insignia(vig.estado_calculado) : `<span class="estado e-grave">Sin membresía vigente</span>`}
        <button class="btn primario" id="btn-cobrar">💳 Cobrar membresía</button></div>
      <div class="rejilla-kpi">
        ${kpi("Plan actual", vig ? vig.plan : "—", vig ? `hasta ${fechaCorta(vig.fecha_fin)}` : "renovar para reservar")}
        ${kpi("Días restantes", vig ? vig.dias_restantes : 0, vig ? `de ${vig.duracion_dias}` : "")}
        ${kpi("Total pagado", cop(cuenta.total_pagado), `${cuenta.pagos.length} pagos`)}
      </div>
      <h3 style="margin:8px 0 10px;font-size:15px">Membresías</h3>${tablaMembresias(cuenta.membresias, esAdmin)}
      <h3 style="margin:22px 0 10px;font-size:15px">Pagos</h3>${tablaPagos(cuenta.pagos)}
      <h3 style="margin:22px 0 10px;font-size:15px">Últimas reservas</h3>
      ${reservas.length ? `<div class="desplazable"><table class="tabla"><tbody>${reservas.map((r) => `<tr><td>${esc(fecha(r.inicio))} · <span class="mono">${hora(r.inicio)}</span></td><td>${esc(r.actividad)}</td><td>${esc(r.sede)}</td><td>${insignia(r.estado)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="vacio">Sin reservas.</div>`}`;
    $("#btn-cobrar").onclick = () => modalCobrar(s);
    $$("[data-cancelar-membresia]", ficha).forEach((b) => b.onclick = () => conBoton(b, async () => {
      const r = await api("POST", `/membresias/${b.dataset.cancelarMembresia}/cancelar`);
      avisar("ok", "Membresía cancelada", `${r.reservas_canceladas} reservas futuras liberadas (sp_cancelar_membresia).`); await fichaSocio(id);
    }));
  } catch (e) { avisarError(e); ficha.innerHTML = `<div class="vacio">No se pudo cargar el socio.</div>`; }
}

async function modalCobrar(s) {
  const planes = (await api("GET", "/planes?limit=100")).filter((p) => p.activo).sort((a, b) => a.duracion_dias - b.duracion_dias);
  let plan = null, metodo = "efectivo";
  abrirModal(`Cobrar a ${s.nombres} ${s.apellidos}`, `
    <form class="formulario">
      <div class="planes">${planes.map((p) => `<button type="button" class="plan" data-plan="${p.id_plan}" aria-pressed="false">
        <span class="etiqueta-act" style="--act:var(--cian)">${p.duracion_dias} días</span><strong>${esc(p.nombre)}</strong>
        <span class="precio">${cop(p.precio)}</span><p>${esc(p.descripcion || "")}</p></button>`).join("")}</div>
      <label>Método de pago<div class="segmentado" id="metodos">${["efectivo", "tarjeta", "transferencia"].map((m) => `<button type="button" data-m="${m}" aria-pressed="${m === metodo}" style="text-transform:capitalize">${m}</button>`).join("")}</div></label>
      <div class="fila2"><label>Referencia (opcional)<input name="referencia" maxlength="60" placeholder="Voucher o transferencia"></label>
        <label>Inicio (opcional)<input name="fecha_inicio" type="date" title="Vacío: renovación automática"></label></div>
      <p style="margin:0;font-size:12px;color:var(--texto-3)">Si dejas el inicio vacío, la base renueva desde el día siguiente al fin de la membresía actual.</p>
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
async function vistaAsistencia() {
  estado.diaAsis ??= hoy();
  const [clases, colores] = await Promise.all([api("GET", `/clases?fecha=${estado.diaAsis}&estado=programada&limit=500`), mapaColores()]);
  $("#vista").innerHTML = `<div class="socios-layout">
    <div class="tarjeta"><label>Día<input type="date" id="dia-asis" value="${estado.diaAsis}"></label>
      <div class="lista-socios">${clases.map((c) => `<button class="fila-socio" data-clase="${c.id_clase}" style="--act:${colores[c.actividad]}">
        <div class="avatar" style="background:var(--act)">${esc(c.actividad[0])}</div>
        <div><strong>${esc(c.actividad)} · ${hora(c.inicio)}</strong><small>${esc(c.sede)} · ${c.reservas_activas}/${c.cupo_maximo} ${yaInicio(c.inicio) ? "· iniciada" : ""}</small></div></button>`).join("") || `<div class="vacio">Sin clases ese día.</div>`}</div></div>
    <div id="lista-asis" class="tarjeta"><div class="vacio">Elige una clase para pasar lista.</div></div></div>`;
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
  cont.innerHTML = `<h3>${esc(c.actividad)} · ${esc(fecha(c.inicio))} ${hora(c.inicio)} <small>${reservas.length} inscritos</small></h3>
    ${yaInicio(c.inicio) ? "" : `<p style="margin:0 0 10px;font-size:13px;color:var(--aviso)">La clase aún no inicia: la base rechazará marcar asistencia (GY003). Puedes probarlo.</p>`}
    ${reservas.map((r, i) => { const s = socios[i]; const nom = s ? `${s.nombres} ${s.apellidos}` : `Socio ${r.id_socio}`;
      return `<div class="asis-fila"><div class="avatar" style="width:34px;height:34px;font-size:12px;border-radius:10px">${esc(iniciales(nom))}</div>
        <div class="nombre"><strong>${esc(nom)}</strong></div>${insignia(r.estado)}
        <button class="btn mini" data-marcar="${r.id_reserva}" data-e="asistio">✓ Asistió</button>
        <button class="btn mini" data-marcar="${r.id_reserva}" data-e="no_asistio">✕ No asistió</button></div>`; }).join("") || `<div class="vacio">Nadie reservó esta clase.</div>`}`;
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
  $("#vista").innerHTML = `
    <div class="planes" style="margin-bottom:16px">${planes.map((p) => `<div class="plan" style="cursor:default">
      <span class="etiqueta-act" style="--act:var(--violeta)">${p.duracion_dias} días · ${p.activo ? "activo" : "inactivo"}</span>
      <strong>${esc(p.nombre)}</strong><span class="precio">${cop(p.precio)}</span><p>${esc(p.descripcion || "")}</p>
      <form class="plan-edit" data-plan="${p.id_plan}"><input name="precio" type="number" min="50" step="50" value="${Number(p.precio)}" aria-label="Nuevo precio de ${esc(p.nombre)}">
        <button class="btn mini primario" type="submit">Guardar</button></form></div>`).join("")}</div>
    <div class="tarjeta"><h3>Membresías vendidas por precio <small>la prueba del precio congelado</small></h3>
      <div class="desplazable"><table class="tabla"><thead><tr><th>Plan</th><th class="der">Precio pagado</th><th class="der">Precio actual</th><th class="der">Membresías</th></tr></thead><tbody>
      ${Object.entries(grupos).sort().map(([k, n]) => { const [plan, precio] = k.split("|"); const act = planes.find((p) => p.nombre === plan)?.precio;
        return `<tr><td>${esc(plan)}</td><td class="der num">${cop(precio)}</td><td class="der num ${Number(act) !== Number(precio) ? "tachado" : ""}">${cop(act)}</td><td class="der num">${n}</td></tr>`; }).join("")}
      </tbody></table></div>
      <p style="margin:12px 0 0;font-size:13px;color:var(--texto-2)">Sube un precio y vuelve: las membresías vendidas conservan lo que se pagó (trigger <span class="mono">trg_membresias_condiciones</span>).</p></div>`;
  $$(".plan-edit").forEach((f) => f.onsubmit = (ev) => { ev.preventDefault(); conBoton($("button", f), async () => {
    const p = await api("PATCH", `/planes/${f.dataset.plan}`, { precio: Number(f.precio.value) });
    avisar("ok", `Plan ${p.nombre}: ${cop(p.precio)}`, "Las membresías ya vendidas no cambian."); await recargar();
  }); });
}

// ---------- Usuarios (admin)
async function vistaUsuarios() {
  const usuarios = await api("GET", "/usuarios");
  $("#vista").innerHTML = `<div class="tarjeta"><h3>Usuarios <button class="btn mini primario" id="btn-nuevo-usuario">＋ Nuevo usuario</button></h3>
    <div class="desplazable"><table class="tabla"><thead><tr><th>Usuario</th><th>Rol</th><th>Rol de PostgreSQL</th><th>Creado</th><th>Estado</th><th></th></tr></thead><tbody>
    ${usuarios.map((u) => `<tr><td><strong>${esc(u.login)}</strong></td><td>${esc(ROL_TXT[u.rol])}</td><td class="mono" style="font-size:12px;color:var(--violeta)">${ROL_PG[u.rol]}</td>
      <td>${esc(fecha(u.fecha_creacion))}</td><td>${insignia(u.activo ? "activo" : "inactivo")}</td>
      <td class="der">${u.login === estado.usuario.login ? "" : `<button class="btn mini ${u.activo ? "peligro" : ""}" data-u="${u.id_usuario}" data-a="${!u.activo}">${u.activo ? "Desactivar" : "Activar"}</button>`}</td></tr>`).join("")}
    </tbody></table></div></div>`;
  $$("[data-u]").forEach((b) => b.onclick = () => conBoton(b, async () => {
    await api("PATCH", `/usuarios/${b.dataset.u}`, { activo: b.dataset.a === "true" });
    avisar("ok", "Usuario actualizado", ""); await recargar();
  }));
  $("#btn-nuevo-usuario").onclick = () => {
    let socio = null;
    abrirModal("Nuevo usuario", `<form class="formulario">
      <div class="fila2"><label>Usuario<input name="login" required maxlength="40" pattern="[A-Za-z0-9._-]+"></label>
        <label>Contraseña<input name="password" type="password" required minlength="8" maxlength="72"></label></div>
      <label>Rol<select name="rol"><option value="cliente">Cliente</option><option value="recepcion">Recepción</option><option value="admin">Administrador</option></select></label>
      <div id="bloque-socio"><label>Socio asociado<input data-buscar placeholder="Buscar socio"></label><div class="resultados" style="margin-top:8px"></div></div>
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
  $$("[data-ir]").forEach((b) => b.onclick = () => ir(b.dataset.ir));
  $$("[data-cancelar]").forEach((b) => b.onclick = () => cancelarReserva(b));
  $$("[data-socio]").forEach((b) => b.onclick = () => { estado.socioSel = Number(b.dataset.socio); ir("socios"); });
}

// ------------------------------------------------------------------ sesión
const DEMO = [["admin", "admin123", "Administrador"], ["recepcion", "recepcion123", "Recepción"], ["ana", "ana12345", "Cliente vigente"], ["bruno", "bruno123", "Cliente por vencer"], ["carla", "carla123", "Cliente vencida"]];

async function iniciarSesion(login, password) {
  return entrar(await api("POST", "/auth/login", { login, password }), login);
}

async function registrarse(f) {
  const d = Object.fromEntries([...new FormData(f)].map(([k, v]) => [k, k === "password" ? v : v.trim()]));
  if (!d.telefono) d.telefono = null;
  const t = await api("POST", "/auth/registro", d);
  await entrar(t, d.login);
  avisar("ok", `¡Bienvenido a PULSAR, ${d.nombres.split(" ")[0]}!`,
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
  history.replaceState(null, "", location.pathname);
  if (mensaje) avisar("error", "Sesión cerrada", mensaje);
}

function mostrarApp() {
  $("#pantalla-login").hidden = true; $("#pantalla-app").hidden = false; $("#consola").hidden = false;
  const u = estado.usuario;
  $("#usuario-nombre").textContent = u.nombre;
  $("#usuario-rol").textContent = `${ROL_TXT[u.rol]} · ${ROL_PG[u.rol]}`;
  $("#avatar").textContent = iniciales(u.nombre);
  $("#menu").innerHTML = MENUS[u.rol].map(([k, t]) => `<button data-vista="${k}">${icono(k)}<span>${esc(t)}</span></button>`).join("");
  $$("#menu button").forEach((b) => b.onclick = () => ir(b.dataset.vista));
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
  $("#en-vivo-txt").textContent = txt;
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
    if (estado.socioSel) fichaSocio(estado.socioSel);
    return;
  }
  ir(estado.vista, { silencioso: true });
}

function iniciar() {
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
  $$(".pestanas [role=tab]").forEach((t) => t.onclick = () => {
    $$(".pestanas [role=tab]").forEach((x) => {
      const activa = x === t;
      x.setAttribute("aria-selected", activa);
      $(`#${x.getAttribute("aria-controls")}`).hidden = !activa;
    });
    $(`#${t.getAttribute("aria-controls")} input`)?.focus();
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
  const reloj = () => { $("#reloj").textContent = `${new Intl.DateTimeFormat("es-CO", { timeZone: ZONA, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).format(new Date())} BOG`; };
  reloj(); setInterval(reloj, 1000);

  if (estado.token && estado.usuario) {
    api("GET", "/auth/yo").then(mostrarApp).catch(() => cerrarSesion());
  } else {
    $("#pantalla-login").hidden = false;
  }
}

// Gradiente para el anillo grande de la membresía.
document.body.insertAdjacentHTML("beforeend", `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
  <linearGradient id="grad-anillo" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#22d3ee"/><stop offset="1" stop-color="#a78bfa"/></linearGradient></defs></svg>`);
iniciar();
