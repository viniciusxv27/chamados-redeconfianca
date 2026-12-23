/** Hooks do Acompanhamento de Fibras (TanStack Query sobre src/services/modulos/acompanhamento_fibras.ts). */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { acompanhamentoFibras, type FichaFibra, type FiltroKanban } from '@/services/modulos/acompanhamento_fibras';

export const chavesAcompFibras = {
  tudo: ['m', 'acompanhamento_fibras'] as const,
  kanban: (f: FiltroKanban) => ['m', 'acompanhamento_fibras', 'kanban', f] as const,
  ficha: (id: number) => ['m', 'acompanhamento_fibras', 'ficha', id] as const,
  chat: (id: number, chatId: number) => ['m', 'acompanhamento_fibras', 'chat', id, chatId] as const,
};

export function useKanbanFibras(f: FiltroKanban) {
  return useQuery({ queryKey: chavesAcompFibras.kanban(f), queryFn: () => acompanhamentoFibras.kanban(f), placeholderData: keepPreviousData });
}

export function useLiberarGerentes() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (liberar: boolean) => acompanhamentoFibras.liberar(liberar),
    onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'acompanhamento_fibras', 'kanban'] }),
  });
}

export function useFichaFibra(id: number) {
  return useQuery({ queryKey: chavesAcompFibras.ficha(id), queryFn: () => acompanhamentoFibras.ficha(id), enabled: id > 0 });
}

export function useTratarFibra(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (descricao: string) => acompanhamentoFibras.tratar(id, descricao),
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: chavesAcompFibras.ficha(id) });
      void cliente.invalidateQueries({ queryKey: ['m', 'acompanhamento_fibras', 'kanban'] });
    },
  });
}

export function useObservarFibra(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (texto: string) => acompanhamentoFibras.observar(id, texto),
    onSuccess: (r) =>
      cliente.setQueryData<FichaFibra>(chavesAcompFibras.ficha(id), (d) => (d ? { ...d, observacoes: r.observacoes } : d)),
  });
}

export function useChatSuporte(id: number, chatId: number) {
  return useQuery({
    queryKey: chavesAcompFibras.chat(id, chatId),
    queryFn: () => acompanhamentoFibras.chat(id, chatId),
    enabled: id > 0 && chatId > 0,
    refetchInterval: 20000,
  });
}

export function useEnviarSuporte(id: number, chatId: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (texto: string) => acompanhamentoFibras.enviar(id, chatId, texto),
    onSuccess: (r) => cliente.setQueryData(chavesAcompFibras.chat(id, chatId), r),
  });
}
