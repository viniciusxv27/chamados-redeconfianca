/**
 * Links que chegam do portal (notificações, bloqueios): o que o app sabe abrir
 * vira tela nativa; o resto abre o portal num navegador dentro do app.
 */
import { type Href, router } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';

import { URL_PORTAL } from '@/services/api';

/** URL do portal (o que vem nas notificações) → tela do módulo no app. Ordem importa: o específico antes. */
const ROTAS_DE_MODULO: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^\/impulso\/metas\/nova\/?$/, () => '/modulo/impulso/nova'],
  [/^\/impulso\/metas\/solicitacoes\/?$/, () => '/modulo/impulso/solicitacoes'],
  [/^\/impulso\/metas\/(\d+)\/editar\/?$/, (m) => `/modulo/impulso/editar/${m[1]}`],
  [/^\/impulso\/metas\/(\d+)\/duplicar\/solicitar\/?$/, (m) => `/modulo/impulso/duplicar/${m[1]}`],
  [/^\/impulso\/conectar\/conferir\/?$/, () => '/modulo/impulso/conectar/conferir'],
  [/^\/impulso\/conectar\/(\d+)\/?$/, (m) => `/modulo/impulso/conectar/${m[1]}`],
  [/^\/impulso\/conectar\/?$/, () => '/modulo/impulso/conectar'],
  [/^\/impulso\/inovar\/nova\/?$/, () => '/modulo/impulso/inovar/nova'],
  [/^\/impulso\/inovar\/?$/, () => '/modulo/impulso/inovar'],
  [/^\/impulso\/metas\/(\d+)\/?$/, (m) => `/modulo/impulso/${m[1]}`],
  [/^\/impulso\/metas\/?$/, () => '/modulo/impulso/metas'],
  [/^\/impulso\/(acompanhamento\/?)?$/, () => '/modulo/impulso'], // Conectar, Inovar etc. seguem no portal
  [/^\/ponto\/solicitacoes\/(\d+)\/?/, (m) => `/modulo/ponto/${m[1]}`],
  [/^\/ponto\/dp\/?$/, () => '/modulo/ponto/caixa'],
  [/^\/ponto\/solicitacoes\/?$/, () => '/modulo/ponto/solicitacoes'],
  [/^\/advertencias\/nova\/?$/, () => '/modulo/advertencias/form'],
  [/^\/advertencias\/importar\/?$/, () => '/modulo/advertencias/importar'],
  [/^\/advertencias\/gestores\/?$/, () => '/modulo/advertencias/gestores'],
  [/^\/advertencias\/(\d+)\/editar\/?$/, (m) => `/modulo/advertencias/form?id=${m[1]}`],
  [/^\/advertencias\/(\d+)\/?$/, (m) => `/modulo/advertencias/${m[1]}`],
  [/^\/advertencias\/?$/, () => '/modulo/advertencias'],
  [/^\/ponto\/escala\/grupos\/aprovacao\/?$/, () => '/modulo/ponto/escala-aprovacao'],
  [/^\/users\/colaborador\/(\d+)\/?$/, (m) => `/modulo/usuarios/colaborador/${m[1]}`],
  [/^\/ponto\/escala\/grupos\/?$/, () => '/modulo/ponto/escala-grupos'],
  [/^\/ponto\/escala\/pedidos-dp\/?$/, () => '/modulo/ponto/escala-pedidos'],
  [/^\/ponto\/escala\/irregularidades\/?$/, () => '/modulo/ponto/escala-irregularidades'],
  [/^\/ponto\/escala\/lojas\/?$/, () => '/modulo/ponto/escala-lojas'],
  [/^\/ponto\/escala\/acessos\/?$/, () => '/modulo/ponto/escala-acessos'],
  [/^\/ponto\/bloqueado\/?$/, () => '/modulo/ponto/bater'],
  [/^\/ponto\/ajustes\/?$/, () => '/modulo/ponto/ajustes'],
  [/^\/ponto\/equipe\/?$/, () => '/modulo/ponto/equipe'],
  [/^\/ponto\/folhas\/?$/, () => '/modulo/ponto/folha-mes'],
  [/^\/ponto\/relatorio\/?$/, () => '/modulo/ponto/relatorio'],
  [/^\/ponto\/faltas\/?$/, () => '/modulo/ponto/faltas'],
  [/^\/ponto\/assiduidade\/?$/, () => '/modulo/ponto/assiduidade'],
  [/^\/ponto\/escala\/?$/, () => '/modulo/ponto/escala'],
  [/^\/ferias\/equipe\/?$/, () => '/modulo/ponto/ferias-equipe'],
  [/^\/ferias\/?$/, () => '/modulo/ponto/ferias'],
  [/^\/folha-ponto\/admin\/importar\/?$/, () => '/modulo/folha_ponto/importar'],
  [/^\/folha-ponto\/admin\/acessos\/?$/, () => '/modulo/folha_ponto/acessos'],
  [/^\/folha-ponto\/admin\/?$/, () => '/modulo/folha_ponto/admin'],
  [/^\/folha-ponto\/(\d+)\/?$/, (m) => `/modulo/folha_ponto/${m[1]}`],
  [/^\/folha-ponto\/?$/, () => '/modulo/folha_ponto'],
  [/^\/ponto\/?$/, () => '/modulo/ponto'], // "Meu ponto" do Tangerino mora em /ponto/
  [/^\/contracheque\/admin\/informes\/?$/, () => '/modulo/contracheque/gestao/informes'],
  [/^\/contracheque\/admin\/?$/, () => '/modulo/contracheque/gestao'],
  [/^\/contracheque\/informes\/(\d+)\/?$/, (m) => `/modulo/contracheque/informe/${m[1]}`],
  [/^\/contracheque\/(\d+)\/?$/, (m) => `/modulo/contracheque/${m[1]}`],
  [/^\/contracheque\/?$/, () => '/modulo/contracheque'],
  [/^\/documentos\/(\d+)\/?$/, (m) => `/modulo/documentos/${m[1]}`],
  [/^\/documentos\/?$/, () => '/modulo/documentos'],
  [/^\/checklists\/view\/(\d+)\/?$/, (m) => `/modulo/checklists/${m[1]}`],
  [/^\/checklists\/admin\/approvals\/?$/, () => '/modulo/checklists/gestao/aprovacoes'],
  [/^\/checklists\/admin\/pending-assignments\/?$/, () => '/modulo/checklists/gestao/pendentes'],
  [/^\/checklists\/my\/?$/, () => '/modulo/checklists/lista'],
  [/^\/checklists\/today\/?$/, () => '/modulo/checklists'],
  [/^\/checklists\/?$/, () => '/modulo/checklists'],
  [/^\/cameras\/alertas\/(\d+)\/?$/, (m) => `/modulo/cameras/alerta/${m[1]}`],
  [/^\/cameras\/alertas\/?$/, () => '/modulo/cameras/alertas'],
  [/^\/cameras\/loja\/(\d+)\/?$/, (m) => `/modulo/cameras/loja/${m[1]}`],
  [/^\/cameras\/indicadores\/?$/, () => '/modulo/cameras/indicadores'],
  [/^\/cameras\/aprendizado\/?$/, () => '/modulo/cameras/aprendizado'],
  [/^\/cameras\/configuracao\/(\d+)\/?$/, (m) => `/modulo/cameras/gravador/${m[1]}`],
  [/^\/cameras\/configuracao\/?$/, () => '/modulo/cameras/configuracao'],
  [/^\/cameras\/?$/, () => '/modulo/cameras'],
  [/^\/quadro-hc\/importar\/?$/, () => '/modulo/quadro_hc/importar'],
  [/^\/quadro-hc\/acessos\/?$/, () => '/modulo/quadro_hc/acessos'],
  [/^\/quadro-hc\/?$/, () => '/modulo/quadro_hc'],
  [/^\/cursos\/gestao\/cobrar\/?$/, () => '/modulo/cursos/cobrar'],
  [/^\/cursos\/gestao\/novo\/?$/, () => '/modulo/cursos/curso'],
  [/^\/cursos\/gestao\/(\d+)\/editar\/?$/, (m) => `/modulo/cursos/curso?id=${m[1]}`],
  [/^\/cursos\/gestao\/(\d+)\/capacitacao\/?$/, (m) => `/modulo/cursos/capacitacao?id=${m[1]}`],
  [/^\/cursos\/gestao\/?$/, () => '/modulo/cursos/gestao'],
  [/^\/cursos\/historico\/(\d+)\/?$/, (m) => `/modulo/cursos/analitico?id=${m[1]}`],
  [/^\/cursos\/historico\/?$/, () => '/modulo/cursos/historico'],
  [/^\/cursos\/bloqueado\/?$/, () => '/modulo/cursos'],
  [/^\/cursos\/?$/, () => '/modulo/cursos'],
  [/^\/prizes\/my-redemptions\/?$/, () => '/modulo/mercadinho/resgates'],
  [/^\/prizes\/manage\/?$/, () => '/modulo/mercadinho/gestao'],
  [/^\/prizes\/redemptions\/?$/, () => '/modulo/mercadinho/gestao/resgates'],
  [/^\/prizes\/sugestoes\/?$/, () => '/modulo/mercadinho/gestao/sugestoes'],
  [/^\/prizes\/discounts\/?$/, () => '/modulo/mercadinho/gestao/descontos'],
  [/^\/prizes\/(\d+)\/edit\/?$/, (m) => `/modulo/mercadinho/gestao/premio?id=${m[1]}`],
  [/^\/prizes\/?$/, () => '/modulo/mercadinho'],
  [/^\/facilitador\/?$/, () => '/modulo/facilitador'],
  [/^\/power-bi\/metas\/?$/, () => '/modulo/power_bi_metas'],
  [/^\/power-bi\/?$/, () => '/modulo/power_bi'],
  [/^\/agenda\/transcricoes\/nova\/?$/, () => '/modulo/agenda/gravar'],
  [/^\/agenda\/transcricoes\/(\d+)\/?$/, (m) => `/modulo/agenda/transcricao/${m[1]}`],
  [/^\/agenda\/transcricoes\/?$/, () => '/modulo/agenda/transcricoes'],
  [/^\/agenda\/solicitacoes\/?$/, () => '/modulo/agenda/solicitacoes'],
  [/^\/agenda\/(usuario|disponibilidade|solicitar)\/(\d+)\/?$/, (m) => `/modulo/agenda/pessoa/${m[2]}`],
  [/^\/agenda\/?$/, () => '/modulo/agenda'],
  [/^\/simulator\/tabela\/?$/, () => '/modulo/simulador/tabela'],
  [/^\/simulator\/?$/, () => '/modulo/simulador'],
  [/^\/gestao-metas\/(\d{4}-\d{2})\/?$/, (m) => `/modulo/gestao_metas/${m[1]}`],
  [/^\/gestao-metas\/(\d{4}-\d{2})\/historico\/?$/, (m) => `/modulo/gestao_metas/historico?codigo=${m[1]}`],
  [/^\/gestao-metas\/importar\/?$/, () => '/modulo/gestao_metas/importar'],
  [/^\/gestao-metas\/importacoes\/(\d+)\/?$/, (m) => `/modulo/gestao_metas/importacao/${m[1]}`],
  [/^\/gestao-metas\/lojas\/?$/, () => '/modulo/gestao_metas/lojas'],
  [/^\/gestao-metas\/acessos\/?$/, () => '/modulo/gestao_metas/acessos'],
  [/^\/gestao-metas\/?$/, () => '/modulo/gestao_metas'],
  [/^\/progresso\/pessoa\/(\d+)\/?$/, (m) => `/modulo/progresso/pessoa/${m[1]}`],
  [/^\/progresso\/painel\/?$/, () => '/modulo/progresso/painel'],
  [/^\/progresso\/?$/, () => '/modulo/progresso'],
  [/^\/assistente\/documentos\/(\d+)\/?$/, (m) => `/modulo/assistente/documento/${m[1]}`],
  [/^\/assistente\/documentos\/?$/, () => '/modulo/assistente/documentos'],
  [/^\/assistente\/?$/, () => '/modulo/assistente'],
  [/^\/cartoes\/acessos\/?$/, () => '/modulo/cartoes/acessos'],
  [/^\/cartoes\/novo\/?$/, () => '/modulo/cartoes/novo'],
  [/^\/cartoes\/fatura\/?$/, () => '/modulo/cartoes/fatura'],
  [/^\/cartoes\/(\d+)\/fatura\/?$/, (m) => `/modulo/cartoes/conciliar?cartao=${m[1]}`],
  [/^\/cartoes\/(\d+)\/gasto\/?$/, (m) => `/modulo/cartoes/gasto?cartao=${m[1]}`],
  [/^\/cartoes\/(\d+)\/?$/, (m) => `/modulo/cartoes/${m[1]}`],
  [/^\/cartoes\/?$/, () => '/modulo/cartoes'],
  [/^\/financeiro\/titulo\/(\d+)\/?$/, (m) => `/modulo/financeiro/titulo/${m[1]}`],
  [/^\/financeiro\/notas\/(\d+)\/?$/, (m) => `/modulo/financeiro/nota/${m[1]}`],
  [/^\/financeiro\/notas\/?$/, () => '/modulo/financeiro/notas'],
  [/^\/financeiro\/pagar\/?$/, () => '/modulo/financeiro/titulos?tipo=PAGAR'],
  [/^\/financeiro\/receber\/vendas\/?$/, () => '/modulo/financeiro/receber-vendas'],
  [/^\/financeiro\/receber\/?$/, () => '/modulo/financeiro/titulos?tipo=RECEBER'],
  [/^\/financeiro\/pagas\/?$/, () => '/modulo/financeiro/baixas?tipo=PAGAR'],
  [/^\/financeiro\/recebidas\/?$/, () => '/modulo/financeiro/baixas?tipo=RECEBER'],
  [/^\/financeiro\/baixas\/?$/, () => '/modulo/financeiro/titulos?lote=1'],
  [/^\/financeiro\/bancos\/(\d+)\/?$/, (m) => `/modulo/financeiro/conta/${m[1]}`],
  [/^\/financeiro\/bancos\/?$/, () => '/modulo/financeiro/bancos'],
  [/^\/financeiro\/caixa\/?$/, () => '/modulo/financeiro/caixa'],
  [/^\/financeiro\/fechamento\/?$/, () => '/modulo/financeiro/fechamento'],
  [/^\/financeiro\/plano\/?$/, () => '/modulo/financeiro/plano'],
  [/^\/financeiro\/auditoria\/?$/, () => '/modulo/financeiro/auditoria'],
  [/^\/financeiro\/?$/, () => '/modulo/financeiro'],
  [/^\/rotina-adm\/lvut\/(\d+)\/?$/, (m) => `/modulo/rotina_adm/contagem/${m[1]}`],
  [/^\/rotina-adm\/lvut\/?$/, () => '/modulo/rotina_adm/contagem'],
  [/^\/rotina-adm\/guardiao\/(missoes|lvut|agenda|destaque)\/?$/, (m) => `/modulo/rotina_adm/guardiao/${m[1]}`],
  [/^\/rotina-adm\/guardiao\/?$/, () => '/modulo/rotina_adm/guardiao'],
  [/^\/rotina-adm\/ranking\/?$/, () => '/modulo/rotina_adm/guardiao/destaque'],
  [/^\/rotina-adm\/checklist\/?$/, () => '/modulo/rotina_adm/checklist-editar'],
  [/^\/rotina-adm\/acessos\/?$/, () => '/modulo/rotina_adm/acessos'],
  [/^\/rotina-adm\/?$/, () => '/modulo/rotina_adm'],
  [/^\/email\/?$/, () => '/modulo/email'],
  [/^\/fibras\/(\d+)\/chat\/?$/, (m) => `/modulo/fibras/chat/${m[1]}`],
  [/^\/fibras\/(\d+)\/?$/, (m) => `/modulo/fibras/venda/${m[1]}`],
  [/^\/fibras\/?$/, () => '/modulo/fibras'],
  [/^\/acompanhamento-fibras\/(\d+)\/?$/, (m) => `/modulo/acompanhamento_fibras/venda/${m[1]}`],
  [/^\/acompanhamento-fibras\/?$/, () => '/modulo/acompanhamento_fibras'],
  [/^\/contestacao\/(\d+)\/?$/, (m) => `/modulo/contestacao/contestacao/${m[1]}`],
  [/^\/contestacao\/minhas\/?$/, () => '/modulo/contestacao/minhas'],
  [/^\/contestacao\/gerenciar\/?$/, () => '/modulo/contestacao/gestao'],
  [/^\/contestacao\/dashboard\/?$/, () => '/modulo/contestacao/gestao/dashboard'],
  [/^\/contestacao\/historico\/?$/, () => '/modulo/contestacao/gestao/historico'],
  [/^\/contestacao\/?$/, () => '/modulo/contestacao'],
  [/^\/renova\/nova\/?$/, () => '/modulo/renova/nova'],
  [/^\/renova\/gestao\/?$/, () => '/modulo/renova/gestao'],
  [/^\/renova\/tabela\/?$/, () => '/modulo/renova/tabela'],
  [/^\/renova\/passo-a-passo\/?$/, () => '/modulo/renova/passo-a-passo'],
  [/^\/renova\/(\d+)\/?$/, (m) => `/modulo/renova/${m[1]}`],
  [/^\/renova\/?$/, () => '/modulo/renova'],
  [/^\/orcamentos-compras\/novo\/?$/, () => '/modulo/orcamentos_compras/novo'],
  [/^\/orcamentos-compras\/configuracoes\/?$/, () => '/modulo/orcamentos_compras/configuracoes'],
  [/^\/orcamentos-compras\/analise-precos\/(\d+)\/?$/, (m) => `/modulo/orcamentos_compras/analise/${m[1]}`],
  [/^\/orcamentos-compras\/analise-precos\/?$/, () => '/modulo/orcamentos_compras/analise'],
  [/^\/orcamentos-compras\/(\d+)\/?$/, (m) => `/modulo/orcamentos_compras/${m[1]}`],
  [/^\/orcamentos-compras\/?$/, () => '/modulo/orcamentos_compras'],
  [/^\/rescisoes\/nova\/?$/, () => '/modulo/rescisoes/form'],
  [/^\/rescisoes\/configuracoes\/?$/, () => '/modulo/rescisoes/configuracoes'],
  [/^\/rescisoes\/(\d+)\/editar\/?$/, (m) => `/modulo/rescisoes/form?id=${m[1]}`],
  [/^\/rescisoes\/(\d+)\/?$/, (m) => `/modulo/rescisoes/${m[1]}`],
  [/^\/rescisoes\/?$/, () => '/modulo/rescisoes'],
  [/^\/contatos\/gestores\/?$/, () => '/modulo/contatos/gestores'],
  [/^\/contatos\/?$/, () => '/modulo/contatos'],
  [/^\/vendas\/nova\/?$/, () => '/modulo/vendas/nova'],
  [/^\/vendas\/resultado\/?$/, () => '/modulo/vendas/resultado'],
  [/^\/vendas\/painel\/([a-z-]+)\/?$/, (m) => `/modulo/vendas/painel?pagina=${m[1]}`],
  [/^\/vendas\/painel\/?$/, () => '/modulo/vendas/painel'],
  [/^\/vendas\/parciais\/([a-z-]+)\/?$/, (m) => `/modulo/vendas/parciais?pagina=${m[1]}`],
  [/^\/vendas\/parciais\/?$/, () => '/modulo/vendas/parciais'],
  [/^\/vendas\/d1\/minhas\/?$/, () => '/modulo/vendas/d1/minhas'],
  [/^\/vendas\/d1\/?$/, () => '/modulo/vendas/d1'],
  [/^\/vendas\/acessos\/?$/, () => '/modulo/vendas/acessos'],
  [/^\/vendas\/parametros\/?$/, () => '/modulo/vendas/parametros'],
  [/^\/vendas\/exportar\/?$/, () => '/modulo/vendas/lista?exportar=1'],
  [/^\/vendas\/historico\/?$/, () => '/modulo/vendas/historico'],
  [/^\/vendas\/orcamentos\/?$/, () => '/modulo/vendas/orcamento'],
  [/^\/vendas\/precos\/importar\/?$/, () => '/modulo/vendas/importar'],
  [/^\/vendas\/precos\/novo\/?$/, () => '/modulo/vendas/produto-novo'],
  [/^\/vendas\/precos\/?$/, () => '/modulo/vendas/precos'],
  [/^\/vendas\/clientes\/(\d+)\/?$/, (m) => `/modulo/vendas/cliente/${m[1]}`],
  [/^\/vendas\/clientes\/?$/, () => '/modulo/vendas/clientes'],
  [/^\/vendas\/(\d+)\/editar\/?$/, (m) => `/modulo/vendas/editar/${m[1]}`],
  [/^\/vendas\/(\d+)\/?$/, (m) => `/modulo/vendas/${m[1]}`],
  [/^\/vendas\/?$/, () => '/modulo/vendas'],
  [/^\/sap\/renova\/?$/, () => '/modulo/renova/sap'],
  [/^\/sap\/vendas\/?$/, () => '/modulo/sap/vendas'],
  [/^\/sap\/painel\/?$/, () => '/modulo/sap/painel'],
  [/^\/sap\/gestores\/?$/, () => '/modulo/sap/gestores'],
  [/^\/sap\/estoque\/renova-historico\/?$/, () => '/modulo/sap/vouchers'],
  [/^\/sap\/estoque-lp\/?$/, () => '/modulo/sap/estoque-lp'],
  [/^\/sap\/estoque\/?$/, () => '/modulo/sap/estoque'],
  [/^\/sap\/?$/, () => '/modulo/sap/auditoria'],
  [/^\/compliments\/mural\/?$/, () => '/reconhecimento'],
  [/^\/compliments\/create\/?$/, () => '/reconhecimento?dar=1'],
  [/^\/communications\/create\/?$/, () => '/comunicado/novo'],
  [/^\/users\/manage\/users\/(\d+)\/profile\/?$/, (m) => `/modulo/usuarios/${m[1]}`],
  [/^\/users\/manage\/users\/?$/, () => '/modulo/usuarios'],
  [/^\/tickets\/?$/, () => '/chamados'],
  [/^\/users\/manage\/users\/(\d+)\/edit\/?$/, (m) => `/modulo/usuarios/${m[1]}`],
  [/^\/users\/manage\/groups\/?$/, () => '/modulo/usuarios/grupos'],
  [/^\/users\/manage\/users\/pre-register\/?$/, () => '/modulo/usuarios/pre-cadastro'],
  [/^\/(users\/profile|notifications\/settings)\/?$/, () => '/perfil'],
  [/^\/facilitador\/(\d+)\/?$/, (m) => `/modulo/facilitador/${m[1]}`],
  [/^\/social\/(\d+)\/?$/, (m) => `/feed/${m[1]}`], // aviso de comentário no Feed da rede
  [/^\/social\/?$/, () => '/feed'],
];

