/**
 * Assistente (/assistente/ do portal): a conversa com o Claude (resposta transmitida aos poucos, como
 * na web), o modo colaborador (orientação), os documentos que ele criou e a chave do Claude.
 *
 * A resposta vem em NDJSON (uma linha JSON por evento). O axios não lê corpo aos poucos no React Native,
 * então a conversa usa o `fetch` do `expo/fetch` (SDK 58: `response.body` é um ReadableStream) com o
 * mesmo token `Authorization: Bearer` da API.
 */
import { fetch } from 'expo/fetch';

import { api, ErroApi, URL_PORTAL } from '../api';
import { CHAVES, ler } from '../armazenamento';

const BASE = '/m/assistente';

export type Fala = { id: number; papel: 'user' | 'assistant'; conteudo: string; criado_em: string };

export type Conexao = {
  conectado: boolean;
  key_hint: string | null;
  modelo: string;
  ultimo_ok_em: string | null;
  modelos: { valor: string; rotulo: string }[];
  /** A chave da empresa (SUPERADMIN) vale para todos no lugar da pessoal. */
  chave_empresa: boolean;
  e_superadmin: boolean;
  empresa?: { configurada: boolean; key_hint: string | null; modelo: string | null; ultimo_ok_em: string | null; definida_por: string | null; definida_em: string | null };
};

export type EstadoAssistente = {
  /** "claude": a conversa com o Claude; "colaborador": a orientação (POPs, páginas e chamado). */
  modo: 'claude' | 'colaborador';
  pode_usar: boolean;
  historico: Fala[];
  sugestoes: string[];
  documentos: number;
  conexao: Conexao;
};

/** Eventos da resposta (assistente/claude_client.py responder_eventos + views.enviar). */
export type EventoAssistente =
  | { tipo: 'status'; texto: string }
  | { tipo: 'texto'; delta: string }
  | { tipo: 'limpar' }
  | { tipo: 'fim'; resposta: string }
  | { tipo: 'erro'; erro: string; precisa_conectar?: boolean };

export type CartaoOrientacao = { tipo: string; rotulo: string; titulo: string; url: string; resumo: string };

export type RespostaColaborador = {
  ia: boolean;
  resposta: string;
  fontes: CartaoOrientacao[];
  paginas: CartaoOrientacao[];
  chamado: { url: string; setor: string; categoria: string; rotulo: string } | null;
};

export type DocumentoResumo = { id: number; titulo: string; versao: number; criado_em: string; atualizado_em: string; tabelas: number };
export type Documento = DocumentoResumo & {
  conteudo: string;
  tabelas_dados: { titulo: string; colunas: string[]; linhas: string[][] }[];
  /** Word, Excel e Markdown por link assinado (vale 5 min). */
  arquivos: { formato: 'docx' | 'xlsx' | 'md'; rotulo: string; url: string }[];
};

type Ok = { ok: boolean; mensagem: string };

/**
 * Manda a pergunta e chama `aoEvento` a cada linha que chega. Termina quando o portal fecha a resposta.
 * Erro antes de começar (sem chave, mensagem vazia, sem acesso) vira ErroApi com a mensagem do portal.
 */
async function enviarTransmitindo(mensagem: string, aoEvento: (e: EventoAssistente) => void, sinal?: AbortSignal) {
  const token = await ler(CHAVES.token);
  let resposta;
  try {
    resposta = await fetch(`${URL_PORTAL}/api/mobile/v1${BASE}/enviar/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/x-ndjson, application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify({ mensagem, stream: true }),
      signal: sinal,
    });
  } catch {
    if (sinal?.aborted) return;
    throw new ErroApi('Sem conexão com o portal. Confira a internet.', { semConexao: true });
  }
  if (!resposta.ok) {
    let corpo: { erro?: string; detail?: string } = {};
    try {
      corpo = (await resposta.json()) as typeof corpo;
    } catch {
      corpo = {};
    }
    throw new ErroApi(corpo.erro ?? corpo.detail ?? 'Não consegui falar com o assistente agora.', { status: resposta.status });
  }
  const tipo = resposta.headers.get('content-type') ?? '';
  if (!tipo.includes('ndjson') || !resposta.body) {
    // Sem stream (proxy que juntou tudo): o JSON inteiro de uma vez.
    const j = (await resposta.json()) as { resposta?: string; erro?: string };
    aoEvento(j.erro ? { tipo: 'erro', erro: j.erro } : { tipo: 'fim', resposta: j.resposta ?? '' });
    return;
  }
  const leitor = resposta.body.getReader();
  const decodificador = new TextDecoder();
  let resto = '';
  const linha = (texto: string) => {
    const t = texto.trim();
    if (!t) return;
    try {
      aoEvento(JSON.parse(t) as EventoAssistente);
    } catch {
      // linha torta: ignora (a próxima segue)
    }
  };
  for (;;) {
    const { done, value } = await leitor.read();
    if (done) break;
    resto += decodificador.decode(value, { stream: true });
    let i = resto.indexOf('\n');
    while (i >= 0) {
      linha(resto.slice(0, i));
      resto = resto.slice(i + 1);
      i = resto.indexOf('\n');
    }
  }
  linha(resto + decodificador.decode());
}

export const assistente = {
  estado: () => api.get<EstadoAssistente>(`${BASE}/`).then((r) => r.data),
  enviarTransmitindo,
  /** "Nova conversa": apaga a conversa guardada (o botão Limpar da web). */
  limpar: () => api.post<Ok>(`${BASE}/limpar/`).then((r) => r.data),
  colaborador: (mensagem: string, historico: { papel: 'user' | 'assistant'; texto: string }[]) =>
    api.post<RespostaColaborador>(`${BASE}/colaborador/`, { mensagem, historico }, { timeout: 60_000 }).then((r) => r.data),
  documentos: () => api.get<{ resultados: DocumentoResumo[] }>(`${BASE}/documentos/`).then((r) => r.data.resultados),
  documento: (id: number) => api.get<Documento>(`${BASE}/documentos/${id}/`).then((r) => r.data),
  excluirDocumento: (id: number) => api.post<Ok>(`${BASE}/documentos/${id}/excluir/`).then((r) => r.data),
  conectar: (api_key: string, modelo: string) => api.post<Ok & { conexao: Conexao }>(`${BASE}/conectar/`, { api_key, modelo }, { timeout: 60_000 }).then((r) => r.data),
  desconectar: () => api.post<Ok & { conexao: Conexao }>(`${BASE}/desconectar/`).then((r) => r.data),
  testar: () => api.post<Ok & { conexao: Conexao }>(`${BASE}/testar/`, undefined, { timeout: 60_000 }).then((r) => r.data),
  empresaSalvar: (api_key: string, modelo: string) => api.post<Ok & { conexao: Conexao }>(`${BASE}/empresa/salvar/`, { api_key, modelo }, { timeout: 60_000 }).then((r) => r.data),
  empresaRemover: () => api.post<Ok & { conexao: Conexao }>(`${BASE}/empresa/remover/`).then((r) => r.data),
  empresaTestar: () => api.post<Ok & { conexao: Conexao }>(`${BASE}/empresa/testar/`, undefined, { timeout: 60_000 }).then((r) => r.data),
};
