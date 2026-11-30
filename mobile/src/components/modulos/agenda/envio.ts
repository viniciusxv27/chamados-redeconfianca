/**
 * Envio do áudio da reunião para o portal (o mesmo caminho do "Enviar arquivo" grande da web):
 * o arquivo é lido em fatias de bytes, cada fatia vai como uma parte (`gravacao/parte/`) e no fim
 * `gravacao/finalizar/` põe a ata para processar. O portal cola as fatias de volta no áudio original.
 *
 * Enquanto não termina, a gravação fica guardada em Documentos do app (não some com a limpeza do
 * cache) numa lista local: se a internet cair ou o app fechar, dá para mandar de novo depois.
 */
import { Directory, File, FileMode, Paths } from 'expo-file-system';

import { ErroApi } from '@/services/api';
import { agenda, type CamposGravacao } from '@/services/modulos/agenda';

const PASTA = 'agenda-gravacoes';
const TENTATIVAS = 4;

export type GravacaoLocal = CamposGravacao & {
  /** uri do arquivo guardado em Documentos. */
  arquivo: string;
  nome: string;
  tipo: string;
  duracao_segundos: number;
  criada_em: string;
};

export type Progresso = { feitas: number; total: number };

const TIPOS: Record<string, string> = {
  m4a: 'audio/mp4',
  mp4: 'audio/mp4',
  aac: 'audio/aac',
  mp3: 'audio/mpeg',
  wav: 'audio/wav',
  ogg: 'audio/ogg',
  webm: 'audio/webm',
  '3gp': 'audio/3gpp',
  caf: 'audio/x-caf',
  amr: 'audio/amr',
};

export function extensao(nome: string) {
  const m = /\.([a-z0-9]{1,8})$/i.exec(nome || '');
  return m ? m[1].toLowerCase() : 'm4a';
}

export function tipoDoAudio(nome: string, tipo?: string | null) {
  return tipo && tipo.startsWith('audio/') ? tipo : (TIPOS[extensao(nome)] ?? 'audio/mp4');
}

/** O formato do portal: letras, números, _ e -, de 8 a 80 (agenda/views.py _sanitize_upload_id). */
export function novoUploadId() {
  return `app-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

function pasta() {
  const d = new Directory(Paths.document, PASTA);
  if (!d.exists) d.create({ intermediates: true, idempotent: true });
  return d;
}

function arquivoDaLista() {
  return new File(pasta(), 'lista.json');
}

async function gravarLista(lista: GravacaoLocal[]) {
  const f = arquivoDaLista();
  if (!f.exists) f.create({ intermediates: true });
  await f.write(JSON.stringify(lista));
}

/** Gravações deste celular que ainda não chegaram ao portal (as que perderam o arquivo saem da lista). */
export async function lerGravacoesLocais(): Promise<GravacaoLocal[]> {
  try {
    const f = arquivoDaLista();
    if (!f.exists) return [];
    const lista: unknown = JSON.parse(await f.text());
    if (!Array.isArray(lista)) return [];
    return (lista as GravacaoLocal[]).filter((g) => g && typeof g.arquivo === 'string' && new File(g.arquivo).exists);
  } catch {
    return [];
  }
}

/** Guarda o áudio (gravado ou escolhido) em Documentos e põe na lista antes de começar a enviar. */
export async function guardarGravacao(origemUri: string, campos: CamposGravacao, info: { nome: string; tipo?: string | null; duracao_segundos: number; copiar: boolean }) {
  const ext = extensao(info.nome);
  const destino = new File(pasta(), `${campos.upload_id}.${ext}`);
  if (destino.exists) destino.delete();
  const origem = new File(origemUri);
  if (info.copiar) await origem.copy(destino);
  else await origem.move(destino);
  const g: GravacaoLocal = {
    ...campos,
    arquivo: destino.uri,
    nome: `${campos.origem === 'arquivo' ? 'arquivo' : 'gravacao'}.${ext}`,
    tipo: tipoDoAudio(info.nome, info.tipo),
    duracao_segundos: Math.max(0, Math.round(info.duracao_segundos)),
    criada_em: new Date().toISOString(),
  };
  const lista = (await lerGravacoesLocais()).filter((x) => x.upload_id !== g.upload_id);
  await gravarLista([g, ...lista]);
  return g;
}

/** Tira da lista e apaga o arquivo (depois do envio ou quando a pessoa desiste). */
export async function apagarGravacaoLocal(uploadId: string) {
  const lista = await lerGravacoesLocais();
  for (const g of lista.filter((x) => x.upload_id === uploadId)) {
    try {
      const f = new File(g.arquivo);
      if (f.exists) f.delete();
    } catch {
      // já não existe
    }
  }
  await gravarLista(lista.filter((x) => x.upload_id !== uploadId));
}

function esperar(ms: number) {
  return new Promise((resolver) => setTimeout(resolver, ms));
}

/** Falha de rede ou do armazenamento do portal (503) tenta de novo; recusa (400/403/401) para na hora. */
async function comTentativas<T>(acao: () => Promise<T>) {
  for (let tentativa = 1; ; tentativa++) {
    try {
      return await acao();
    } catch (e) {
      const passageiro = e instanceof ErroApi ? e.semConexao || e.status >= 500 || e.status === 429 : true;
      if (!passageiro || tentativa >= TENTATIVAS) throw e;
      await esperar(1500 * tentativa);
    }
  }
}

/**
 * Manda a gravação inteira, fatia por fatia, e fecha. Sempre do começo: as partes que já estavam no portal
 * são substituídas (mesmo índice), então nada se perde nem se duplica.
 */
export async function enviarGravacao(g: GravacaoLocal, tamanhoDaParte: number, aoProgredir?: (p: Progresso) => void) {
  const origem = new File(g.arquivo);
  if (!origem.exists) throw new Error('O áudio desta gravação não está mais no celular.');
  const tamanho = origem.size;
  if (!tamanho) throw new Error('O áudio está vazio: nada foi gravado.');
  const fatia = Math.max(256 * 1024, tamanhoDaParte || 4 * 1024 * 1024);
  const total = Math.max(1, Math.ceil(tamanho / fatia));
  const ext = extensao(g.nome);
  aoProgredir?.({ feitas: 0, total });
  const leitor = origem.open(FileMode.ReadOnly);
  try {
    for (let i = 0; i < total; i++) {
      leitor.offset = i * fatia;
      const bytes = await leitor.readBytes(fatia);
      const temp = new File(Paths.cache, `agenda-parte-${g.upload_id}-${i}.${ext}`);
      try {
        if (temp.exists) temp.delete();
        temp.create();
        await temp.write(bytes);
        await comTentativas(() => agenda.enviarParte(g, i, total, { uri: temp.uri, nome: g.nome, tipo: g.tipo }));
      } finally {
        if (temp.exists) temp.delete();
      }
      aoProgredir?.({ feitas: i + 1, total });
    }
  } finally {
    leitor.close();
  }
  const r = await comTentativas(() => agenda.finalizarGravacao(g, total, g.duracao_segundos));
  await apagarGravacaoLocal(g.upload_id);
  return r;
}
