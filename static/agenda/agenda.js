/* O calendário de /agenda/ (28/12/2026): semana e próximo compromisso no topo, filtro por tipo, busca e os compromissos do
   Google da própria pessoa. As janelas (criar, editar, detalhe, convites) continuam no script de calendar.html. */
(() => {
  "use strict";
  const $ = s => document.querySelector(s), app = $("#agApp");
  if (!app) return;
  const calmo = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  const TIPOS = [["event", "Evento", "#ea580c", "fa-calendar"], ["meeting", "Reunião", "#16a34a", "fa-users"], ["call", "Chamada", "#2563eb", "fa-video"],
    ["task", "Tarefa", "#9333ea", "fa-list-check"], ["reminder", "Lembrete", "#ca8a04", "fa-bell"], ["block", "Bloqueio", "#6b7280", "fa-ban"], ["google", "Google", "#4285f4", "fa-brands fa-google"]];
  const ICONE = Object.fromEntries(TIPOS.map(t => [t[0], t[3]]));
  const DIA = 86400000, temGoogle = !!app.dataset.google && !VIEWING_USER_ID;
  const zero = d => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };
  const chaveDia = d => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
  const hora = d => d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  const limpo = s => (s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
  const memoria = { ler(c, v) { try { return JSON.parse(localStorage.getItem(c)) ?? v; } catch (e) { return v; } }, gravar(c, v) { try { localStorage.setItem(c, JSON.stringify(v)); } catch (e) { /* sem espaço: só não lembra */ } } };
  const guardados = memoria.ler("agendaOcultos", []);
  let ocultos = new Set(Array.isArray(guardados) ? guardados : []), termo = "", proximos = [], direcao = 1;

  const cor = c => /^#[0-9a-f]{6}$/i.test(c || "") ? c : "#ea580c";
  const fundo = c => { const n = parseInt(cor(c).slice(1), 16); return `rgba(${n >> 16}, ${n >> 8 & 255}, ${n & 255}, ${document.documentElement.classList.contains("dark") ? .26 : .13})`; };
  const tipoDe = p => (p && p.event_type) || "block";
  // "2026-12-28" é o dia daqui, não a meia-noite de Londres.
  const data = (v, diaTodo) => diaTodo ? new Date(String(v).slice(0, 10) + "T00:00:00") : new Date(v);

  /* ---- buscas ---- */
  const busca = async url => { const r = await fetch(url, { credentials: "same-origin" }); if (!r.ok) throw new Error(r.status); return r.json(); };
  const periodo = (a, b) => `?start=${encodeURIComponent(a)}&end=${encodeURIComponent(b)}`;
  const doPortal = (a, b) => busca(API_EVENTS + periodo(a, b) + (VIEWING_USER_ID ? `&user_id=${VIEWING_USER_ID}` : ""));
  async function doGoogle(a, b) {
    if (!temGoogle) return [];
    let r;
    try { r = await busca(app.dataset.urlGoogle + periodo(a, b)); } catch (e) { r = { eventos: [], aviso: "Não deu para buscar os compromissos do Google agora." }; }
    const aviso = $("#agGoogleAviso");
    if (aviso) {
      aviso.hidden = !r.aviso;
      aviso.textContent = r.aviso || "";
      if (r.reconectar) aviso.insertAdjacentHTML("beforeend", ' <a href="" style="font-weight:800;text-decoration:underline">Atualizar a página</a>');
    }
    return r.eventos || [];
  }

  /* ---- calendário ---- */
  const passa = e => !ocultos.has(tipoDe(e.extendedProps)) && (!termo || limpo(`${e.title} ${e.extendedProps.location || ""}`).includes(termo));
  function filtrar() {
    calendar.getEvents().forEach(e => { const d = passa(e) ? "auto" : "none"; if (e.display !== d) e.setProp("display", d); });
    chips();
    topo();
  }
  function chips() {
    const conta = {}, v = calendar.view;
    calendar.getEvents().forEach(e => { if (e.start < v.currentEnd && (e.end || e.start) >= v.currentStart) conta[tipoDe(e.extendedProps)] = (conta[tipoDe(e.extendedProps)] || 0) + 1; });
    $("#agChips").innerHTML = TIPOS.filter(t => t[0] !== "google" || temGoogle).map(([t, nome, c]) =>
      `<button type="button" class="ag-chip" data-ag-tipo="${t}" aria-pressed="${!ocultos.has(t)}" style="--c: ${c}"><i></i>${nome}<em>${conta[t] || 0}</em></button>`).join("");
  }
  const largo = () => window.innerWidth >= 768;
  const vistas = ["dayGridMonth", "timeGridWeek", "timeGridDay", "listWeek"], ultima = memoria.ler("agendaVista", "");

  function montar() {
    if (!window.FullCalendar) {
      $("#calendar").innerHTML = '<div class="ag-livre"><i class="fas fa-triangle-exclamation"></i>O calendário não carregou. Confira a internet e atualize a página.</div>';
      return;
    }
    calendar = new FullCalendar.Calendar($("#calendar"), {
      locale: "pt-br", headerToolbar: false, initialView: largo() ? (vistas.includes(ultima) ? ultima : "dayGridMonth") : "listWeek",
      nowIndicator: true, navLinks: true, editable: !VIEWING_USER_ID, selectable: !VIEWING_USER_ID, selectMirror: true, longPressDelay: 350,
      dayMaxEvents: 3, moreLinkText: n => `mais ${n}`, firstDay: 0, slotMinTime: "06:00:00", slotMaxTime: "22:00:00", scrollTime: "08:00:00", allDayText: "Dia todo", noEventsText: "Nada marcado neste período",
      height: "auto", eventTimeFormat: { hour: "2-digit", minute: "2-digit" }, slotLabelFormat: { hour: "2-digit", minute: "2-digit" }, displayEventEnd: false,
      eventSources: [
        { events: (i, bom, ruim) => doPortal(i.startStr, i.endStr).then(l => bom(l.map(e => e.title === undefined ? { ...e, title: "Ocupado", color: "#6b7280", editable: false } : { ...e, editable: !VIEWING_USER_ID && !!e.extendedProps.is_owner })), ruim) },
        ...(temGoogle ? [{ events: (i, bom, ruim) => doGoogle(i.startStr, i.endStr).then(bom, ruim) }] : []),
      ],
      loading: sim => { $("#agCarregando").hidden = !sim; if (!sim) setTimeout(() => { filtrar(); clipes(); }, 0); },
      eventDataTransform: e => ({ ...e, display: passa({ title: e.title, extendedProps: e.extendedProps || {} }) ? "auto" : "none" }),
      eventSourceFailure: () => notifyUser("Não deu para carregar os compromissos agora.", "error"),
      eventClassNames: a => ["ag-ev", ...((a.event.end || a.event.start) < new Date() ? ["ag-passou"] : [])],
      eventDidMount: a => { const c = cor(a.event.backgroundColor || a.backgroundColor); a.el.style.setProperty("--evc", c); a.el.style.setProperty("--evf", fundo(c)); },
      eventContent: a => {
        const cx = document.createElement("div"), ic = document.createElement("i"), b = document.createElement("b");
        cx.className = "ag-ev-txt";
        ic.className = `fas ${ICONE[tipoDe(a.event.extendedProps)] || "fa-calendar"}`;
        if (tipoDe(a.event.extendedProps) === "google") ic.className = "fab fa-google";
        b.textContent = a.event.title;
        cx.append(ic);
        const h = document.createElement("small"), grade = a.view.type.startsWith("timeGrid");
        h.textContent = a.event.allDay ? "" : a.timeText;
        if (grade) cx.append(b, ...(h.textContent ? [h] : [])); else cx.append(...(h.textContent ? [h] : []), b);   // na semana e no dia o título vem primeiro
        return { domNodes: [cx] };
      },
      datesSet: i => {
        $("#agTitulo").textContent = i.view.title;
        document.querySelectorAll("[data-ag-vista]").forEach(b => { const sim = b.dataset.agVista === i.view.type; b.classList.toggle("ativo", sim); b.setAttribute("aria-pressed", sim); });
        const hoje = new Date();
        $('[data-ag-ir="today"]').disabled = hoje >= i.view.currentStart && hoje < i.view.currentEnd;
        if (largo()) memoria.gravar("agendaVista", i.view.type);
        marcarDia();
        carregarAnexos(i.view.activeStart, i.view.activeEnd);
        const t = $("#agTela");
        t.classList.remove("troca"); void t.offsetWidth; t.style.setProperty("--ag-lado", `${direcao * 16}px`); t.classList.add("troca");
      },
      select: i => { openCreateModal(i.allDay ? i.startStr.slice(0, 10) + "T09:00" : i.startStr, i.allDay ? fimDaSelecao(i) : i.endStr, i.allDay && i.end - i.start > DIA * 1.5); calendar.unselect(); },
      eventClick: i => { i.jsEvent.preventDefault(); esconderDica(); if (i.event.id) showEventDetail(i.event); },
      eventDrop: i => updateEventDates(i.event, i.revert).then(topo),
      eventResize: i => updateEventDates(i.event, i.revert).then(topo),
      eventMouseEnter: i => dica(i.event, i.el), eventMouseLeave: esconderDica, eventDragStart: esconderDica,
    });
    calendar.render();
    chips();
  }
  // Tocar num dia abre 9h–10h nele; arrastar por vários dias marca "dia inteiro" até o último.
  function fimDaSelecao(i) {
    if (i.end - i.start <= DIA * 1.5) return i.startStr.slice(0, 10) + "T10:00";
    const f = new Date(i.end.getTime() - 60000);
    return `${f.getFullYear()}-${String(f.getMonth() + 1).padStart(2, "0")}-${String(f.getDate()).padStart(2, "0")}T18:00`;
  }

  /* ---- dica ao passar o mouse ---- */
  function dica(e, el) {
    const d = $("#agDica");
    if (!window.matchMedia("(hover: hover)").matches || !e.start) return;
    const quando = e.allDay ? "Dia inteiro" : hora(e.start) + (e.end ? ` às ${hora(e.end)}` : "");
    d.innerHTML = `<b>${escapeHtml(e.title)}</b><span>${quando}${e.extendedProps.type_display ? " · " + escapeHtml(e.extendedProps.type_display) : ""}</span>${e.extendedProps.location ? `<span>${escapeHtml(e.extendedProps.location)}</span>` : ""}`;
    d.hidden = false;
    const r = el.getBoundingClientRect(), t = d.getBoundingClientRect();
    d.style.left = Math.max(8, Math.min(r.left, innerWidth - t.width - 8)) + "px";
    d.style.top = (r.top - t.height - 8 > 8 ? r.top - t.height - 8 : r.bottom + 8) + "px";
  }
  function esconderDica() { $("#agDica").hidden = true; }
  addEventListener("scroll", esconderDica, { passive: true });

  /* ---- topo: semana, próximo compromisso e lista ---- */
  const normal = e => ({ ...e, ini: data(e.start, e.allDay), fim: data(e.end || e.start, e.allDay), p: e.extendedProps || {} });
  const noDia = (e, d) => e.ini < new Date(d.getTime() + DIA) && (e.fim > d || (+e.ini === +e.fim && e.ini >= d));
  let pedido = 0;
  async function carregarProximos() {
    const meu = ++pedido, ini = zero(new Date()), fim = new Date(ini.getTime() + 15 * DIA);
    ini.setDate(ini.getDate() - ini.getDay());
    try {
      const partes = await Promise.all([doPortal(ini.toISOString(), fim.toISOString()), doGoogle(ini.toISOString(), fim.toISOString())]);
      if (meu !== pedido) return;
      proximos = partes.flat().map(e => normal(e.title === undefined ? { ...e, title: "Ocupado" } : e)).sort((a, b) => a.ini - b.ini);
      topo();
    } catch (e) {
      if (meu === pedido) $("#agProximos").innerHTML = '<li class="ag-livre">Não deu para carregar agora.</li>';
    }
  }
  function falta(ms) {
    const m = Math.round(ms / 60000);
    if (m < 1) return "agora";
    if (m < 60) return `em ${m} min`;
    const h = Math.floor(m / 60), r = m % 60;
    return h < 24 ? `em ${h}h${r ? String(r).padStart(2, "0") : ""}` : `em ${Math.round(h / 24)} dia${Math.round(h / 24) > 1 ? "s" : ""}`;
  }
  const nomeDia = d => { const n = Math.round((zero(d) - zero(new Date())) / DIA); return n <= 0 ? "Hoje" : n === 1 ? "Amanhã" : d.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" }).replace(/^./, x => x.toUpperCase()); };
  const entrar = e => /^(https?:\/\/|\/(?!\/))/i.test(e.p.link || "") ? e.p.link : "";

  function semana() {
    const base = zero(new Date()), cx = $("#agSemana");
    base.setDate(base.getDate() - base.getDay());
    cx.innerHTML = [...Array(7)].map((_, i) => {
      const d = new Date(base); d.setDate(d.getDate() + i);
      const n = proximos.filter(e => !ocultos.has(tipoDe(e.p)) && noDia(e, d)).length;
      return `<button type="button" class="ag-dia${+d === +zero(new Date()) ? " hoje" : ""}" data-ag-dia="${d.getTime()}" aria-label="${d.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" })}: ${n} compromisso${n === 1 ? "" : "s"}">
        <small>${d.toLocaleDateString("pt-BR", { weekday: "short" }).replace(".", "")}</small><b>${d.getDate()}</b><span class="ag-pontos">${"<i></i>".repeat(Math.min(n, 4))}</span></button>`;
    }).join("");
    marcarDia();
  }
  function marcarDia() {
    const umDia = window.calendar0 && window.calendar0.view.type === "timeGridDay" ? chaveDia(window.calendar0.getDate()) : "";
    document.querySelectorAll("[data-ag-dia]").forEach(b => b.classList.toggle("escolhido", chaveDia(new Date(+b.dataset.agDia)) === umDia));
  }
  function topo() {
    const agora = new Date(), hoje = zero(agora), meus = proximos.filter(e => !ocultos.has(tipoDe(e.p)));
    const deHoje = meus.filter(e => noDia(e, hoje)), abertos = meus.filter(e => e.fim > agora);
    const prox = abertos.find(e => !e.allDay && e.ini > agora) || null, agoraMesmo = abertos.find(e => !e.allDay && e.ini <= agora && tipoDe(e.p) !== "block") || null;
    const dataHoje = agora.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" }).replace(/^./, x => x.toUpperCase());
    const restam = deHoje.filter(e => e.fim > agora).length;
    $("#agFrase").textContent = `${dataHoje}. ` + (!deHoje.length ? "Nada marcado para hoje." : !restam ? "Os compromissos de hoje já terminaram." : `${restam === 1 ? "Falta 1 compromisso" : `Faltam ${restam} compromissos`} hoje.`);
    semana();
    const cx = $("#agProximo"), e = agoraMesmo || prox;
    cx.hidden = !e;
    if (e) cx.innerHTML = `<small>${agoraMesmo ? "Acontecendo agora" : "Próximo, " + falta(e.ini - agora)}</small><b title="${escapeHtml(e.title).replace(/"/g, "&quot;")}">${escapeHtml(e.title)}</b>
      <div class="ag-proximo-pe"><span>${agoraMesmo ? "até " + hora(e.fim) : `${nomeDia(e.ini)}, ${hora(e.ini)}`}</span>${entrar(e) ? `<a href="${escapeHtml(entrar(e)).replace(/"/g, "&quot;")}" target="_blank" rel="noopener">Entrar</a>` : ""}</div>`;
    let dia = "";
    $("#agProximos").innerHTML = abertos.slice(0, 7).map(x => {
      const nd = nomeDia(x.ini < hoje ? hoje : x.ini), titulo = nd !== dia ? `<li class="dia">${nd}</li>` : "";
      dia = nd;
      return `${titulo}<li><button type="button" class="ag-item" data-ag-evento="${escapeHtml(String(x.id || ""))}" style="--evc: ${cor(x.color)}"><time>${x.allDay ? "Dia todo" : hora(x.ini)}</time><span><b>${escapeHtml(x.title)}</b><small>${escapeHtml(x.p.location || x.p.type_display || "")}</small></span></button></li>`;
    }).join("") || '<li class="ag-livre"><i class="fas fa-mug-hot"></i>Nada marcado nos próximos dias.</li>';
  }

  /* ---- detalhe do compromisso do Google (não passa pelo servidor de novo) ---- */
  window.mostrarDoGoogle = e => {
    const p = e.extendedProps || e.p || {}, ini = e.ini || e.start, fim = e.fim || e.end || ini;
    const ultimo = new Date(fim.getTime() - (e.allDay ? DIA : 0)), dia = d => d.toLocaleDateString("pt-BR");
    const quando = e.allDay ? dia(ini) + (ultimo > ini ? ` a ${dia(ultimo)}` : "") + " (dia inteiro)" : `${dia(ini)}, ${hora(ini)} às ${hora(fim)}`;
    const linha = (ic, t) => t ? `<div class="text-sm text-gray-600"><i class="fas ${ic} text-gray-400 mr-1"></i> ${t}</div>` : "";
    $("#detailTitle").textContent = e.title;
    $("#detailBody").innerHTML = `<div class="flex items-center gap-2 text-sm"><i class="fab fa-google text-blue-600"></i><span class="font-medium text-gray-600">${escapeHtml(p.agenda || "Google Agenda")}</span></div>`
      + linha("fa-clock", quando) + linha("fa-map-marker-alt", escapeHtml(p.location || "")) + (p.link ? linha("fa-video", linkSeguro(p.link)) : "")
      + (p.description ? `<div class="text-sm text-gray-600 bg-gray-50 p-3 rounded-md whitespace-pre-line break-words">${escapeHtml(p.description)}</div>` : "");
    $("#detailActions").innerHTML = (p.abrir ? `<a href="${escapeHtml(p.abrir).replace(/"/g, "&quot;")}" target="_blank" rel="noopener" class="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-md hover:bg-blue-700"><i class="fas fa-external-link-alt mr-1"></i> Abrir no Google</a>` : "")
      + '<button type="button" onclick="closeDetailModal()" class="px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-md hover:bg-gray-50">Fechar</button>';
    $("#detailModal").classList.remove("hidden");
  };

  /* ---- cliques ---- */
  app.addEventListener("click", ev => {
    const b = ev.target.closest("button, a");
    if (!b) return;
    const d = b.dataset;
    if (d.agEvento !== undefined) {
      const x = proximos.find(e => String(e.id || "") === d.agEvento);
      if (x && x.id) (x.p.google ? window.mostrarDoGoogle(x) : showEventDetail({ id: x.id }));
      return;
    }
    if (!window.calendar0) return;
    if (d.agIr) { direcao = d.agIr === "prev" ? -1 : 1; calendar[d.agIr](); }
    else if (d.agVista) { direcao = vistas.indexOf(d.agVista) >= vistas.indexOf(calendar.view.type) ? 1 : -1; calendar.changeView(d.agVista); }
    else if (d.agDia) { const alvo = new Date(+d.agDia); direcao = alvo >= calendar.getDate() ? 1 : -1; calendar.changeView("timeGridDay", alvo); if (!largo()) $("#agTitulo").scrollIntoView({ behavior: calmo ? "auto" : "smooth", block: "center" }); }
    else if (d.agTipo) { ocultos.has(d.agTipo) ? ocultos.delete(d.agTipo) : ocultos.add(d.agTipo); memoria.gravar("agendaOcultos", [...ocultos]); filtrar(); const novo = $(`[data-ag-tipo="${d.agTipo}"]`); if (novo) novo.focus(); }
  });
  $("#agProcura").addEventListener("input", e => { termo = limpo(e.target.value); if (window.calendar0) filtrar(); });
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape") return;
    if (janela && !janela.classList.contains("hidden")) return fecharAnexos();   // só a de cima
    closeModal(); closeDetailModal(); closeInvitationsModal();
  });

  /* ---- anexos do dia (28/12/2026): só na própria agenda e só a pessoa vê ---- */
  const URL_ANEXOS = app.dataset.urlAnexos || "", janela = $("#anexosModal"), LIMITE = 50 * 1048576;
  const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const seguro = t => escapeHtml(t).replace(/"/g, "&quot;");
  let anexos = {}, faixa = [], diaAberto = "", pedidoAnexos = 0, subindo = [], quemAbriu = null;
  const plural = n => `${n} anexo${n === 1 ? "" : "s"}`;
  const porExtenso = d => new Date(d + "T00:00:00").toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" });

  async function buscarAnexos(ini, fim) {
    const r = await fetch(`${URL_ANEXOS}?inicio=${ini}&fim=${fim}`, { credentials: "same-origin" }), j = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) throw new Error(j.erro || "Não deu para carregar os anexos agora.");
    return j.dias;
  }
  async function carregarAnexos(ini, fim) {
    if (!URL_ANEXOS) return;
    faixa = [iso(ini), iso(new Date(fim.getTime() - 1))];
    const meu = ++pedidoAnexos;
    setTimeout(clipes, 0);
    try {
      const dias = await buscarAnexos(...faixa);
      if (meu !== pedidoAnexos) return;
      anexos = { ...(diaAberto && anexos[diaAberto] ? { [diaAberto]: anexos[diaAberto] } : {}), ...dias };
      pintarAnexos();
    } catch (e) { if (meu === pedidoAnexos) $("#agAnexosDias").innerHTML = `<p>${escapeHtml(e.message)}</p>`; }
  }
  // O clipe em cada dia do calendário: aparece sempre onde há anexo e, nos outros, ao passar o mouse.
  function clipes() {
    if (!URL_ANEXOS) return;
    document.querySelectorAll("#calendar .fc-daygrid-day[data-date] .fc-daygrid-day-top, #calendar .fc-timeGridWeek-view .fc-col-header-cell[data-date] .fc-scrollgrid-sync-inner, #calendar .fc-timeGridDay-view .fc-col-header-cell[data-date] .fc-scrollgrid-sync-inner, #calendar .fc-list-day[data-date] .fc-list-day-cushion").forEach(cx => {
      const dia = cx.closest("[data-date]").dataset.date, n = (anexos[dia] || []).length;
      if (cx.closest(".fc-timegrid .fc-daygrid-day")) return;          // a faixa "Dia todo" já tem o clipe no título
      let b = cx.querySelector(".ag-clipe");
      if (!b) {
        b = document.createElement("button");
        b.type = "button";
        ["mousedown", "touchstart", "pointerdown"].forEach(ev => b.addEventListener(ev, e => e.stopPropagation(), { passive: true }));   // não abre "Novo evento"
        cx.append(b);
      }
      b.className = `ag-clipe${n ? " tem" : ""}`;
      b.dataset.agAnexos = dia;
      b.title = n ? plural(n) : "Anexar arquivo neste dia";
      b.setAttribute("aria-label", `${n ? plural(n) + " em" : "Anexar arquivo em"} ${porExtenso(dia)}`);
      b.innerHTML = `<i class="fas fa-paperclip" aria-hidden="true"></i>${n ? `<em>${n}</em>` : ""}`;
    });
  }
  function pintarAnexos() {
    clipes();
    const dias = Object.keys(anexos).filter(d => anexos[d].length && d >= faixa[0] && d <= faixa[1]).sort();
    $("#agAnexosDias").innerHTML = dias.length ? dias.map(d => `<button type="button" class="ag-anx-linha" data-ag-anexos="${d}"><b>${new Date(d + "T00:00:00").toLocaleDateString("pt-BR", { day: "2-digit", month: "short" }).replace(" de ", " ").replace(".", "")}</b><span>${escapeHtml(anexos[d].map(a => a.nome).join(", "))}</span><em>${anexos[d].length}</em></button>`).join("")
      : "<p>Guarde arquivos no dia em que vai precisar deles. Só você vê.</p>";
    if (diaAberto) pintarJanela();
    rotuloDoEvento();
  }
  function pintarJanela() {
    const l = anexos[diaAberto] || [], vindo = subindo.filter(s => s.dia === diaAberto);
    $("#anxSub").textContent = porExtenso(diaAberto).replace(/^./, x => x.toUpperCase());
    $("#anxLista").innerHTML = l.map(a => `<li><i class="fas ${a.icone}"></i><a href="${seguro(a.url)}"${a.abre ? ' target="_blank" rel="noopener"' : ""} title="${seguro(a.nome)}"><b>${escapeHtml(a.nome)}</b><small>${escapeHtml(a.tamanho)}</small></a>
        <a class="ag-anx-acao" href="${seguro(a.url)}?baixar=1" aria-label="Baixar ${seguro(a.nome)}" title="Baixar"><i class="fas fa-download"></i></a>
        <button type="button" class="ag-anx-acao sair" data-anx-remover="${a.id}" aria-label="Remover ${seguro(a.nome)}" title="Remover"><i class="fas fa-trash-alt"></i></button></li>`).join("")
      + vindo.map(s => `<li class="vindo"><i class="fas fa-arrow-up"></i><span><b>${escapeHtml(s.nome)}</b><small>${s.pct < 100 ? `Enviando, ${s.pct}%` : "Guardando"}</small><u style="width: ${s.pct}%"></u></span></li>`).join("")
      || '<li class="vazio">Nenhum anexo neste dia.</li>';
  }
  async function abrirAnexos(dia) {
    if (!janela) return;
    if (janela.classList.contains("hidden")) quemAbriu = document.activeElement;
    diaAberto = dia || iso(new Date());
    $("#anxDia").value = diaAberto;
    janela.classList.remove("hidden");
    pintarJanela();
    $("#anxDia").focus({ preventScroll: true });
    if (diaAberto >= faixa[0] && diaAberto <= faixa[1]) return;
    const d = diaAberto;                                               // dia fora do período da tela
    try { const r = await buscarAnexos(d, d); anexos[d] = r[d] || []; if (d === diaAberto) pintarJanela(); }
    catch (e) { notifyUser(e.message, "error"); }
  }
  function fecharAnexos() { janela.classList.add("hidden"); diaAberto = ""; if (quemAbriu && quemAbriu.isConnected) quemAbriu.focus({ preventScroll: true }); }
  const postar = (url, dados, aoAndar) => new Promise((bom, ruim) => {
    const x = new XMLHttpRequest();
    x.open("POST", url);
    x.setRequestHeader("X-CSRFToken", CSRF);
    if (aoAndar) x.upload.onprogress = e => e.lengthComputable && aoAndar(Math.round(e.loaded / e.total * 100));
    x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch (e) { /* página de erro */ } x.status === 200 && j.ok ? bom(j) : ruim(new Error(j.erro || "Não deu para concluir agora. Tente de novo.")); };
    x.onerror = () => ruim(new Error("Sem conexão com o portal. Tente de novo."));
    x.send(dados);
  });
  async function enviarAnexos(arquivos) {
    const dia = diaAberto, fila = [...arquivos].map(f => ({ f, dia, nome: f.name, pct: 0 }));
    subindo.push(...fila);
    const redesenhar = () => { if (diaAberto === dia) pintarJanela(); };
    redesenhar();
    let bons = 0;
    for (const s of fila) {
      try {
        if (s.f.size > LIMITE) throw new Error(`"${s.nome}" passa do limite de 50 MB.`);
        const dados = new FormData();
        dados.append("dia", dia); dados.append("arquivo", s.f);
        const j = await postar(app.dataset.urlAnexar, dados, p => { s.pct = p; redesenhar(); });
        (anexos[dia] = anexos[dia] || []).push(j.anexo);
        bons++;
      } catch (e) { notifyUser(e.message, "error"); }
      subindo = subindo.filter(x => x !== s);
      pintarAnexos();
    }
    if (bons) notifyUser(`${plural(bons)} em ${porExtenso(dia)}.`, "success");
  }
  function rotuloDoEvento() {
    const b = $("#evAnexos");
    if (!b) return;
    const dia = $("#eventStart").value.slice(0, 10), n = (anexos[dia] || []).length;
    b.hidden = !dia;
    b.querySelector("span").textContent = n ? `${plural(n)} neste dia` : "Anexar arquivo neste dia";
  }
  if (janela) {
    app.addEventListener("click", e => { const b = e.target.closest("[data-ag-anexos]"); if (b) { e.stopPropagation(); e.preventDefault(); abrirAnexos(b.dataset.agAnexos); } }, true);
    $("#evAnexos").addEventListener("click", () => abrirAnexos($("#eventStart").value.slice(0, 10)));
    ["change", "input"].forEach(ev => $("#eventStart").addEventListener(ev, rotuloDoEvento));
    new MutationObserver(rotuloDoEvento).observe($("#eventModal"), { attributes: true, attributeFilter: ["class"] });
    $("#anxDia").addEventListener("change", e => { if (e.target.value) abrirAnexos(e.target.value); });
    $("#anxArquivo").addEventListener("change", e => { const l = [...e.target.files]; e.target.value = ""; if (l.length) enviarAnexos(l); });
    const solta = $("#anxSolta");
    ["dragenter", "dragover"].forEach(ev => janela.addEventListener(ev, e => { e.preventDefault(); solta.classList.add("em-cima"); }));
    ["dragleave", "drop"].forEach(ev => janela.addEventListener(ev, e => { e.preventDefault(); if (ev === "drop" || !janela.contains(e.relatedTarget)) solta.classList.remove("em-cima"); }));
    janela.addEventListener("drop", e => { if (e.dataTransfer.files.length) enviarAnexos(e.dataTransfer.files); });
    janela.addEventListener("click", async e => {
      if (e.target.closest("[data-anx-fechar]")) return fecharAnexos();
      const b = e.target.closest("[data-anx-remover]");
      if (!b) return;
      const dia = diaAberto, a = (anexos[dia] || []).find(x => x.id === +b.dataset.anxRemover);
      if (!a || !confirm(`Remover "${a.nome}"? O arquivo é apagado e não volta.`)) return;
      b.disabled = true;
      try { await postar(`${a.url}remover/`, new FormData()); anexos[dia] = anexos[dia].filter(x => x !== a); pintarAnexos(); $("#anxDia").focus({ preventScroll: true }); }
      catch (erro) { b.disabled = false; notifyUser(erro.message, "error"); }
    });
  }

  /* ---- agendas do Google ---- */
  const enviarAgendas = async corpo => {
    const r = await fetch(app.dataset.urlAgendas, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF }, body: JSON.stringify(corpo) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) throw new Error(j.erro || "Não deu para salvar agora.");
    return j;
  };
  const caixa = $("#agAgendas"), atualizar = $("#agGoogleAtualizar");
  if (caixa) caixa.addEventListener("change", async e => {
    const c = e.target;
    try { await enviarAgendas({ ligadas: [...caixa.querySelectorAll("input:checked")].map(i => i.value) }); recarregar(); }
    catch (erro) { c.checked = !c.checked; notifyUser(erro.message, "error"); }
  });
  if (atualizar) atualizar.addEventListener("click", async () => {
    atualizar.disabled = true;
    try {
      const j = await enviarAgendas({ atualizar: true });
      caixa.innerHTML = j.agendas.map(a => `<label><input type="checkbox" value="${escapeHtml(a.id).replace(/"/g, "&quot;")}"${a.ligado ? " checked" : ""}><i style="background: ${cor(a.cor)}"></i><span>${escapeHtml(a.nome)}</span></label>`).join("");
      recarregar();
      notifyUser("Google Agenda atualizado.", "success");
    } catch (erro) { notifyUser(erro.message, "error"); }
    atualizar.disabled = false;
  });

  function recarregar() { if (window.calendar0) { calendar.refetchEvents(); carregarAnexos(calendar.view.activeStart, calendar.view.activeEnd); } carregarProximos(); }
  function iniciar() {
    semana();
    montar();
    if (calendar) {
      window.calendar0 = calendar;
      marcarDia();
      // Criar, editar, excluir e responder convite chamam calendar.refetchEvents(): a lista do lado acompanha.
      const original = calendar.refetchEvents.bind(calendar);
      let marcado = 0;
      calendar.refetchEvents = () => { original(); clearTimeout(marcado); marcado = setTimeout(carregarProximos, 80); };
    }
    carregarProximos();
    setInterval(() => { if (!document.hidden) topo(); }, 30000);             // "em 12 min" anda sozinho
    setInterval(() => { if (!document.hidden && !document.querySelector("#eventModal:not(.hidden), #detailModal:not(.hidden), #anexosModal:not(.hidden)")) recarregar(); }, 300000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar); else iniciar();
})();
