/**
 * Módulo Rotina ADM (/api/mobile/v1/m/rotina_adm/): central da loja, check-list, agenda semanal,
 * contagem LVUT por bipagem (lista do SAP, cada bip gravado na hora), Centro de Recuperação LVUT,
 * Missão Guardião e acessos. As ações passam pelas próprias views do portal: as mensagens são as da web.
 */
import { api } from '../api';
import type { ChamadoResumo } from '../tipos';

const BASE = '/m/rotina_adm';

export type Papel = 'SUPERADMIN' | 'GESTOR' | 'VISUALIZADOR';
export type Loja = { id: number; nome: string };
export type Opcao = { valor: string; nome: string };
export type ItemEscolha = { id: number; nome: string; detalhe?: string };
export type Categoria = 'SMARTPHONES' | 'ELETRONICOS' | 'SIMCARD' | 'PELICULAS';
export type Tom = 'verde' | 'amarelo' | 'vermelho' | 'azul' | 'cinza';

export type ContagemEstoque = {
  id: number;
  categoria: Categoria;
  categoria_nome: string;
  data: string;
  divergencias: number;
  itens: number | null;
  feito_por: string;
  feito_por_curto: string;
  observacao: string;
  regularizada_em: string | null;
  regularizacao: string;
};

export type CategoriaEstoque = {
  chave: Categoria;
  nome: string;
  status: string;
  tom: Tom;
  em_dia: boolean;
  ultima: ContagemEstoque | null;
  aberta: { id: number; lidas: number; total: number; iniciada_em: string | null; iniciada_por: string } | null;
};

export type Divergencia = {
  id: number;
  tipo: 'FALTA' | 'SOBRA';
  tipo_nome: string;
  codigo: string;
  material: string;
  nome: string;
  com_serial: boolean;
  resolvida_em: string | null;
  resolvida_por: string;
  resolucao: string;
  resolucao_nome: string;
  observacao: string;
};

export type Recuperacao = {
  contagens: { contagem: ContagemEstoque; por_item: boolean; abertos: Divergencia[]; resolvidos: Divergencia[] }[];
  protocolo: { pontos: number; pontos_txt: string; maximo: number; resumo: string } | null;
  resolucoes: Opcao[];
  aberto: number;
  faltando: number;
  sobrando: number;
  resolvidos: number;
};

export type LinhaChecklist = {
  id: number;
  titulo: string;
  horario: string | null;
  feito: boolean;
  feito_em: string | null;
  feito_por: string;
  atrasado: boolean;
};

export type Cabecalho = {
  papel: Papel;
  papel_nome: string;
  gestor: boolean;
  superadmin: boolean;
  loja: Loja | null;
  lojas: Loja[];
  pode_marcar: boolean;
  link_grupo_adm: string;
  minha_contagem: { id: number; categoria: string; loja: string } | null;
};

export type Central = Cabecalho & {
  hoje: string;
  hoje_extenso: string;
  chamados_total?: number;
  chamados?: ChamadoResumo[];
  fiscal?: { disponivel: boolean; total: number; mes: number; tem_pdv: boolean; url_web: string | null };
  renova?: {
    disponivel: boolean;
    no_mes: number;
    a_aprovar: number;
    aguardando: number;
    nao_chegaram: number;
    recentes: { id: number; codigo: string; aparelho: string; data: string | null; vendedor: string; situacao: string; tom: Tom; url_web: string }[];
    url_web: string;
  };
  sap_renova?: {
    disponivel: boolean;
    sem_chamado: number;
    sem_chamado_mes: number;
    mes_total: number;
    mes_com_chamado: number;
    recentes: { ordem: string; cliente: string; data: string | null; material: string; valor: number | null; url_web: string | null }[];
    url_web: string | null;
  };
  checklist?: LinhaChecklist[];
  checklist_feitos?: number;
  checklist_pct?: number;
  estoque?: CategoriaEstoque[];
  recuperacao?: Recuperacao;
};

