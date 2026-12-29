/**
 * Módulo Orçamentos de Compras: o /orcamentos-compras/ do portal (cotações, resposta da Diretoria e análise de
 * preços com IA). API em api_mobile/modulos/orcamentos_compras.py; toda gravação usa as regras da web.
 */
import { api } from '../api';

const BASE = '/m/orcamentos_compras';
const LONGO = 180000; // a IA leva até 1 minuto e os anexos podem ser muitos

export type Opcao = { valor: string; rotulo: string };
/** Arquivo escolhido no celular (câmera, galeria ou documento). */
export type ArquivoLocal = { uri: string; nome: string; tipo: string; tamanho?: number };
export type Feito = { mensagem: string; avisos: string[] };
export type Status = 'PENDENTE' | 'APROVADO' | 'NEGADO' | 'PARALISADO';
export type Acesso = { papel: string; superadmin: boolean; pode_lancar: boolean; pode_responder: boolean; pode_configurar: boolean };

export type PedidoResumo = {
  id: number;
  titulo: string;
  status: Status;
  status_nome: string;
  prioridade: string;
  prioridade_nome: string;
  criado_por: string | null;
  criado_em: string | null;
  escolhido: string | null;
  envios: number;
  envio_erro: string | null;
};

export type Lista = {
  aba: string;
  abas: { chave: string; rotulo: string; total: number }[];
  prioridades: Opcao[];
  tem_grupo: boolean;
  acesso: Acesso;
  pagina: number;
  total: number;
  tem_mais: boolean;
  pedidos: (PedidoResumo & { n_opcoes: number; n_votos: number; n_obs: number })[];
};
export type Filtros = { aba: string; prioridade: string; q: string };

export type OpcaoOrcamento = {
  id: number;
  ordem: number;
  fornecedor: string;
  avista: number | null;
  parcelado: number | null;
  parcelas: number | null;
  valor_parcela: number | null;
  menor_valor: number | null;
  prazo: string;
  observacao: string;
  menor_preco: boolean;
  escolhida: boolean;
  anexos: { id: string; nome: string; url: string }[];
};

export type Indicador = { chave: string; nome: string; texto: string; indisponivel?: boolean; antigo?: boolean; fonte?: string; referencia?: string };
export type CotacaoAnalisada = {
  indice: number;
  letra: string;
  fornecedor: string;
  valor: number | null;
  valor_txt: string;
  cor: 'verde' | 'amarelo' | 'vermelho';
  rotulo: string;
  dif_txt: string;
  melhor: boolean;
  nota: number | null;
  acrescimo_parcelado_pct: number | null;
  custo_beneficio: string;
  pos: number | null;
};
export type Analise = {
  id: number;
  modo: 'PRE' | 'POS';
  item: string;
  detalhes: string;
  criado_por: string | null;
  criado_em: string | null;
  indicadores: Indicador[];
  pedido: { id: number; titulo: string } | null;
  resultado: {
    faixa_min: string;
    faixa_max: string;
    preco_justo: string;
    pos_min: number;
    pos_max: number;
    pos_justo: number;
    confianca: string;
    confianca_nivel: 'baixa' | 'media' | 'alta' | '';
    aviso: string;
    resumo: string;
    unidade: string;
    recomendacao: string;
    premissas: string[];
    fatores: { fator: string; efeito: 'sobe' | 'desce' | 'neutro'; comentario: string }[];
    ressalvas: string[];
    cotacoes: CotacaoAnalisada[];
  } | null;
};

export type Pedido = PedidoResumo & {
  descricao: string;
  enviado_em: string | null;
  /** Os anexos da descrição e o rastro de quem respondeu (servidor de 29/12/2026 em diante). */
  anexos?: { id: string; nome: string; url: string }[];
  rastro?: {
    id: number;
    pessoa: string | null;
    tipo: 'VOTO' | 'DEFINITIVA' | 'REABERTURA';
    tipo_nome: string;
    resposta: string | null;
    resposta_nome: string | null;
    opcao: string | null;
    comentario: string;
    origem: string | null;
    em: string | null;
  }[];
  decisao: { por: string | null; em: string | null; comentario: string; opcao: number | null } | null;
  opcoes: OpcaoOrcamento[];
  placar: Record<string, number>;
  votos: { id: number; pessoa: string; resposta: string; resposta_nome: string; opcao: string | null; comentario: string }[];
  meu_voto: { resposta: string; opcao: number | null } | null;
  observacoes: { id: number; texto: string; sistema: boolean; por: string | null; minha: boolean; em: string | null }[];
  analise: Analise | null;
  n_analises: number;
  prioridades: Opcao[];
  respostas: Opcao[];
  acesso: Acesso;
};

