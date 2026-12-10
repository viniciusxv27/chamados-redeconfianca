/** Hooks do módulo E-mail (TanStack Query sobre src/services/modulos/email.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { type Acao, email, type Filtro, pedeConectar, TODAS_AS_PASTAS } from '@/services/modulos/email';

export const chavesEmail = {
  tudo: ['m', 'email'] as const,
  estado: ['m', 'email', 'estado'] as const,
  pastas: ['m', 'email', 'pastas'] as const,
  lista: (f: { pasta: string; busca: string; filtro: Filtro; texto: boolean }) => ['m', 'email', 'lista', f] as const,
  mensagem: (pasta: string, uid: number, imagens: boolean) => ['m', 'email', 'mensagem', pasta, uid, imagens] as const,
  conversa: (pasta: string, uid: number) => ['m', 'email', 'conversa', pasta, uid] as const,
  resumo: ['m', 'email', 'resumo'] as const,
  regras: ['m', 'email', 'regras'] as const,
};

/** Recarrega o estado quando o servidor pede para conectar de novo (409). */
function tentar(falhas: number, erro: unknown) {
  return !pedeConectar(erro) && falhas < 2;
}

export function useEstadoEmail() {
  return useQuery({ queryKey: chavesEmail.estado, queryFn: email.estado });
}

/** Qualquer 409 (senha trocada no servidor) faz o estado ser lido de novo → tela de conectar. */
export function useVigiarReconexao(erro: unknown) {
  const cliente = useQueryClient();
  useEffect(() => {
    if (pedeConectar(erro)) void cliente.invalidateQueries({ queryKey: chavesEmail.estado });
  }, [erro, cliente]);
}

export function usePastas(ativo: boolean) {
  return useQuery({ queryKey: chavesEmail.pastas, queryFn: email.pastas, enabled: ativo, retry: tentar, staleTime: 30_000 });
}

export function useLista(f: { pasta: string; busca: string; filtro: Filtro }, ativo: boolean) {
  // Busca no corpo (sem índice no servidor): a lista sai na hora pelo cabeçalho e, quando a busca
  // em segundo plano termina, é pedida de novo com `texto` (o mesmo vaivém da web).
  const chave = `${f.pasta}|${f.busca}|${f.filtro}`;
  const [achado, setAchado] = useState({ chave: '', texto: false, feito: true });
  // Em todas as pastas a busca é só no cabeçalho (assunto, remetente, destinatários), como na web.
  const procurar = ativo && f.busca.length >= 2 && f.pasta !== TODAS_AS_PASTAS;
  const daqui = achado.chave === chave;
  const texto = procurar && daqui && achado.texto;
  const buscando = procurar && !(daqui && achado.feito);
  useEffect(() => {
    if (!procurar) return;
    let vivo = true;
    let espera: ReturnType<typeof setTimeout> | undefined;
    let jaTem = false;
    const perguntar = async (vez: number) => {
      try {
        const r = await email.buscaTexto({ pasta: f.pasta, busca: f.busca, filtro: f.filtro });
        if (!vivo) return;
        if (r.estado === 'pronto' || r.estado === 'erro' || vez > 60) {
          setAchado({ chave, texto: jaTem || r.estado === 'pronto', feito: true });
          return;
        }
        if (r.estado === 'parcial' && !jaTem) {
          jaTem = true;
          setAchado({ chave, texto: true, feito: false });
        }
      } catch {
        if (vivo) setAchado({ chave, texto: jaTem, feito: true });
        return;
      }
      espera = setTimeout(() => void perguntar(vez + 1), 2000);
    };
    void perguntar(0);
    return () => {
      vivo = false;
      if (espera) clearTimeout(espera);
    };
  }, [chave, procurar, f.pasta, f.busca, f.filtro]);

  const consulta = useInfiniteQuery({
    queryKey: chavesEmail.lista({ ...f, texto }),
    queryFn: ({ pageParam }) => email.lista({ ...f, texto }, pageParam),
    initialPageParam: 1,
    getNextPageParam: (u) => (u.tem_mais ? u.pagina + 1 : undefined),
    placeholderData: keepPreviousData,
    enabled: ativo,
    retry: tentar,
  });
  return { ...consulta, buscandoNoTexto: buscando };
}