export type AtividadeAgenda = { id: number; titulo: string; descricao: string; inicio: string | null; fim: string | null; categoria: string; cor: string; feita: boolean; perdida: boolean };
export type Agenda = {
  pessoa: { id: number; nome: string };
  propria: boolean;
  gestor: boolean;
  segunda: string;
  semana_anterior: string;
  semana_seguinte: string;
  semana_atual: boolean;
  agenda: { inicio: string; fim: string; foco: number; total: number; feitas: number; dias: { data: string; curto: string; hoje: boolean; itens: AtividadeAgenda[] }[] } | null;
  url_rotina: string;
  pessoas?: ItemEscolha[];
};

export type MontagemChecklist = {
  loja: Loja;
  lojas: { id: number; nome: string; itens: number }[];
  itens: { id: number; titulo: string; horario: string | null; ordem: number }[];
};

export type Acessos = {
  acessos: { id: number; tipo: 'pessoa' | 'grupo'; nome: string; detalhe: string; papel: Papel; papel_nome: string }[];
  papeis: Opcao[];
  link_grupo_adm: string;
  usuarios: ItemEscolha[];
  grupos: ItemEscolha[];
};

// ── Contagem LVUT ───────────────────────────────────────────────────────────
export type ItemEsperado = { t: 's' | 'q'; c: string; m: string; n: string; q?: number };
export type Leitura = { id: number; chave: string; codigo: string; material: string; nome: string; resultado: 'CONTADO' | 'SOBRA'; quando: string; quem: string };
export type Totais = { esperado: number; contados: number; faltando: number; sobras: number; pct: number };
export type ContagemLVUT = {
  id: number;
  categoria: Categoria;
  categoria_nome: string;
  loja: Loja;
  centro: string;
  carga_em: string | null;
  iniciada_em: string | null;
  iniciada_por: string;
  status: 'ABERTA' | 'FINALIZADA';
  aberta: boolean;
  finalizada_em: string | null;
  totais: Totais;
  esperado: ItemEsperado[];
  leituras: Leitura[];
  resultado: ContagemEstoque | null;
  divergencias: Divergencia[];
};
export type ResultadoBip = 'contado' | 'sobra' | 'repetido' | 'serial' | 'outra_categoria' | 'vazio' | 'fechada';
export type RespostaBip = { ok: boolean; resultado: ResultadoBip; mensagem: string; leitura?: Leitura; totais: Totais };