/**
 * Abre uma página do portal (ou um endereço de fora) DENTRO do app: tela /portal com WebView,
 * já logada no portal pela ponte do token (api_mobile/portal_sessao.py). Nada vai para o navegador.
 */
export function abrirNoPortal(caminho: string, titulo?: string, opcoes?: { paisagem?: boolean }) {
  router.push({ pathname: '/portal' as Href as never, params: { caminho, ...(titulo ? { titulo } : {}), ...(opcoes?.paisagem ? { paisagem: '1' } : {}) } });
  return Promise.resolve();
}

/** Só para o que a WebView não sabe abrir (arquivo para baixar e salvar fora do app). */
export function abrirNoNavegador(url: string) {
  const completo = /^https?:\/\//.test(url) ? url : `${URL_PORTAL}${url.startsWith('/') ? '' : '/'}${url}`;
  return WebBrowser.openBrowserAsync(completo, { presentationStyle: WebBrowser.WebBrowserPresentationStyle.PAGE_SHEET });
}

/** Abre o link de uma notificação. Devolve true se virou tela do app. */
export function abrirLink(link: string | null) {
  if (!link) return false;
  // E-mail novo (webmail/avisos.py): /email/#m=<uid> abre a mensagem.
  const emailNovo = link.match(/\/email\/?(?:\?[^#]*)?#m=(\d+)/);
  if (emailNovo) {
    router.push(`/modulo/email/${emailNovo[1]}` as Href);
    return true;
  }
  let caminho = link;
  let busca = '';
  try {
    const url = new URL(link, URL_PORTAL);
    if (url.origin === new URL(URL_PORTAL).origin) {
      caminho = url.pathname;
      busca = url.search; // ?aba=, ?tab= etc. seguem para a tela do app
    }
  } catch {
    // link estranho: tenta como veio
  }
  const chamado = caminho.match(/^\/tickets\/(\d+)\/?/);
  if (chamado) {
    router.push({ pathname: '/chamado/[id]', params: { id: chamado[1] } });
    return true;
  }
  const comunicado = caminho.match(/^\/communications\/(\d+)\/?/);
  if (comunicado) {
    router.push({ pathname: '/comunicado/[id]', params: { id: comunicado[1] } });
    return true;
  }
  // Módulos: a mesma URL da web → a tela do app. Sem acesso, a própria tela mostra o 403 do servidor.
  for (const [padrao, destino] of ROTAS_DE_MODULO) {
    const achou = caminho.match(padrao);
    if (achou) {
      const alvo = destino(achou);
      router.push((busca && !alvo.includes('?') ? `${alvo}${busca}` : alvo) as Href);
      return true;
    }
  }
  void abrirNoPortal(link);
  return false;
}