export function useMensagem(pasta: string, uid: number, imagens: boolean) {
  const cliente = useQueryClient();
  const consulta = useQuery({
    queryKey: chavesEmail.mensagem(pasta, uid, imagens),
    queryFn: () => email.mensagem(pasta, uid, imagens),
    enabled: uid > 0,
    retry: tentar,
    staleTime: 5 * 60_000,
  });
  // Abriu = lida no servidor: a lista e as pastas mostram na volta.
  const eraNaoLida = consulta.data?.era_nao_lida;
  useEffect(() => {
    if (eraNaoLida) {
      void cliente.invalidateQueries({ queryKey: ['m', 'email', 'lista'] });
      void cliente.invalidateQueries({ queryKey: chavesEmail.pastas });
    }
  }, [eraNaoLida, cliente]);
  return consulta;
}

export function useConversa(pasta: string, uid: number) {
  return useQuery({ queryKey: chavesEmail.conversa(pasta, uid), queryFn: () => email.conversa(pasta, uid), enabled: uid > 0, retry: tentar });
}

export function useResumo() {
  return useQuery({ queryKey: chavesEmail.resumo, queryFn: email.resumo, retry: tentar });
}

export function useContatos(q: string) {
  return useQuery({ queryKey: ['m', 'email', 'contatos', q], queryFn: () => email.contatos(q), enabled: q.length >= 2, staleTime: 5 * 60_000 });
}

function useRecarregar() {
  const cliente = useQueryClient();
  return () => cliente.invalidateQueries({ queryKey: chavesEmail.tudo });
}

export function useConectar() {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: ({ emailDigitado, senha }: { emailDigitado: string; senha: string }) => email.conectar(emailDigitado, senha), onSuccess: () => void recarregar() });
}

export function useDesconectar() {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: (conta?: number) => email.desconectar(conta), onSuccess: () => void recarregar() });
}

/** Troca a caixa para outro e-mail ligado: tudo do e-mail é lido de novo (outra caixa). */
export function useTrocarConta() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: email.trocar,
    onSuccess: (estado) => {
      cliente.removeQueries({ queryKey: ['m', 'email', 'lista'] });
      cliente.removeQueries({ queryKey: ['m', 'email', 'mensagem'] });
      cliente.removeQueries({ queryKey: ['m', 'email', 'conversa'] });
      cliente.setQueryData(chavesEmail.estado, estado);
      void cliente.invalidateQueries({ queryKey: chavesEmail.tudo });
    },
  });
}

export function useRegras(ativo = true) {
  return useQuery({ queryKey: chavesEmail.regras, queryFn: email.regras, enabled: ativo, retry: tentar });
}

/** Qualquer mudança nas pastas ou regras: pastas, regras e listas são lidas de novo. */
export function useOrganizar<A, R>(fazer: (a: A) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: fazer,
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: chavesEmail.pastas });
      void cliente.invalidateQueries({ queryKey: chavesEmail.regras });
      void cliente.invalidateQueries({ queryKey: ['m', 'email', 'lista'] });
    },
  });
}

export function usePreferencias() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: email.preferencias,
    onSuccess: (r) => cliente.setQueryData(chavesEmail.estado, r.estado),
  });
}

export function useCriarPasta() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: (nome: string) => email.criarPasta(nome), onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesEmail.pastas }) });
}

/** Ação nas mensagens: lista, pastas, conversa e a mensagem aberta são lidas de novo. */
export function useAcao() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: ({ pasta, uids, acao, destino }: { pasta: string; uids: number[]; acao: Acao; destino?: string }) => email.acao(pasta, uids, acao, destino),
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: ['m', 'email', 'lista'] });
      void cliente.invalidateQueries({ queryKey: chavesEmail.pastas });
      void cliente.invalidateQueries({ queryKey: ['m', 'email', 'mensagem'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'email', 'conversa'] });
      void cliente.invalidateQueries({ queryKey: chavesEmail.resumo });
    },
  });
}

export function useEnviar() {
  const recarregar = useRecarregar();
  return useMutation({ mutationFn: email.enviar, onSuccess: () => void recarregar() });
}

export function useRascunho() {
  return useMutation({ mutationFn: email.rascunho });
}