export type Formulario = { prioridades: Opcao[]; max_opcoes: number; max_anexos: number; max_mb: number; extensoes: string[]; tem_grupo: boolean; ia_configurada: boolean };
export type Cotacao = { fornecedor: string; avista: string; parcelado: string; parcelas: string; prazo: string; obs: string };
export type NovoPedido = { titulo: string; descricao: string; prioridade: string; anexos: ArquivoLocal[]; enviar: boolean; opcoes: (Cotacao & { anexos: ArquivoLocal[] })[] };

export type AcaoPedido =
  | { acao: 'observar'; texto: string }
  | { acao: 'votar' | 'decidir'; resposta: string; opcao: number | null; comentario: string }
  | { acao: 'reabrir' | 'reenviar' }
  | { acao: 'prioridade'; prioridade: string };

export type Historico = {
  ia_configurada: boolean;
  modos: Opcao[];
  historico: { id: number; modo: 'PRE' | 'POS'; item: string; pedido: number | null; n_cotacoes: number; preco_justo: number | null; criado_por: string | null; criado_em: string | null }[];
};

type Pessoa = { id: number; nome: string; setor: string | null };
export type Configuracoes = {
  grupo: { jid: string; nome: string };
  grupos: { id: string; nome: string; membros: number | null }[];
  erro_grupos: string | null;
  papeis: Opcao[];
  acessos: { id: number; pessoa: Pessoa; papel: string; papel_nome: string }[];
  candidatos: Pessoa[];
};

export function anexarArquivo(corpo: FormData, campo: string, a: ArquivoLocal) {
  // React Native aceita {uri, name, type} no FormData.
  corpo.append(campo, { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
}

const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: LONGO };

export const orcamentosCompras = {
  async lista(f: Filtros, pagina: number) {
    const { data } = await api.get<Lista>(`${BASE}/`, { params: { ...f, pagina } });
    return data;
  },
  async formulario() {
    const { data } = await api.get<Formulario>(`${BASE}/novo/`);
    return data;
  },
  async criar(p: NovoPedido) {
    const corpo = new FormData();
    corpo.append('titulo', p.titulo);
    corpo.append('descricao', p.descricao);
    corpo.append('prioridade', p.prioridade);
    corpo.append('enviar_whatsapp', p.enviar ? '1' : '0');
    p.anexos.forEach((a) => anexarArquivo(corpo, 'descricao-arquivo', a));
    p.opcoes.forEach(({ anexos, ...o }, i) => {
      for (const [campo, valor] of Object.entries(o)) corpo.append(`opcao-${i}-${campo}`, valor);
      anexos.forEach((a) => anexarArquivo(corpo, `opcao-${i}-arquivo`, a));
    });
    const { data } = await api.post<Feito & { id: number }>(`${BASE}/novo/`, corpo, MULTIPART);
    return data;
  },
  async pedido(id: number) {
    const { data } = await api.get<Pedido>(`${BASE}/${id}/`);
    return data;
  },
  async agir(id: number, a: AcaoPedido) {
    const { data } = await api.post<Feito & { pedido: Pedido }>(`${BASE}/${id}/acao/`, a);
    return data;
  },
  async analisarPedido(id: number) {
    const { data } = await api.post<Feito & { pedido: Pedido }>(`${BASE}/${id}/analisar/`, {}, { timeout: LONGO });
    return data;
  },
  async historico(modo: string, q: string) {
    const { data } = await api.get<Historico>(`${BASE}/analise-precos/`, { params: { modo, q } });
    return data;
  },
  async indicadores() {
    const { data } = await api.get<{ indicadores: Indicador[] }>(`${BASE}/analise-precos/indicadores/`, { timeout: 60000 });
    return data.indicadores;
  },
  async analise(id: number) {
    const { data } = await api.get<Analise>(`${BASE}/analise-precos/${id}/`);
    return data;
  },
  /** Sem cotação, a IA estima a faixa (pré); com cotações, diz se cada uma está barata, justa ou cara (pós). */
  async analisar(item: string, detalhes: string, cotacoes: Cotacao[]) {
    const corpo: Record<string, string> = { item, detalhes };
    cotacoes.forEach((c, i) => {
      for (const [campo, valor] of Object.entries(c)) corpo[`cot-${i}-${campo}`] = valor;
    });
    const { data } = await api.post<Feito & { analise: Analise }>(`${BASE}/analise-precos/`, corpo, { timeout: LONGO });
    return data;
  },
  async configuracoes(atualizar: boolean) {
    const { data } = await api.get<Configuracoes>(`${BASE}/configuracoes/`, { params: atualizar ? { atualizar: '1' } : {}, timeout: 45000 });
    return data;
  },
  async configurar(corpo: { acao: 'grupo'; grupo_lista?: string; grupo_digitado?: string; grupo_nome?: string } | { acao: 'acesso'; user: number; papel: string } | { acao: 'remover'; acesso: number }) {
    const { data } = await api.post<Feito>(`${BASE}/configuracoes/`, corpo);
    return data;
  },
};