// ── Missão Guardião ─────────────────────────────────────────────────────────
export type StatusMissao = 'cumprida' | 'parcial' | 'perdida' | 'pendente';
export type SituacaoJanela = 'conquistada' | 'recuperada' | 'bloqueada' | 'pendente' | 'perdida' | 'nao_realizada';
export type Missao = {
  chave: string;
  numero: number;
  pilar: string;
  nome: string;
  descricao: string;
  maximo: number;
  pontos: number;
  pontos_txt: string;
  pct_barra: number;
  fonte: string;
  aviso: string;
  resumo: string;
  status: StatusMissao;
  status_nome: string;
  pct?: number | null;
  link?: string | null;
  lancamento?: { data: string | null; valor: number | null; valor_chips?: number | null; observacao: string; lancado_por: string } | null;
  cursos?: { id: number; titulo: string; prazo: string | null; situacao: string; rotulo: string }[];
  indices?: { nome: string; valor: number; valor_txt: string; minimo: number; ok: boolean }[];
  ambientes?: {
    chave: string;
    nome: string;
    ok: boolean;
    aprovado: boolean;
    reprovado: boolean;
    fotos: { id: number; url: string; status: 'PENDENTE' | 'APROVADA' | 'REPROVADA'; status_nome: string; motivo: string; enviada_em: string | null; enviada_por: string }[];
  }[];
  ponto?: {
    elegiveis: number;
    cumpridos: number;
    trabalhados: number;
    conformes: number;
    presenca_txt?: string | null;
    pontual_txt?: string | null;
    faltas?: string[];
    esquecidos?: string[];
    atrasos?: { data: string; minutos: number }[];
  } | null;
  abertas?: ContagemEstoque[];
  detalhe?: { check_prev: number; check_ok: number; rot_prev: number; rot_ok: number; tem_rotina: boolean; dem_prev?: number; dem_ok?: number };
  conquistadas?: number;
  bloqueadas?: number;
  pendentes?: number;
  perdidas?: number;
  total_contagens?: number;
  janelas?: { n: number; de: string; ate: string }[];
  grade?: { chave: Categoria; nome: string; pontos: string; celulas: { janela: number; de: string; ate: string; situacao: SituacaoJanela; situacao_nome: string; atual: boolean; contagem: ContagemEstoque | null }[] }[];
};
export type Nivel = { minimo: number; nome: string; classe: string; icone: string };
export type Faixa = { numero: number; minimo: number; ate: number; nome: string; classe: string; icone: string; estado: 'alcancada' | 'atual' | 'futura'; ultima: boolean };
export type Faixas = { lista: Faixa[]; atual: Faixa; proxima: Faixa | null; falta_txt: string; pct_na_faixa: number; total_txt: string; pct_total: number };
export type CartaoMissao = {
  titulo: string;
  tipo: string;
  prazo: string | null;
  status: 'ATRIBUIDA' | 'EM_ACAO' | 'CUMPRIDA';
  manual: boolean;
  id: number | null;
  atrasada: boolean;
  destino: 'agenda' | 'lvut' | 'missoes' | 'portal' | '';
  link: string;
};
export type Guardiao = {
  pessoa: { id: number; nome: string };
  loja: Loja | null;
  /** As lojas da pessoa, quando ela atende mais de uma (vazio com uma só). */
  lojas?: Loja[];
  /** A loja do setor principal: é a que vale no ranking dos meses antes de dezembro/2026. */
  loja_do_ranking?: Loja | null;
  /** Com mais de uma loja, o ranking é a média delas. */
  media_lojas?: { total: number; total_txt: string; lojas: { id: number; nome: string; total_txt: string }[] } | null;
  gestor: boolean;
  superadmin: boolean;
  proprio: boolean;
  pode_marcar: boolean;
  mes: string;
  mes_atual: boolean;
  meses: Opcao[];
  inicio: string;
  fim: string;
  hoje: string;
  aberto: boolean;
  ciclo: string;
  mes_extenso: string;
  total: number;
  total_txt: string;
  faltam_txt: string;
  nivel: Nivel;
  faixas: Faixas;
  pilares: { chave: string; nome: string; maximo: number; lema: string; pontos: number; pontos_txt: string; pct: number; missoes: Missao[] }[];
  cartoes: CartaoMissao[];
  colunas: { status: CartaoMissao['status']; nome: string; total: number }[];
  abertas: number;
  concluidas: number;
  atrasadas: CartaoMissao[];
  proximas: CartaoMissao[];
  categorias: Opcao[];
  origens: Opcao[];
  por_contagem: string;
  minimo_estoque_total: number;
  minimo_estoque_chips?: number | null;
  url_missoes?: string;
  /** Dezembro/2026 em diante (Ciclo 1): 11 missões, fotos, ponto e homologação. */
  regras_novas?: boolean;
  fotos_por_ambiente?: number;
  homologado?: boolean;
  homologado_em?: string | null;
  homologado_total?: string;
  homologado_difere?: boolean;
  guardioes?: ItemEscolha[];
  estoque_semana: CategoriaEstoque[];
  checklist_hoje: LinhaChecklist[];
  tem_rotina: boolean;
  rotina_hoje: { id: number; titulo: string; inicio: string | null; fim: string | null; feita: boolean }[];
};
export type LinhaDestaque = {
  posicao: number;
  id: number;
  nome: string;
  loja: string;
  total: number;
  total_txt: string;
  nivel: Nivel;
  atras_do_lider: string;
  pct_total: number;
  pilares: { chave: string; pontos_txt: string; maximo: number; pct: number; w: number }[];
  eu: boolean;
  elegivel?: boolean;
  premio?: { confiancas: number; extra: string } | null;
  /** % das fotos do estoque aprovadas: o desempate do Ciclo 1. */
  aprovacao_txt?: string;
};
export type FechamentoGuardiao = {
  dp_validado_em: string | null;
  dp_validado_por: string | null;
  homologado_em: string | null;
  homologado_por: string | null;
  fotos_sem_avaliacao: number;
  pode_fechar: boolean;
  existe: boolean;
  aberto: boolean;
};
export type JornadaGuardiao = {
  numero: number;
  media_txt: string;
  parcial: boolean;
  nivel: Nivel | null;
  bonificacao: string;
  meses: { mes: string; nome: string; ano: number; total_txt: string; homologado: boolean; futuro: boolean; atual: boolean; foco: boolean }[];
};
export type Destaque = {
  mes: string;
  inicio: string;
  fim: string;
  pessoa: { id: number; nome: string };
  linhas: LinhaDestaque[];
  podio: LinhaDestaque[];
  homologado?: boolean;
  destaque_minimo?: number | null;
  minha: LinhaDestaque | null;
  faixas: Faixas;
  pilares: { chave: string; nome: string; maximo: number }[];
  regras_novas?: boolean;
  gestor?: boolean;
  superadmin?: boolean;
  proprio?: boolean;
  aberto?: boolean;
  homologado_em?: string | null;
  premios?: { confiancas: number; extra: string }[];
  jornada?: JornadaGuardiao | null;
  bonificacao?: { nome: string; classe: string; texto: string }[];
  /** Só para quem gere (Operações/SUPERADMIN), do Ciclo 1 em diante. */
  fechamento?: FechamentoGuardiao | null;
};

