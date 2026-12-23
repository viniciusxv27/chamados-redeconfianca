/**
 * Acompanhamento de Fibras (/api/mobile/v1/m/acompanhamento_fibras/): o Kanban das vendas de fibra da loja
 * (SUPERADMIN vê a rede e libera para os gerentes), a ficha da venda, "Tratar Fibra" (abre o suporte
 * SUPORTE FIXA para a Ilha) e o chat desse suporte.
 */
import { api } from '../api';

const BASE = '/m/acompanhamento_fibras';

export type CartaoFibra = {
  id: number;
  venda: string;
  cliente: string;
  plano: string;
  valor: number;
  loja: string;
  vendedor: string;
  data_venda: string | null;
  agendamento: string | null;
  status: string;
  status_manual: boolean;
  /** Protocolo do suporte ainda aberto desta venda. */
  suporte_aberto: string | null;
};

export type ColunaKanban = { chave: string; rotulo: string; total: number; faltam: number; itens: CartaoFibra[] };

export type Liberacao = {
  liberado: boolean;
  por: string | null;
  em: string | null;
  gerentes: { total: number; com_loja: number; sem_loja: number };
};

export type AgendaDoDia = {
  dia: string;
  /** "hoje", "amanhã", "ontem" ou "". */
  quando: string;
  semana: string;
  total: number;
  a_instalar: number;
  instaladas: number;
  canceladas: number;
  lojas: { nome: string; itens: CartaoFibra[] }[];
};

export type Kanban = {
  superadmin: boolean;
  periodo: string;
  periodos: { valor: string; rotulo: string }[];
  loja: string;
  lojas: string[];
  busca: string;
  ver: string;
  total: number;
  limite_coluna: number;
  minha_loja: string | null;
  colunas: ColunaKanban[];
  /** O número do botão "Agendadas para hoje" (com a loja e a busca da tela, sem o período). */
  agendadas_hoje?: number;
  /** Com ?agenda=: tudo o que está agendado para o dia, por loja, no lugar das colunas. */
  agenda?: AgendaDoDia | null;
  /** Só para o SUPERADMIN. */
  liberacao: Liberacao | null;
  url_web: string;
  /** "Exportar" da web: link assinado do Excel com os filtros da tela (null sem venda). */
  excel?: string | null;
  total_exportar?: number;
};

export type FiltroKanban = { periodo?: string; loja?: string; q?: string; ver?: string; agenda?: string };

export type FichaFibra = {
  fibra: {
    id: number;
    venda: string;
    protocolo: string;
    cliente: string;
    cpf: string;
    endereco: string;
    acesso: string;
    plano: string;
    valor: string;
    loja: string;
    vendedor: string;
    data_venda: string;
    agendamento: string;
    status: string;
    status_rotulo: string;
    retorno: string;
    etapa: string;
    sla: string;
    motivo: string;
    atualizado: string;
  };
  historico: { de: string; para: string; para_chave: string; retorno: string; quando: string }[];
  tratativas: { protocolo: string; status: string; aberto: boolean; chat_id: number | null; por: string; quando: string; descricao: string }[];
  /** Da mais nova para a mais antiga. */
  observacoes?: ObservacaoFibra[];
};

export type ObservacaoFibra = { texto: string; por: string; quando: string };

export type RespostaTratar = { ok: boolean; ja_aberto: boolean; chat_id: number | null; protocolo: string | null; posicao: number | null; mensagem: string };

export type MensagemSuporte = {
  id: number;
  autor: string | null;
  suporte: boolean;
  minha: boolean;
  interna: boolean;
  texto: string;
  /** "dd/mm/aaaa hh:mm" (já no fuso do portal). */
  em: string;
  arquivos: { nome: string; tipo: string; url: string }[];
};

export type ChatSuporte = {
  venda: string;
  cliente: string;
  protocolo: string;
  titulo: string;
  status: string;
  status_rotulo: string;
  fechado: boolean;
  posicao_fila: number | null;
  atendente: string | null;
  mensagens: MensagemSuporte[];
};

export const acompanhamentoFibras = {
  kanban: (f: FiltroKanban) => api.get<Kanban>(`${BASE}/`, { params: f }).then((r) => r.data),
  liberar: (liberar: boolean) => api.post<{ ok: boolean; liberado: boolean; mensagem: string }>(`${BASE}/liberacao/`, { liberar }).then((r) => r.data),
  ficha: (id: number) => api.get<FichaFibra>(`${BASE}/${id}/`).then((r) => r.data),
  tratar: (id: number, descricao: string) => api.post<RespostaTratar>(`${BASE}/${id}/tratar/`, { descricao }).then((r) => r.data),
  observar: (id: number, texto: string) =>
    api.post<{ ok: boolean; mensagem: string; observacoes: ObservacaoFibra[] }>(`${BASE}/${id}/observacao/`, { texto }).then((r) => r.data),
  chat: (id: number, chatId: number) => api.get<ChatSuporte>(`${BASE}/${id}/chat/${chatId}/`).then((r) => r.data),
  enviar: (id: number, chatId: number, texto: string) => api.post<ChatSuporte>(`${BASE}/${id}/chat/${chatId}/`, { texto }).then((r) => r.data),
};
