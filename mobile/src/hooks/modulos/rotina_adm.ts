/** Hooks do módulo Rotina ADM (TanStack Query sobre src/services/modulos/rotina_adm.ts). */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { type Categoria, type ContagemLVUT, type FiltroChips, type Mensagem, rotinaAdm } from '@/services/modulos/rotina_adm';

export const chavesRotinaAdm = {
  tudo: ['m', 'rotina_adm'] as const,
  central: (loja: number | null) => ['m', 'rotina_adm', 'central', loja] as const,
  agenda: (pessoa: number | null, semana: string | null) => ['m', 'rotina_adm', 'agenda', pessoa, semana] as const,
  montagem: (loja: number | null) => ['m', 'rotina_adm', 'montagem', loja] as const,
  acessos: ['m', 'rotina_adm', 'acessos'] as const,
  contagem: (id: number) => ['m', 'rotina_adm', 'contagem', id] as const,
  recuperacao: (loja: number | null) => ['m', 'rotina_adm', 'recuperacao', loja] as const,
  guardiao: (pessoa: number | null, mes: string | null, loja: number | null) => ['m', 'rotina_adm', 'guardiao', pessoa, mes, loja] as const,
  destaque: (pessoa: number | null, mes: string | null) => ['m', 'rotina_adm', 'destaque', pessoa, mes] as const,
};

/** Depois de qualquer ação, tudo do módulo fica velho (central, missão, recuperação…). */
function useAtualizarTudo() {
  const cliente = useQueryClient();
  return () => void cliente.invalidateQueries({ queryKey: chavesRotinaAdm.tudo });
}

export function useCentral(loja: number | null) {
  return useQuery({ queryKey: chavesRotinaAdm.central(loja), queryFn: () => rotinaAdm.central(loja), placeholderData: keepPreviousData });
}

export function useAgendaRotina(pessoa: number | null, semana: string | null) {
  return useQuery({ queryKey: chavesRotinaAdm.agenda(pessoa, semana), queryFn: () => rotinaAdm.agenda(pessoa, semana), placeholderData: keepPreviousData });
}

export function useMarcarItem() {
  const atualizar = useAtualizarTudo();
  return useMutation({ mutationFn: ({ id, feito }: { id: number; feito: boolean }) => rotinaAdm.marcar(id, feito), onSettled: atualizar });
}

export function useMontagem(loja: number | null) {
  return useQuery({ queryKey: chavesRotinaAdm.montagem(loja), queryFn: () => rotinaAdm.montagem(loja), placeholderData: keepPreviousData });
}

export function useEditarChecklist() {
  const cliente = useQueryClient();
  const atualizar = useAtualizarTudo();
  return useMutation({
    mutationFn: rotinaAdm.editarChecklist,
    onSuccess: (r) => {
      cliente.setQueryData(chavesRotinaAdm.montagem(r.loja.id), r);
      atualizar();
    },
  });
}

export function useAcessosRotina() {
  return useQuery({ queryKey: chavesRotinaAdm.acessos, queryFn: rotinaAdm.acessos });
}

export function useEditarAcessos() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: rotinaAdm.editarAcessos, onSuccess: (r) => cliente.setQueryData(chavesRotinaAdm.acessos, r) });
}

// ── Contagem LVUT ───────────────────────────────────────────────────────────
export function useIniciarContagem() {
  const cliente = useQueryClient();
  const atualizar = useAtualizarTudo();
  return useMutation({
    mutationFn: ({ categoria, loja }: { categoria: Categoria; loja?: number | null }) => rotinaAdm.iniciar(categoria, loja),
    onSuccess: (r) => {
      cliente.setQueryData(chavesRotinaAdm.contagem(r.contagem.id), r.contagem);
      atualizar();
    },
  });
}

export function useContagem(id: number) {
  return useQuery({ queryKey: chavesRotinaAdm.contagem(id), queryFn: () => rotinaAdm.contagem(id), enabled: id > 0 });
}

export function useFinalizarContagem(id: number) {
  const cliente = useQueryClient();
  const atualizar = useAtualizarTudo();
  return useMutation({
    mutationFn: () => rotinaAdm.finalizar(id),
    onSuccess: (r) => {
      cliente.setQueryData<ContagemLVUT>(chavesRotinaAdm.contagem(id), r.contagem);
      atualizar();
    },
  });
}

export function useRecuperacao(loja: number | null) {
  return useQuery({ queryKey: chavesRotinaAdm.recuperacao(loja), queryFn: () => rotinaAdm.recuperacao(loja), placeholderData: keepPreviousData });
}

export function useResolver(loja: number | null) {
  const cliente = useQueryClient();
  const atualizar = useAtualizarTudo();
  return useMutation({
    mutationFn: rotinaAdm.resolver,
    onSuccess: (r) => {
      cliente.setQueryData(chavesRotinaAdm.recuperacao(loja), r);
      atualizar();
    },
  });
}

// ── Missão Guardião ─────────────────────────────────────────────────────────
export function useGuardiao(pessoa: number | null, mes: string | null, loja: number | null = null) {
  return useQuery({ queryKey: chavesRotinaAdm.guardiao(pessoa, mes, loja), queryFn: () => rotinaAdm.guardiao(pessoa, mes, loja), placeholderData: keepPreviousData });
}

export function useDestaque(pessoa: number | null, mes: string | null) {
  return useQuery({ queryKey: chavesRotinaAdm.destaque(pessoa, mes), queryFn: () => rotinaAdm.destaque(pessoa, mes), placeholderData: keepPreviousData });
}

export function useLancarGuardiao() {
  const atualizar = useAtualizarTudo();
  return useMutation({ mutationFn: rotinaAdm.lancar, onSuccess: atualizar });
}

export function useFotoGuardiao() {
  const atualizar = useAtualizarTudo();
  return useMutation({ mutationFn: rotinaAdm.fotoGuardiao, onSuccess: atualizar });
}

export function useFechamentoGuardiao() {
  const atualizar = useAtualizarTudo();
  return useMutation({ mutationFn: rotinaAdm.fechamentoGuardiao, onSuccess: atualizar });
}

export function useRegularizar() {
  const atualizar = useAtualizarTudo();
  return useMutation({
    mutationFn: ({ id, ...campos }: { id: number; pessoa?: number; mes?: string; loja?: number; regularizacao: string }) => rotinaAdm.regularizar(id, campos),
    onSuccess: atualizar,
  });
}

export function useChips(f: FiltroChips) {
  return useQuery({ queryKey: ['m', 'rotina_adm', 'chips', f], queryFn: () => rotinaAdm.chips(f), placeholderData: keepPreviousData });
}

export function useAcaoChips<A>(fazer: (a: A) => Promise<Mensagem>) {
  const atualizar = useAtualizarTudo();
  return useMutation({ mutationFn: fazer, onSuccess: atualizar });
}

export function useMissaoAgenda() {
  const atualizar = useAtualizarTudo();
  return useMutation({ mutationFn: rotinaAdm.missao, onSuccess: atualizar });
}