/** Foto escolhida no aparelho (o FormData do React Native aceita { uri, name, type }). */
export type FotoLocal = { uri: string; nome: string; tipo: string };

export type Mensagem = { mensagem: string };

// ── Chips e Películas com os consultores (Visão Guardião, 09/12/2026) ──────
export type ItemChip = {
  id: number;
  tipo: 'CHIP' | 'PELICULA';
  tipo_nome: string;
  codigo: string;
  descricao: string;
  quantidade: number;
  consultor: { id: number; nome: string } | null;
  situacao: 'COM_CONSULTOR' | 'VENDIDO' | 'DEVOLVIDO' | 'DIVERGENTE';
  situacao_nome: string;
  motivo: string;
  motivo_nome: string;
  detalhe: string;
  entregue_em: string | null;
  entregue_por: string;
  observacao: string;
  venda_id: string;
  venda_data: string | null;
  venda_vendedor: string;
  venda_nf: string;
  conferido_em: string | null;
};

export type TotaisChips = { total: number; em_maos: number; vendidos: number; divergentes: number; devolvidos: number };

export type FiltroChips = { loja?: number | null; consultor?: number | null; tipo?: string; situacao?: string; motivo?: string; busca?: string };

export type Chips = {
  loja: Loja | null;
  gestor: boolean;
  lojas: Loja[];
  tipos: Opcao[];
  situacoes: Opcao[];
  motivos: Opcao[];
  resolucoes: Opcao[];
  pode_registrar: boolean;
  consultores: { id: number; nome: string }[];
  totais: TotaisChips | null;
  totais_filtro?: TotaisChips;
  resumo: ({ consultor: { id: number; nome: string } | null } & { recebidos: number; vendidos: number; em_maos: number; divergentes: number; devolvidos: number; chips: number; peliculas: number })[];
  itens: ItemChip[];
  itens_total: number;
  limite?: number;
  divergentes: ItemChip[];
  ultima_conferencia?: string | null;
  conferindo?: boolean;
  url_web?: string;
};

export type EntregaChips = {
  loja?: number | null;
  consultor: number;
  data?: string;
  observacao?: string;
  /** CHIP | PELICULA com `codigos` (um por linha), ou modo "quantidade" (película sem serial). */
  tipo?: string;
  codigos?: string;
  modo?: 'quantidade';
  descricao?: string;
  quantidade?: number;
};

