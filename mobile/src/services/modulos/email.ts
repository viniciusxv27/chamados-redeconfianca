/**
 * Módulo E-mail (/api/mobile/v1/m/email/): a caixa institucional que a pessoa ligou no portal (/email/).
 * A senha fica no portal (cifrada); o app só a manda na tela de conectar.
 * Senha recusada / sem conta = 409 com `reconectar` (o app volta para a tela de conectar).
 */
import { api, ErroApi } from '../api';

const B = '/m/email';

export type Endereco = { nome: string; email: string };

export type ContaEmail = {
  email: string;
  nome_exibicao: string;
  /** HTML da assinatura da pessoa ('' = usa a padrão). */
  assinatura: string;
  /** A assinatura padrão da Rede Confiança (logo + nome, cargo, e-mail). */
  assinatura_padrao: string;
  avisar_novos: boolean;
  senha_recusada: boolean;
  nome: string;
  cargo: string;
};

export type EstadoEmail = { conectado: boolean; dominio: string; dominios: string[]; conta: ContaEmail | null };

export type Papel = '' | 'entrada' | 'enviados' | 'rascunhos' | 'lixeira' | 'spam' | 'arquivo';

export type Pasta = { id: string; nome: string; caminho: string; nivel: number; papel: Papel; total: number; nao_lidas: number };

export type ResumoMensagem = {
  uid: number;
  de: Endereco;
  para: Endereco[];
  assunto: string;
  data: string | null;
  lida: boolean;
  sinalizada: boolean;
  respondida: boolean;
  rascunho: boolean;
  tamanho: number;
  anexo: boolean;
  previa: string;
};

export type Filtro = '' | 'nao_lidas' | 'importantes' | 'anexos';

export type PaginaLista = {
  pasta: string;
  total: number;
  pagina: number;
  paginas: number;
  tem_mais: boolean;
  mensagens: ResumoMensagem[];
  marca: string;
  so_no_texto: number[];
  total_no_texto: number;
};

export type Anexo = { secao: string; nome: string; mime: string; tamanho: number; link: string };

export type RespostaPronta = { para: Endereco[]; cc: Endereco[]; assunto: string };

export type Mensagem = {
  uid: number;
  pasta: string;
  assunto: string;
  de: Endereco;
  para: Endereco[];
  cc: Endereco[];
  responder_para: Endereco[];
  data: string | null;
  message_id: string;
  references: string;
  sinalizada: boolean;
  rascunho: boolean;
  era_nao_lida: boolean;
  /** Documento HTML completo, já limpo e com CSP (o mesmo do iframe da web). */
  documento: string;
  texto: string;
  imagens_bloqueadas: boolean;
  anexos: Anexo[];
  /** Link assinado do original (.eml). */
  original: string;
  respostas: { responder: RespostaPronta; responder_todos: RespostaPronta; encaminhar: RespostaPronta };
};

export type ItemConversa = ResumoMensagem & { pasta: string; papel: Papel; enviada: boolean; atual: boolean };

export type Acao = 'lida' | 'nao_lida' | 'sinalizar' | 'tirar_sinal' | 'mover' | 'lixeira' | 'spam' | 'arquivo' | 'nao_spam' | 'restaurar' | 'apagar';

export type Desfazer = { pasta: string; uids: number[]; destino: string } | null;

export type Resumo = {
  total: number;
  nao_lidas: number;
  hoje: number;
  sinalizadas: number;
  serie: { dia: string; total: number }[];
  remetentes: { email: string; nome: string; total: number }[];
  recentes: ResumoMensagem[];
  importantes: ResumoMensagem[];
  quota: { usado: number; limite: number; pct: number } | null;
};

export type Contato = { nome: string; email: string; setor: string };

export type ModoEscrever = 'novo' | 'responder' | 'responder_todos' | 'encaminhar';

export type ArquivoEmail = { uri: string; nome: string; tipo: string; tamanho?: number | null };

export type DadosEnvio = {
  modo: ModoEscrever;
  para: string;
  cc: string;
  cco: string;
  assunto: string;
  texto: string;
  assinatura: boolean;
  pasta?: string;
  uid?: number;
  encaminhar_anexo?: string[];
  rascunho_uid?: string | null;
  anexos: ArquivoEmail[];
};

/** O servidor pediu para conectar de novo (sem conta ou senha trocada). */
export function pedeConectar(erro: unknown) {
  return erro instanceof ErroApi && erro.status === 409;
}

