/* Auditoria D-1 das vendas do portal (/vendas/d1/). Mesmo desenho da esteira do /auditoria-d1/:
   dias do mês → fila do dia → detalhe da venda → verificação (conforme / divergente + correções).
   A venda que tem serviço e produto é um grupo só na fila, com uma linha para cada parte: cada linha tem a conferência dela.
   S.linhas são as partes, com a chave "id:PARTE"; S.sel é a chave da que está aberta. */
(() => {
  "use strict";
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
  const app = $("#d1App");
  if (!app) return;
  const BASE = "/vendas/d1/api";
  const SEM = ["dom", "seg", "ter", "qua", "qui", "sex", "sáb"];
  const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];
  const ICONE = { SERVICOS: "fa-sim-card", PRODUTOS: "fa-mobile-alt" };
  const SITUACAO = { PENDENTE: "Pendente", CONFORME: "✓ Conforme", DIVERGENTE: "! Divergente", CONTESTADA: "↺ Contestada" };
  const PILAR_COR = { "Móvel": "movel", "Fixa": "fixa", "SVA": "sva", "Seguros": "seguro" };
  const S = { mes: app.dataset.ontem.slice(0, 7), dia: app.dataset.ontem, dias: [], vendas: [], linhas: [], porChave: new Map(),
              visiveis: [], sel: null, filtro: "todas", pdv: "", pilar: "", parte: "", busca: "", det: null, opcoes: null,
              status: null, corrs: [], pedido: 0, modo: "dia" };

  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dig = s => String(s ?? "").replace(/\D/g, "");
  const brl = v => v == null ? "—" : Number(v).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  const doc = s => { const d = dig(s); if (d.length === 11) return d.replace(/(\d{3})(\d{3})(\d{3})(\d{2})/, "$1.$2.$3-$4");
    if (d.length === 14) return d.replace(/(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})/, "$1.$2.$3/$4-$5"); return d || "—"; };
  const fone = s => { const d = dig(s); if (d.length === 11) return d.replace(/(\d{2})(\d{5})(\d{4})/, "($1) $2-$3");
    if (d.length === 10) return d.replace(/(\d{2})(\d{4})(\d{4})/, "($1) $2-$3"); return d || "—"; };
  const titulo = s => String(s || "").toLowerCase().replace(/(^|\s)\S/g, c => c.toUpperCase());
  const semAcento = s => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  const csrf = () => document.querySelector("[name=csrfmiddlewaretoken]")?.value || "";

  async function api(url, corpo) {
    const op = corpo === undefined ? { headers: { Accept: "application/json" } }
      : { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRFToken": csrf() }, body: JSON.stringify(corpo) };
    const r = await fetch(BASE + url, op);
    let j = {};
    try { j = await r.json(); } catch { /* sem corpo */ }
    if (!r.ok || j.ok === false) throw new Error(j.erro || `Erro ${r.status}`);
    return j;
  }
  function toast(msg, tipo = "ok") {
    const el = document.createElement("div");
    el.className = `toast ${tipo}`; el.textContent = msg;
    $("#toasts").appendChild(el);
    setTimeout(() => el.remove(), tipo === "erro" ? 6000 : 3500);
  }

  // ------------------------------------------------------------ mês e dias
  function textoMes() {
    const [a, m] = S.mes.split("-").map(Number);
    $("#mesTexto").textContent = `${MESES[m - 1]} de ${a}`;
    $("#mesInput").value = S.mes;
  }
  async function carregarMes(mes, dia) {
    S.mes = mes; textoMes();
    try {
      const j = await api(`/dias/?mes=${mes}`);
      S.dias = j.dias;
      $("#nContest").textContent = j.contestacoes_abertas;
    } catch (e) { toast(e.message, "erro"); S.dias = []; }
    const alvo = dia && dia.startsWith(mes) ? dia : (S.dias.length ? S.dias[S.dias.length - 1].dia : `${mes}-01`);
    await carregarDia(alvo);
  }
  function desenharDias() {
    const [a, m] = S.mes.split("-").map(Number);
    const ultimo = new Date(a, m, 0).getDate();
    const mapa = new Map(S.dias.map(d => [d.dia, d]));
    const hoje = app.dataset.hoje, html = [];
    for (let d = 1; d <= ultimo; d++) {
      const iso = `${S.mes}-${String(d).padStart(2, "0")}`;
      const info = mapa.get(iso);
      if (iso > hoje && !info) continue;
      const pct = info ? Math.round(info.partes_verificadas / info.partes * 100) : 0;
      const cls = ["dia", S.modo === "dia" && iso === S.dia && "ativo", iso === hoje && "hoje", !info && "sem-venda",
        info && pct === 100 && "completo", info && pct > 0 && pct < 100 && "parcial"].filter(Boolean).join(" ");
      html.push(`<button type="button" class="${cls}" data-dia="${iso}" ${info ? "" : "disabled"} title="${info ? `${info.total} venda${info.total > 1 ? "s" : ""} · ${info.partes_verificadas} de ${info.partes} conferências feitas · ${info.divergentes} com erro` : "Sem vendas"}">
        <div class="sem">${SEM[new Date(a, m - 1, d).getDay()]}</div><div class="nro">${d}</div>
        <div class="qtd num">${info ? info.total : "–"}</div><div class="barra"><i style="width:${pct}%"></i></div></button>`);
    }
    $("#dias").innerHTML = html.join("") || `<div class="fila-vazia">Nenhuma venda neste mês.</div>`;
    $(".dia.ativo")?.scrollIntoView({ inline: "center", block: "nearest" });
  }

  // ------------------------------------------------------------ fila
  async function carregarDia(dia, manter) {
    S.modo = "dia"; S.dia = dia;
    history.replaceState(null, "", `#${dia}`);
    desenharDias();
    $("#lista").innerHTML = '<div class="esq"></div>'.repeat(5);
    const dt = new Date(dia + "T12:00:00");
    const rot = dt.toLocaleDateString("pt-BR", { weekday: "long", day: "2-digit", month: "long" });
    $("#resumoDia").textContent = rot.charAt(0).toUpperCase() + rot.slice(1);
    const pedido = ++S.pedido;
    let vendas = [];
    try { vendas = (await api(`/vendas/?dia=${dia}`)).vendas; } catch (e) { toast(e.message, "erro"); }
    if (pedido !== S.pedido) return;
    usarLista(vendas, manter);
  }
  async function carregarContestacoes() {
    S.modo = "contest";
    desenharDias();
    $("#resumoDia").textContent = "Contestações abertas";
    $("#lista").innerHTML = '<div class="esq"></div>'.repeat(3);
    const pedido = ++S.pedido;
    let vendas = [];
    try { vendas = (await api("/contestacoes/")).vendas; } catch (e) { toast(e.message, "erro"); }
    if (pedido !== S.pedido) return;
    usarLista(vendas, false);
  }
  const chave = (id, parte) => `${id}:${parte}`;
  function usarLista(vendas, manter) {
    S.vendas = vendas;
    S.linhas = vendas.flatMap(v => v.partes.map(p => ({ ...v, ...p, chave: chave(v.id, p.parte) })));
    if (S.modo === "contest") S.linhas = S.linhas.filter(l => l.contestacao_aberta);
    S.porChave = new Map(S.linhas.map(l => [l.chave, l]));
    const opc = (sel, vals, todos) => { const at = sel.value;
      sel.innerHTML = `<option value="">${todos}</option>` + vals.map(v => `<option>${esc(v)}</option>`).join("");
      sel.value = vals.includes(at) ? at : ""; };
    opc($("#fPdv"), [...new Set(vendas.map(v => v.pdv).filter(Boolean))].sort(), "Todas as filiais");
    opc($("#fPilar"), [...new Set(vendas.flatMap(v => v.pilares))].sort(), "Todos os pilares");
    S.pdv = $("#fPdv").value; S.pilar = $("#fPilar").value;
    desenharLista();
    const alvo = manter && S.porChave.has(S.sel) ? S.sel : (S.visiveis.find(k => S.porChave.get(k).status === "PENDENTE") || S.visiveis[0] || null);
    selecionar(alvo, false);
  }
  function passa(v) {
    if (S.filtro === "pendentes" && v.status !== "PENDENTE") return false;
    if (S.filtro === "conformes" && v.status !== "CONFORME") return false;
    if (S.filtro === "divergentes" && v.status !== "DIVERGENTE") return false;
    if (S.filtro === "alertas" && !v.alertas.some(a => a.nivel !== "baixo")) return false;
    if (S.filtro === "contestadas" && !(v.contestacao_aberta || v.status === "CONTESTADA")) return false;
    if (S.parte && v.parte !== S.parte) return false;
    if (S.pdv && v.pdv !== S.pdv) return false;
    if (S.pilar && !v.pilares.includes(S.pilar)) return false;
    if (S.busca) {
      const b = semAcento(S.busca), bd = dig(S.busca);
      const txt = semAcento([v.cliente, v.vendedor, v.pdv, v.id, ...v.itens].join(" "));
      if (!b.split(/\s+/).every(p => txt.includes(p)) && !(bd.length >= 3 && (dig(v.cpf).includes(bd) || String(v.id).includes(bd)))) return false;
    }
    return true;
  }
  function desenharLista() {
    const vs = S.parte ? S.linhas.filter(l => l.parte === S.parte) : S.linhas, tot = vs.length, nVendas = new Set(vs.map(l => l.id)).size;
    const conf = vs.filter(v => v.status === "CONFORME").length, div = vs.filter(v => v.status === "DIVERGENTE").length;
    const cont = vs.filter(v => v.status === "CONTESTADA").length, alert = vs.filter(v => v.alertas.some(a => a.nivel !== "baixo")).length;
    const feitas = conf + div + cont, pct = tot ? Math.round(feitas / tot * 100) : 0;
    $("#cPend").textContent = tot - feitas; $("#cConf").textContent = conf; $("#cDiv").textContent = div; $("#cAlert").textContent = alert;
    $("#anelPct").textContent = `${pct}%`;
    $("#anelValor").style.strokeDashoffset = 97.4 * (1 - pct / 100);
    $("#anelValor").style.stroke = pct === 100 ? "var(--ok)" : "var(--roxo)";
    $("#resumoTxt").textContent = tot ? `${feitas} de ${tot} conferências feitas · ${nVendas} venda${nVendas > 1 ? "s" : ""}` : "Nenhuma venda aqui";
    $$(".cont, .chip-filtro").forEach(b => b.classList.toggle("ativo", b.dataset.filtro === S.filtro));
    const lista = vs.filter(passa);
    S.visiveis = lista.map(l => l.chave);
    if (!lista.length) {
      $("#lista").innerHTML = tot ? `<div class="fila-vazia"><b>${S.filtro === "pendentes" ? "Tudo verificado por aqui 🎉" : "Nada encontrado"}</b>Ajuste os filtros.</div>`
        : `<div class="fila-vazia"><b>Sem vendas</b>Nenhuma venda lançada neste dia.</div>`;
      return;
    }
    const grupos = new Map();
    lista.forEach(l => grupos.set(l.id, [...(grupos.get(l.id) || []), l]));
    const linha = v => {
      const alto = v.alertas.filter(a => a.nivel !== "baixo").length;
      let tag = "";
      if (v.contestacao_aberta) tag = `<div class="i-tag cont">⚖ Contestada · decidir</div>`;
      else if (v.status === "DIVERGENTE") tag = `<div class="i-tag div">${esc(v.correcao || "Divergente")}</div>`;
      else if (v.status === "CONTESTADA") tag = `<div class="i-tag cont">↺ Contestação procedente</div>`;
      else if (v.status === "CONFORME") tag = `<div class="i-tag ok">Conforme</div>`;
      else if (alto) tag = `<div class="i-tag alerta">⚠ ${alto} alerta${alto > 1 ? "s" : ""}</div>`;
      const rec = v.receita_antes != null && Math.abs(v.receita_antes - v.receita) > .005 ? `<s>${brl(v.receita_antes)}</s>${brl(v.receita)}` : brl(v.receita);
      return `<div class="item st-${v.status} ${v.chave === S.sel ? "ativo" : ""}" data-chave="${v.chave}"><span class="ponto"></span>
          <div style="min-width:0"><div class="i-serv"><i class="fas ${ICONE[v.parte]} i-parte ${v.parte}" aria-hidden="true"></i>${esc(v.rotulo)}${v.pilares.map(p => `<span class="pilar-chip ${PILAR_COR[p] || ""}">${esc(p)}</span>`).join("")}</div>
          <div class="i-plano" title="${esc(v.itens.join(" · "))}">${esc(v.itens.join(" · ") || "—")}</div></div>
          <div class="i-dir"><div class="i-rec">${rec}</div>${tag}</div></div>`;
    };
    $("#lista").innerHTML = [...grupos.values()].map(ls => {
      const v = ls[0];
      return `<div class="grupo"><div class="grupo-cab"><div class="gc-info"><div class="gc-l1"><b class="gc-venda num">#${v.id}</b><span class="gc-pdv">${esc(v.pdv)}</span></div>
          <div class="gc-l2" title="${esc(v.cliente)}">${esc(titulo(v.cliente) || "Sem cliente")}</div>
          <div class="gc-vend">${esc(titulo(v.vendedor) || "Sem vendedor")} · ${esc(S.modo === "contest" ? v.dia.split("-").reverse().join("/") : v.hora)}</div></div></div>${ls.map(linha).join("")}</div>`;
    }).join("");
  }

  // ------------------------------------------------------------ detalhe
  async function selecionar(ch, rolar = true) {
    S.sel = ch;
    $$(".item").forEach(el => el.classList.toggle("ativo", el.dataset.chave === ch));
    if (!ch) {
      $("#detalhe").innerHTML = `<div class="vazio"><div class="vazio-ico">✓</div><div class="vazio-tit">Selecione uma venda</div></div>`;
      $("#verif").classList.add("desativado"); $("#verifSub").textContent = "Nenhuma venda selecionada"; $("#verifCorpo").innerHTML = "";
      return;
    }
    const [id, parte] = ch.split(":");
    if (rolar) $(`.item[data-chave="${ch}"]`)?.scrollIntoView({ block: "nearest" });
    $("#detalhe").innerHTML = '<div class="esq"></div>'.repeat(4);
    const pedido = ++S.pedidoDet || (S.pedidoDet = 1);
    let det;
    try { det = await api(`/venda/${id}/`); } catch (e) { toast(e.message, "erro"); return; }
    if (S.sel !== ch) return;
    // A venda inteira com a parte aberta por cima: situação, receita, alertas e conferência são os da parte.
    S.det = { ...det, receita_total: det.receita, ...det.partes.find(p => p.parte === parte), chave: ch };
    desenharDetalhe(S.det);
    desenharVerif(S.det);
  }
  const destaque = (rot, val, sub, cls = "") => `<div class="dest ${cls}"><div class="d-rot"><span>${rot}</span></div><div class="d-val">${val}</div>${sub ? `<div class="d-sub">${sub}</div>` : ""}</div>`;
  function desenharDetalhe(v) {
    const pos = S.visiveis.indexOf(v.chave);
    const st = v.status, servicos = v.parte === "SERVICOS", outra = v.partes.find(p => p.parte !== v.parte);
    const rec = v.receita_antes != null && Math.abs(v.receita_antes - v.receita) > .005 ? `<s>${brl(v.receita_antes)}</s><em>${brl(v.receita)}</em>` : brl(v.receita);
    const linhaP = v.produtos.map(p => `<tr class="${p.excluido ? "excluido" : ""}"><td><b>${esc(p.nome)}</b><br><small>${esc(p.pilar)}${p.serial ? ` · serial ${esc(p.serial)}` : ""}${p.sku ? ` · SKU ${esc(p.sku)}` : ""}</small></td>
        <td class="num">${p.qtde}</td><td class="num">${brl(p.valor)}${p.editado ? `<br><small title="Valor final editado à mão">calc. ${brl(p.calculado)}</small>` : ""}</td><td class="num">${brl(p.total)}</td></tr>`).join("");
    const linhaS = v.servicos.map(s => `<tr class="${s.excluido ? "excluido" : ""}"><td><b>${esc(s.nome)}</b><br><small>${esc(s.tipo)} · ${esc(s.pilar)}${s.plano_anterior ? ` · antes: ${esc(s.plano_anterior)} (${brl(s.valor_anterior)})` : ""}${s.ordem ? ` · ordem ${esc(s.ordem)}` : ""}${s.instalacao ? ` · instalação ${esc(s.instalacao)}` : ""}${s.portabilidade ? " · portabilidade" : ""}</small></td>
        <td>${fone(s.acesso)}</td><td class="num">${brl(s.valor)}${s.delta != null ? `<br><small>delta ${brl(s.delta)}</small>` : ""}</td></tr>`).join("");
    const dados = [["Nº da venda", `#${v.id}`], ["Data da venda", v.data], ["Lançada em", `${v.lancada_em} por ${titulo(v.lancada_por) || "—"}`],
      ["Filial (PDV)", v.pdv], ["Vendedor", titulo(v.vendedor) || "—"], ["Cliente", titulo(v.cliente) || "—"], ["CPF / CNPJ", doc(v.cpf)],
      ["Telefone", fone(v.telefone)], ["Tipo de venda", v.tipo_venda || "—"], ["Comprovante", v.comprovante || "—"],
      ["Pagamento", v.pagamentos.map(p => `${p.forma} ${brl(p.valor)}${p.parcelas ? ` ${p.parcelas}x` : ""}${p.nsu ? ` NSU ${p.nsu}` : ""}${p.contrato ? ` contrato ${p.contrato}` : ""}`).join(" + ") || "—"]];
    if (v.observacao) dados.push(["Observação", v.observacao]);
    $("#detalhe").innerHTML = `
      <div class="det-cab"><div class="det-topo">
          <div class="det-pos"><button type="button" class="nav-btn" data-nav="-1" title="Anterior (K)">↑</button><button type="button" class="nav-btn" data-nav="1" title="Próxima (J)">↓</button>
            <span class="num">${pos + 1} de ${S.visiveis.length}</span></div>
          <span class="det-badges"><span class="badge ${st}">${SITUACAO[st] || st}</span></span></div>
        <div class="det-serv"><h1>Venda #${v.id}</h1>${v.pilares.map(p => `<span class="badge pilar">${esc(p)}</span>`).join("")}</div>
        <div class="det-plano">${esc(titulo(v.cliente) || "Sem cliente")} · ${esc(v.pdv)} · <a href="${v.url_venda}" target="_blank" rel="noopener">abrir a venda ↗</a></div>
        <div class="partes" role="group" aria-label="Partes da venda">${v.partes.map(p => `<button type="button" class="parte ${p.parte}${p.parte === v.parte ? " ativa" : ""}" data-parte="${p.parte}" aria-pressed="${p.parte === v.parte}">
          <i class="fas ${ICONE[p.parte]}" aria-hidden="true"></i><span><b>${esc(p.rotulo)}</b><small>${p.itens.length} ${p.itens.length === 1 ? "item" : "itens"} · ${brl(p.receita)}</small></span><span class="badge ${p.status}">${SITUACAO[p.status] || p.status}</span></button>`).join("")}</div></div>
      <div class="det-corpo">
        <div class="destaques">
          ${destaque(servicos ? "Receita dos serviços" : "Receita dos produtos", rec, outra ? `venda inteira: ${brl(v.receita_total)}` : "sem os itens excluídos no D-1")}
          ${destaque("Vendedor", esc(titulo(v.vendedor) || "—"), esc(v.pdv))}
          ${destaque("CPF / CNPJ", doc(v.cpf), "", v.alertas.some(a => /CPF|Documento/.test(a.txt)) ? "alerta" : "")}
          ${destaque("Nesta conferência", `${v.itens.length} ${servicos ? "serviço" : "produto"}${v.itens.length === 1 ? "" : "s"}`, outra ? `${esc(outra.rotulo.toLowerCase())} têm a conferência deles` : "")}
        </div>
        ${v.alertas.length ? `<div><div class="secao-tit">Pontos de atenção</div><div class="alertas">${v.alertas.map(a => `
          <div class="alerta-item ${a.nivel}"><span class="a-ico">${a.nivel === "baixo" ? "i" : "!"}</span><div class="a-txt">${esc(a.txt)}</div>
          ${a.sugere && !v.verificacao ? `<button type="button" class="a-sug" data-sugere="${esc(a.sugere)}" data-item="${esc(a.item || "")}">Marcar ${esc(rotuloCorr(a.sugere))}</button>` : ""}</div>`).join("")}</div></div>` : ""}
        ${!servicos && v.produtos.length ? `<div><div class="secao-tit">Produtos</div><table class="tab-itens"><thead><tr><th>Produto</th><th style="text-align:right">Qtd</th><th style="text-align:right">Valor</th><th style="text-align:right">Total</th></tr></thead><tbody>${linhaP}</tbody></table></div>` : ""}
        ${servicos && v.servicos.length ? `<div><div class="secao-tit">Serviços</div><table class="tab-itens"><thead><tr><th>Serviço / plano</th><th>Nº de acesso</th><th style="text-align:right">Valor</th></tr></thead><tbody>${linhaS}</tbody></table></div>` : ""}
        <div><div class="secao-tit">Dados da venda</div><div class="dados">${dados.map(([k, val]) => `<div class="dado"><span>${k}</span><b>${esc(val)}</b></div>`).join("")}</div></div>
        <div><div class="secao-tit">Rastreabilidade</div><div class="rastro">${v.rastro.map(r => `<div class="${r.tipo === "d1" ? "d1" : ""}"><span>${esc(r.quando)}<small>${esc(titulo(r.quem) || "—")}</small></span>
          <span>${esc(r.txt)}${r.motivo ? `<small>${esc(r.motivo)}</small>` : ""}</span></div>`).join("")}</div></div>
      </div>`;
  }

  // ------------------------------------------------------------ verificação
  const rotuloCorr = t => (S.opcoes?.correcoes.find(c => c.tipo === t) || { rotulo: t }).rotulo;
  function itensDo(alvo, v) {
    const p = v.produtos.filter(x => !x.excluido).map(x => ({ ref: x.ref, txt: `Produto: ${x.nome} (${brl(x.total)})` }));
    const s = v.servicos.filter(x => !x.excluido).map(x => ({ ref: x.ref, txt: `Serviço: ${x.nome} (${brl(x.valor)})` }));
    return alvo === "venda" ? [] : v.parte === "SERVICOS" ? s : p;
  }
  function desenharVerif(v) {
    $("#verif").classList.remove("desativado");
    $("#verifSub").textContent = `${v.rotulo} da venda #${v.id} · ${titulo(v.vendedor) || "sem vendedor"}`;
    const ver = v.verificacao;
    if (ver) {
      const cont = ver.contestacoes.map(c => `<div class="contest-box"><b>Contestação de ${esc(titulo(c.autor))} · ${esc(c.em)}</b><div>${esc(c.texto)}</div>
        ${c.status === "ABERTA" ? `<textarea id="respContest" rows="2" placeholder="Resposta para o vendedor (obrigatória se improcedente)"></textarea>
          <div class="acoes"><button type="button" class="btn-pri" data-decidir="1" data-c="${c.id}">Procedente · desfazer</button><button type="button" class="btn-sec" data-decidir="0" data-c="${c.id}">Improcedente · manter</button></div>`
          : `<div><b>${esc(c.rotulo)}</b> por ${esc(titulo(c.decidido_por))} em ${esc(c.decidido_em)}${c.resposta ? `<br>${esc(c.resposta)}` : ""}</div>`}</div>`).join("");
      $("#verifCorpo").innerHTML = `<div class="verif-feita">
        <div class="linha"><b>${ver.status === "CONFORME" ? "✓ Conforme" : "! Divergente"}${ver.revertida ? " · correção desfeita" : ""}</b><br>por ${esc(titulo(ver.por))} em ${esc(ver.em)}</div>
        ${ver.correcoes.map(c => `<div class="linha">${esc(c.resumo)}<br><small>Ação: ${esc(c.acao)}</small></div>`).join("")}
        ${ver.observacao ? `<div class="linha">Obs.: ${esc(ver.observacao)}</div>` : ""}
        ${ver.receita_antes != null ? `<div class="impacto"><div><span>Receita antes</span><b>${brl(ver.receita_antes)}</b></div><div><span>Receita depois</span><b class="${ver.receita_depois < ver.receita_antes ? "alt" : ""}">${brl(ver.receita_depois)}</b></div></div>` : ""}
        ${cont}
        ${ver.contestacoes.some(c => c.status === "ABERTA") ? "" : `<div class="verif-rodape"><button type="button" class="btn-sec" id="btnReabrir" title="Desfaz as correções desta parte e a volta para pendente">Reabrir ${esc(v.rotulo.toLowerCase())}</button></div>`}
      </div>`;
      return;
    }
    S.status = null; S.corrs = [];
    $("#verifCorpo").innerHTML = `
      <div class="decisao"><button type="button" class="dec dec-ok" id="decOk"><span class="dec-ico">✓</span><span>Conforme</span><kbd>C</kbd></button>
        <button type="button" class="dec dec-div" id="decDiv"><span class="dec-ico">!</span><span>Divergente</span><kbd>D</kbd></button></div>
      <div class="div-form" id="divForm" hidden>
        <div class="campo-tit">Correção</div>
        <div class="campo"><select id="corrTipo"><option value="">Escolha a correção…</option>${S.opcoes.correcoes.filter(c => c.alvo !== (v.parte === "SERVICOS" ? "produto" : "servico")).map(c => `<option value="${c.tipo}">${esc(c.rotulo)} → ${esc(c.acao)}</option>`).join("")}</select></div>
        <div class="dica" id="corrDica"></div>
        <div id="corrCampos"></div>
        <button type="button" class="btn-sec" id="btnAddCorr" hidden>+ Incluir esta correção</button>
        <div class="pend-corr" id="pendCorr"></div>
      </div>
      <div class="campo"><label for="obs">Observação <span class="opc">(opcional)</span></label><textarea id="obs" rows="2" placeholder="Detalhe a análise, se necessário"></textarea></div>
      <div class="dica">O vendedor é avisado no sino quando a venda dele é alterada e pode contestar.</div>
      <div class="verif-rodape"><button type="button" class="btn-pri" id="btnSalvar" disabled>Salvar e próxima <kbd>Enter</kbd></button></div>`;
  }
  function camposDaCorrecao(tipo) {
    const c = S.opcoes.correcoes.find(x => x.tipo === tipo), v = S.det;
    $("#corrDica").textContent = c ? c.dica + (c.alvo === "venda" && v.partes.length > 1 ? " Muda a venda inteira, serviços e produtos." : "") : "";
    if (!c) { $("#corrCampos").innerHTML = ""; $("#btnAddCorr").hidden = true; return; }
    const h = [];
    if (c.alvo !== "venda") h.push(`<div class="campo"><label>Item</label><select id="cItem">${itensDo(c.alvo, v).map(i => `<option value="${i.ref}">${esc(i.txt)}</option>`).join("")}</select></div>`);
    const campos = c.campos.map(x => x.replace("?", ""));
    if (campos.includes("penalidade")) h.push(`<div class="campo"><label>Penalidade</label><select id="cPen"><option value="">Escolha…</option>${S.opcoes.penalidades.map(p => `<option>${esc(p)}</option>`).join("")}</select></div>`);
    if (campos.includes("plano")) h.push(`<div class="campo"><label>Plano correto</label><select id="cPlano"><option value="">Escolha…</option>${S.opcoes.planos.map(p => `<option value="${p.id}">${esc(p.seg)} · ${esc(p.nome)} (${brl(p.valor)})</option>`).join("")}</select></div>`);
    if (campos.includes("valor")) h.push(`<div class="campo"><label>Valor correto${c.campos.includes("valor?") ? " <span class='opc'>(opcional: vazio = valor do plano)</span>" : ""}</label><input id="cValor" inputmode="decimal" placeholder="0,00"></div>`);
    if (campos.includes("linha")) h.push(`<div class="campo"><label>Linha correta</label><input id="cLinha" inputmode="numeric" placeholder="27 99999-9999"></div>`);
    if (campos.includes("produto")) h.push(`<div class="campo"><label>Produto correto</label><input id="cProduto" maxlength="200"></div>`);
    if (campos.includes("serial")) h.push(`<div class="campo"><label>Serial / IMEI correto</label><input id="cSerial" maxlength="120"></div>`);
    if (campos.includes("documento")) h.push(`<div class="campo"><label>CPF / CNPJ correto</label><input id="cDoc" inputmode="numeric"></div>`);
    if (campos.includes("data")) h.push(`<div class="campo"><label>Data correta</label><input id="cData" type="date" max="${app.dataset.hoje}"></div>`);
    if (campos.includes("loja")) h.push(`<div class="campo"><label>Loja correta</label><select id="cLoja"><option value="">Escolha…</option>${S.opcoes.lojas.map(l => `<option value="${l.id}">${esc(l.nome)}</option>`).join("")}</select></div>`);
    if (campos.includes("vendedor")) h.push(`<div class="campo"><label>Vendedor correto</label><input id="cVendBusca" placeholder="Digite para filtrar…"><select id="cVend" size="5">${opcoesVendedor("")}</select></div>`);
    $("#corrCampos").innerHTML = h.join("");
    $("#btnAddCorr").hidden = false;
  }
  const opcoesVendedor = q => S.opcoes.vendedores.filter(u => !q || semAcento(u.nome + " " + u.loja).includes(semAcento(q))).slice(0, 80)
    .map(u => `<option value="${u.id}">${esc(titulo(u.nome))}${u.loja ? ` · ${esc(u.loja)}` : ""}</option>`).join("");
  function lerCorrecao() {
    const tipo = $("#corrTipo").value;
    if (!tipo) return null;
    const val = id => $(id)?.value?.trim() || "";
    const c = { tipo, item: val("#cItem"), penalidade: val("#cPen"), plano: val("#cPlano"), valor: val("#cValor"), linha: val("#cLinha"),
      produto: val("#cProduto"), serial: val("#cSerial"), documento: val("#cDoc"), data: val("#cData"), loja: val("#cLoja"), vendedor: val("#cVend") };
    const def = S.opcoes.correcoes.find(x => x.tipo === tipo);
    const falta = def.campos.filter(x => !x.endsWith("?")).find(x => !c[{ penalidade: "penalidade", plano: "plano", valor: "valor", linha: "linha", produto: "produto", serial: "serial", documento: "documento", data: "data", loja: "loja", vendedor: "vendedor" }[x]]);
    if (falta) { toast(`Preencha: ${falta}`, "erro"); return false; }
    if (def.alvo !== "venda" && !c.item) { toast("Escolha o item da venda.", "erro"); return false; }
    c.resumo = `${def.rotulo}${c.item ? " · " + ($("#cItem").selectedOptions[0]?.textContent || "") : ""}${c.penalidade ? " · " + c.penalidade : ""}${c.valor ? " · " + c.valor : ""}`;
    return c;
  }
  function desenharPendentes() {
    $("#pendCorr").innerHTML = S.corrs.map((c, i) => `<div><span>${esc(c.resumo)}</span><button type="button" data-tirar="${i}" title="Tirar">×</button></div>`).join("");
    atualizarSalvar();
  }
  function atualizarSalvar() {
    const b = $("#btnSalvar");
    if (!b) return;
    b.disabled = !(S.status === "CONFORME" || (S.status === "DIVERGENTE" && (S.corrs.length || $("#corrTipo").value || $("#obs").value.trim())));
  }
  function definirStatus(st) {
    S.status = st;
    $("#decOk")?.classList.toggle("sel", st === "CONFORME");
    $("#decDiv")?.classList.toggle("sel", st === "DIVERGENTE");
    if ($("#divForm")) $("#divForm").hidden = st !== "DIVERGENTE";
    atualizarSalvar();
  }
  async function salvar() {
    if (!S.det || !S.status) return;
    let corrs = [...S.corrs];
    if (S.status === "DIVERGENTE" && $("#corrTipo").value) {
      const c = lerCorrecao();
      if (c === false) return;
      if (c && !corrs.some(x => x.tipo === c.tipo && x.item === c.item)) corrs.push(c);
    }
    $("#btnSalvar").disabled = true;
    try {
      await api(`/venda/${S.det.id}/verificar/`, { status: S.status, correcoes: corrs, observacao: $("#obs").value, parte: S.det.parte });
      toast(`${S.det.rotulo} da venda #${S.det.id} ${S.status === "CONFORME" ? "conformes." : corrs.length ? "corrigidos. O vendedor foi avisado." : "marcados como divergentes."}`);
      await recarregar(true);
    } catch (e) { toast(e.message, "erro"); atualizarSalvar(); }
  }
  async function recarregar(avancar) {
    const atual = S.sel;
    if (S.modo === "contest") await carregarContestacoes(); else {
      const j = await api(`/dias/?mes=${S.mes}`).catch(() => null);
      if (j) { S.dias = j.dias; $("#nContest").textContent = j.contestacoes_abertas; }
      await carregarDia(S.dia, true);
    }
    if (avancar) {
      // A outra parte da mesma venda vem primeiro: ela já está na cabeça de quem confere.
      const pend = S.visiveis.filter(k => S.porChave.get(k).status === "PENDENTE"), prox = pend.find(k => atual && k.split(":")[0] === atual.split(":")[0]) || pend[0];
      selecionar(prox || atual);
    } else selecionar(atual);
  }
  function navegar(passo) {
    if (!S.visiveis.length) return;
    const i = S.visiveis.indexOf(S.sel);
    const n = Math.min(S.visiveis.length - 1, Math.max(0, (i < 0 ? 0 : i + passo)));
    selecionar(S.visiveis[n]);
  }

  // ------------------------------------------------------------ busca geral
  async function buscarGeral(q) {
    const painel = $("#bgPainel");
    painel.hidden = false;
    painel.innerHTML = '<div class="esq"></div>';
    try {
      const j = await api(`/busca/?q=${encodeURIComponent(q)}`);
      painel.innerHTML = j.vendas.length ? `<div class="bg-cab"><b>${j.vendas.length}</b> venda(s) <button type="button" class="bg-fechar" title="Fechar">×</button></div><div class="bg-lista">${j.vendas.map(v => `
        <button type="button" class="bg-item" data-ir="${v.id}" data-dia="${v.dia}"><div class="bg-l1"><span class="bg-venda">#${v.id}</span><span class="bg-pdv">${esc(v.pdv)}</span></div><div class="bg-partes">${v.partes.map(p => `<span class="badge ${p.status}">${esc(p.rotulo)}: ${SITUACAO[p.status] || p.status}</span>`).join("")}</div>
        <div class="bg-l2">${esc(titulo(v.cliente))} <small>${doc(v.cpf)}</small></div><div class="bg-l3">${esc(v.dia.split("-").reverse().join("/"))} · ${brl(v.receita)}</div></button>`).join("")}</div>`
        : `<div class="bg-erro">Nada encontrado para “${esc(q)}”. <button type="button" class="bg-fechar">×</button></div>`;
    } catch (e) { painel.innerHTML = `<div class="bg-erro">${esc(e.message)}</div>`; }
  }

  // ------------------------------------------------------------ eventos
  function ligar() {
    $("#mesAnt").onclick = () => { const [a, m] = S.mes.split("-").map(Number); const d = new Date(a, m - 2, 1); carregarMes(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`); };
    $("#mesProx").onclick = () => { const [a, m] = S.mes.split("-").map(Number); const d = new Date(a, m, 1); const mm = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; if (mm <= app.dataset.hoje.slice(0, 7)) carregarMes(mm); };
    $("#mesInput").onchange = e => e.target.value && carregarMes(e.target.value);
    $("#btnContestacoes").onclick = carregarContestacoes;
    $("#dias").addEventListener("click", e => { const b = e.target.closest(".dia[data-dia]"); if (b) carregarDia(b.dataset.dia); });
    $("#lista").addEventListener("click", e => { const it = e.target.closest(".item[data-chave]"); if (it) selecionar(it.dataset.chave); });
    $$(".cont, .chip-filtro").forEach(b => b.addEventListener("click", () => { S.filtro = S.filtro === b.dataset.filtro ? "todas" : b.dataset.filtro; desenharLista(); }));
    $("#fPdv").onchange = e => { S.pdv = e.target.value; desenharLista(); };
    $("#fParte").onchange = e => { S.parte = e.target.value; desenharLista(); };
    $("#fPilar").onchange = e => { S.pilar = e.target.value; desenharLista(); };
    $("#busca").addEventListener("input", e => { S.busca = e.target.value.trim(); desenharLista(); });
    $("#bgForm").addEventListener("submit", e => { e.preventDefault(); const q = $("#buscaGeral").value.trim(); if (q) buscarGeral(q); });
    $("#bgPainel").addEventListener("click", async e => {
      if (e.target.closest(".bg-fechar")) { $("#bgPainel").hidden = true; return; }
      const b = e.target.closest("[data-ir]");
      if (!b) return;
      $("#bgPainel").hidden = true;
      const dia = b.dataset.dia, id = Number(b.dataset.ir);
      if (dia.slice(0, 7) !== S.mes) { S.mes = dia.slice(0, 7); textoMes(); const j = await api(`/dias/?mes=${S.mes}`).catch(() => null); if (j) S.dias = j.dias; }
      S.filtro = "todas"; S.parte = $("#fParte").value = ""; S.pdv = $("#fPdv").value = ""; S.pilar = $("#fPilar").value = ""; S.busca = $("#busca").value = "";
      await carregarDia(dia);
      const dela = S.linhas.filter(l => l.id === id);
      if (dela.length) selecionar((dela.find(l => l.status === "PENDENTE") || dela[0]).chave);
    });
    $("#detalhe").addEventListener("click", e => {
      const n = e.target.closest("[data-nav]");
      if (n) { navegar(Number(n.dataset.nav)); return; }
      const pt = e.target.closest("[data-parte]");
      if (pt) { if (pt.dataset.parte !== S.det.parte) selecionar(chave(S.det.id, pt.dataset.parte)); return; }
      const sug = e.target.closest("[data-sugere]");
      if (sug && $("#corrTipo")) {
        definirStatus("DIVERGENTE");
        $("#corrTipo").value = sug.dataset.sugere; camposDaCorrecao(sug.dataset.sugere);
        if (sug.dataset.item && $("#cItem")) $("#cItem").value = sug.dataset.item;
        atualizarSalvar();
      }
    });
    $("#verif").addEventListener("click", async e => {
      const t = e.target;
      if (t.closest("#decOk")) definirStatus("CONFORME");
      else if (t.closest("#decDiv")) definirStatus("DIVERGENTE");
      else if (t.closest("#btnSalvar")) salvar();
      else if (t.closest("#btnAddCorr")) { const c = lerCorrecao(); if (c) { S.corrs.push(c); $("#corrTipo").value = ""; camposDaCorrecao(""); desenharPendentes(); } }
      else if (t.closest("[data-tirar]")) { S.corrs.splice(Number(t.closest("[data-tirar]").dataset.tirar), 1); desenharPendentes(); }
      else if (t.closest("#btnReabrir")) {
        const motivo = prompt(`Reabrir desfaz as correções ${S.det.parte === "SERVICOS" ? "dos serviços" : "dos produtos"} desta venda e volta essa parte para pendente. Motivo (opcional):`);
        if (motivo === null) return;
        try { await api(`/venda/${S.det.id}/reabrir/`, { motivo, parte: S.det.parte }); toast(`${S.det.rotulo} da venda reabertos.`); await recarregar(false); } catch (er) { toast(er.message, "erro"); }
      } else if (t.closest("[data-decidir]")) {
        const b = t.closest("[data-decidir]");
        const procedente = b.dataset.decidir === "1";
        if (procedente && !confirm(`Procedente: as correções ${S.det.parte === "SERVICOS" ? "dos serviços" : "dos produtos"} serão desfeitas e voltam ao que eram. Confirmar?`)) return;
        try { await api(`/contestacao/${b.dataset.c}/decidir/`, { procedente, resposta: $("#respContest")?.value || "" });
          toast(procedente ? "Contestação procedente: correção desfeita." : "Contestação improcedente: correção mantida."); await recarregar(false);
        } catch (er) { toast(er.message, "erro"); }
      }
    });
    $("#verif").addEventListener("change", e => { if (e.target.id === "corrTipo") camposDaCorrecao(e.target.value); atualizarSalvar(); });
    $("#verif").addEventListener("input", e => {
      if (e.target.id === "cVendBusca") $("#cVend").innerHTML = opcoesVendedor(e.target.value);
      atualizarSalvar();
    });
    document.addEventListener("keydown", e => {
      const campo = e.target.closest("input, textarea, select");
      if (e.key === "/" && !campo) { e.preventDefault(); $("#buscaGeral").focus(); return; }
      if (campo) { if (e.key === "Enter" && e.target.tagName !== "TEXTAREA" && e.target.closest("#verif") && !$("#btnSalvar")?.disabled) { e.preventDefault(); salvar(); } return; }
      if (e.key === "j" || e.key === "J") navegar(1);
      else if (e.key === "k" || e.key === "K") navegar(-1);
      else if ((e.key === "c" || e.key === "C") && $("#decOk")) { definirStatus("CONFORME"); salvar(); }
      else if ((e.key === "d" || e.key === "D") && $("#decDiv")) definirStatus("DIVERGENTE");
      else if (e.key === "Enter" && $("#btnSalvar") && !$("#btnSalvar").disabled) salvar();
    });
  }

  async function iniciar() {
    const nome = $("#auditorNome").textContent.trim();
    $("#auditorIni").textContent = nome.split(/\s+/).map(p => p[0]).slice(0, 2).join("").toUpperCase() || "?";
    try { S.opcoes = await api("/opcoes/"); } catch (e) { toast(e.message, "erro"); return; }
    ligar();
    const hash = location.hash.slice(1);
    const dia = /^\d{4}-\d{2}-\d{2}$/.test(hash) ? hash : app.dataset.ontem;
    await carregarMes(dia.slice(0, 7), dia);
  }
  iniciar();
})();