export type AcaoChips = {
  loja?: number | null;
  acao: 'transferir' | 'devolver' | 'baixar' | 'tratar';
  itens: number[];
  para?: number;
  quantidade?: number;
  resolucao?: string;
  observacao?: string;
};

/** Só os parâmetros com valor (loja/pessoa/mes/semana vazios não vão). */
function params(p: Record<string, string | number | null | undefined>) {
  return Object.fromEntries(Object.entries(p).filter(([, v]) => v !== null && v !== undefined && v !== ''));
}

export const rotinaAdm = {
  async central(loja?: number | null) {
    const { data } = await api.get<Central>(`${BASE}/inicio/`, { params: params({ loja }), timeout: 45000 });
    return data;
  },
  async agenda(pessoa?: number | null, semana?: string | null) {
    const { data } = await api.get<Agenda>(`${BASE}/agenda/`, { params: params({ pessoa, semana }) });
    return data;
  },
  async marcar(itemId: number, feito: boolean) {
    const { data } = await api.post<{ ok: boolean; feito: boolean; hora?: string; quem?: string }>(`${BASE}/checklist/${itemId}/marcar/`, { feito });
    return data;
  },
  async montagem(loja?: number | null) {
    const { data } = await api.get<MontagemChecklist>(`${BASE}/checklist/editar/`, { params: params({ loja }) });
    return data;
  },
  async editarChecklist(campos: { acao: string; loja: number; item?: number; titulo?: string; horario?: string; origem?: number; substituir?: boolean }) {
    const { data } = await api.post<MontagemChecklist & Mensagem>(`${BASE}/checklist/editar/`, campos);
    return data;
  },
  async acessos() {
    const { data } = await api.get<Acessos>(`${BASE}/acessos/`);
    return data;
  },
  async editarAcessos(campos: { acao: string; papel?: string; alvo?: string; acesso?: number; link_grupo_whatsapp?: string }) {
    const { data } = await api.post<Acessos & Mensagem>(`${BASE}/acessos/`, campos);
    return data;
  },
  // Contagem LVUT
  async iniciar(categoria: Categoria, loja?: number | null) {
    const { data } = await api.post<Mensagem & { contagem: ContagemLVUT }>(`${BASE}/lvut/iniciar/`, { categoria, loja }, { timeout: 150000 });
    return data;
  },
  async retomar() {
    const { data } = await api.get<{ contagem: number | null }>(`${BASE}/lvut/retomar/`);
    return data;
  },
  async contagem(id: number) {
    const { data } = await api.get<ContagemLVUT>(`${BASE}/lvut/${id}/`, { timeout: 45000 });
    return data;
  },
  async bipar(id: number, codigo: string) {
    const { data } = await api.post<RespostaBip>(`${BASE}/lvut/${id}/bipar/`, { codigo });
    return data;
  },
  async desfazer(id: number, leitura: number) {
    const { data } = await api.post<{ ok: boolean; erro: string; totais: Totais; leituras: Leitura[] }>(`${BASE}/lvut/${id}/desfazer/`, { leitura });
    return data;
  },
  async estado(id: number) {
    const { data } = await api.get<{ ok: boolean; status: 'ABERTA' | 'FINALIZADA'; totais: Totais; leituras: Leitura[] }>(`${BASE}/lvut/${id}/estado/`);
    return data;
  },
  async finalizar(id: number) {
    const { data } = await api.post<Mensagem & { contagem: ContagemLVUT }>(`${BASE}/lvut/${id}/finalizar/`, {}, { timeout: 60000 });
    return data;
  },
  async recuperacao(loja?: number | null) {
    const { data } = await api.get<Recuperacao & { loja: Loja; pode_marcar: boolean }>(`${BASE}/recuperacao/`, { params: params({ loja }) });
    return data;
  },
  async resolver(campos: { acao?: 'localizar' | 'contagem'; loja?: number | null; codigo?: string; contagem?: number; regularizacao?: string; divergencia?: number; resolucao?: string; observacao?: string }) {
    const { data } = await api.post<Mensagem & Recuperacao & { loja: Loja; pode_marcar: boolean }>(`${BASE}/recuperacao/`, campos);
    return data;
  },
  // Missão Guardião
  async guardiao(pessoa?: number | null, mes?: string | null, loja?: number | null) {
    const { data } = await api.get<Guardiao>(`${BASE}/guardiao/`, { params: params({ pessoa, mes, loja }), timeout: 45000 });
    return data;
  },
  async destaque(pessoa?: number | null, mes?: string | null) {
    const { data } = await api.get<Destaque>(`${BASE}/guardiao/destaque/`, { params: params({ pessoa, mes }), timeout: 90000 });
    return data;
  },
  async lancar(campos: { acao: string; pessoa?: number; mes?: string; loja?: number; data?: string; valor?: string; valor_chips?: string; observacao?: string }) {
    const { data } = await api.post<Mensagem>(`${BASE}/guardiao/lancar/`, campos);
    return data;
  },
  /** Organização de Loja: enviar fotos (multipart), excluir, aprovar ou reprovar (com motivo). */
  async fotoGuardiao(campos: { acao: 'enviar' | 'excluir' | 'aprovar' | 'reprovar'; pessoa?: number; mes?: string; loja?: number; ambiente?: string; foto?: number; motivo?: string; fotos?: FotoLocal[] }) {
    const { fotos, ...resto } = campos;
    if (fotos?.length) {
      const corpo = new FormData();
      Object.entries(resto).forEach(([k, v]) => {
        if (v !== undefined && v !== null) corpo.append(k, String(v));
      });
      fotos.forEach((f) => corpo.append('fotos', { uri: f.uri, name: f.nome, type: f.tipo } as unknown as Blob));
      const { data } = await api.post<Mensagem>(`${BASE}/guardiao/foto/`, corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 180000 });
      return data;
    }
    const { data } = await api.post<Mensagem>(`${BASE}/guardiao/foto/`, resto);
    return data;
  },
  /** Fechamento do mês: DP valida a assiduidade, Operações homologa, SUPERADMIN reabre. */
  async fechamentoGuardiao(campos: { acao: 'validar_dp' | 'homologar' | 'reabrir'; pessoa?: number; mes?: string }) {
    const { data } = await api.post<Mensagem>(`${BASE}/guardiao/fechamento/`, campos, { timeout: 120000 });
    return data;
  },
  async regularizar(contagemId: number, campos: { pessoa?: number; mes?: string; loja?: number; regularizacao: string }) {
    const { data } = await api.post<Mensagem>(`${BASE}/guardiao/contagem/${contagemId}/regularizar/`, campos);
    return data;
  },
  async chips(f: FiltroChips) {
    const { data } = await api.get<Chips>(`${BASE}/guardiao/chips/`, { params: params({ ...f }), timeout: 45000 });
    return data;
  },
  async chipsEntregar(campos: EntregaChips) {
    const { data } = await api.post<Mensagem>(`${BASE}/guardiao/chips/entregar/`, campos);
    return data;
  },
  async chipsAcao(campos: AcaoChips) {
    const { data } = await api.post<Mensagem>(`${BASE}/guardiao/chips/acao/`, campos);
    return data;
  },
  async chipsConferir(loja?: number | null) {
    const { data } = await api.post<Mensagem>(`${BASE}/guardiao/chips/conferir/`, params({ loja }), { timeout: 120000 });
    return data;
  },
  async missao(campos: { acao: 'nova' | 'mover' | 'excluir'; pessoa?: number; mes?: string; loja?: number; titulo?: string; prazo?: string; origem?: string; missao?: number; status?: string }) {
    const { data } = await api.post<Mensagem>(`${BASE}/guardiao/missao/`, campos);
    return data;
  },
};