function formulario(d: DadosEnvio) {
  const corpo = new FormData();
  corpo.append('modo', d.modo);
  corpo.append('para', d.para);
  corpo.append('cc', d.cc);
  corpo.append('cco', d.cco);
  corpo.append('assunto', d.assunto);
  corpo.append('texto', d.texto);
  corpo.append('assinatura', d.assinatura ? '1' : '0');
  if (d.pasta) corpo.append('pasta', d.pasta);
  if (d.uid) corpo.append('uid', String(d.uid));
  if (d.rascunho_uid) corpo.append('rascunho_uid', d.rascunho_uid);
  for (const nome of d.encaminhar_anexo ?? []) corpo.append('encaminhar_anexo', nome);
  for (const a of d.anexos) corpo.append('anexos', { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
  return corpo;
}

const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 5 * 60_000 };

export const email = {
  async estado() {
    const { data } = await api.get<EstadoEmail>(`${B}/`);
    return data;
  },
  async conectar(emailDigitado: string, senha: string) {
    const { data } = await api.post<EstadoEmail & { mensagem: string }>(`${B}/conectar/`, { email: emailDigitado, senha });
    return data;
  },
  async desconectar() {
    const { data } = await api.post<EstadoEmail & { mensagem: string }>(`${B}/desconectar/`);
    return data;
  },
  async preferencias(d: { nome_exibicao?: string; assinatura?: string; avisar_novos?: boolean }) {
    const { data } = await api.post<{ assinatura: string; nome_exibicao: string; avisar_novos: boolean; estado: EstadoEmail }>(`${B}/preferencias/`, d);
    return data;
  },
  async assinaturaModelo(nome: string, cargo: string, telefone: string) {
    const { data } = await api.get<{ html: string }>(`${B}/assinatura/`, { params: { nome, cargo, telefone } });
    return data.html;
  },
  async pastas() {
    const { data } = await api.get<{ pastas: Pasta[] }>(`${B}/pastas/`);
    return data.pastas;
  },
  async criarPasta(nome: string) {
    const { data } = await api.post<{ id: string }>(`${B}/pastas/criar/`, { nome });
    return data.id;
  },
  async lista(f: { pasta: string; busca?: string; filtro?: Filtro; texto?: boolean }, pagina: number) {
    const { data } = await api.get<PaginaLista>(`${B}/lista/`, {
      params: { pasta: f.pasta, pagina, busca: f.busca || undefined, filtro: f.filtro || undefined, texto: f.texto ? '1' : undefined },
      timeout: 60_000,
    });
    return data;
  },
  async buscaTexto(f: { pasta: string; busca: string; filtro?: Filtro }) {
    const { data } = await api.get<{ estado: 'procurando' | 'parcial' | 'pronto' | 'erro'; total?: number; erro?: string }>(`${B}/busca-texto/`, {
      params: { pasta: f.pasta, busca: f.busca, filtro: f.filtro || undefined },
    });
    return data;
  },
  async mensagem(pasta: string, uid: number, imagens = false) {
    const { data } = await api.get<{ mensagem: Mensagem }>(`${B}/mensagem/`, { params: { pasta, uid, imagens: imagens ? '1' : undefined } });
    return data.mensagem;
  },
  async acao(pasta: string, uids: number[], acao: Acao, destino = '') {
    const { data } = await api.post<{ resultado: string; desfazer: Desfazer }>(`${B}/acao/`, { pasta, uids, acao, destino });
    return data;
  },
  async conversa(pasta: string, uid: number) {
    const { data } = await api.get<{ mensagens: ItemConversa[] }>(`${B}/conversa/`, { params: { pasta, uid } });
    return data.mensagens;
  },
  async resumo() {
    const { data } = await api.get<Resumo>(`${B}/resumo/`);
    return data;
  },
  async contatos(q: string) {
    const { data } = await api.get<{ contatos: Contato[] }>(`${B}/contatos/`, { params: { q } });
    return data.contatos;
  },
  async enviar(d: DadosEnvio) {
    const { data } = await api.post<{ recusados: string[]; aviso: string }>(`${B}/enviar/`, formulario(d), MULTIPART);
    return data;
  },
  async rascunho(d: DadosEnvio) {
    const { data } = await api.post<{ uid: string | number | null }>(`${B}/rascunho/`, formulario(d), MULTIPART);
    return data;
  },
};
