/** Hooks do módulo Advertências (TanStack Query sobre src/services/modulos/advertencias.ts). */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { advertencias, type ArquivoEscolhido, type CamposAdv, type FiltrosAdv } from '@/services/modulos/advertencias';

export const chavesAdv = {
  tudo: ['m', 'advertencias'] as const,
  lista: (f: FiltrosAdv) => ['m', 'advertencias', 'lista', f] as const,
  detalhe: (id: number) => ['m', 'advertencias', 'detalhe', id] as const,
  formulario: (incluir: number | null) => ['m', 'advertencias', 'formulario', incluir] as const,
  gestores: ['m', 'advertencias', 'gestores'] as const,
};

export function useListaAdvertencias(f: FiltrosAdv) {
  // Mantém a lista anterior enquanto o filtro novo carrega (a busca não perde o foco).
  return useQuery({ queryKey: chavesAdv.lista(f), queryFn: () => advertencias.lista(f), placeholderData: (anterior) => anterior });
}

export function useAdvertencia(id: number) {
  return useQuery({ queryKey: chavesAdv.detalhe(id), queryFn: () => advertencias.detalhe(id), enabled: id > 0 });
}

export function useFormularioAdv(incluir: number | null) {
  return useQuery({ queryKey: chavesAdv.formulario(incluir), queryFn: () => advertencias.formulario(incluir), staleTime: 5 * 60 * 1000 });
}

export function useGestoresAdv() {
  return useQuery({ queryKey: chavesAdv.gestores, queryFn: advertencias.gestores });
}

function useMudar<T, R>(fn: (v: T) => Promise<R>) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: fn, onSettled: () => void cliente.invalidateQueries({ queryKey: chavesAdv.tudo }) });
}

export const useNovaAdvertencia = () =>
  useMudar((v: { campos: CamposAdv; documento?: ArquivoEscolhido | null; assinado?: ArquivoEscolhido | null }) => advertencias.nova(v.campos, { documento: v.documento, assinado: v.assinado }));
export const useEditarAdvertencia = (id: number) => useMudar((campos: CamposAdv) => advertencias.editar(id, campos));
export const useAnexarAdvertencia = (id: number) => useMudar((v: { tipo: 'documento' | 'assinado'; arquivo: ArquivoEscolhido }) => advertencias.anexar(id, v.tipo, v.arquivo));
export const useCancelarAdvertencia = (id: number) => useMudar((motivo: string) => advertencias.cancelar(id, motivo));
export const useReativarAdvertencia = (id: number) => useMudar((motivo: string) => advertencias.reativar(id, motivo));
/** Excluir de vez: a lista recarrega; o detalhe dela não (deixou de existir). */
export function useExcluirAdvertencia(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (motivo: string) => advertencias.excluir(id, motivo),
    onSuccess: () => {
      cliente.removeQueries({ queryKey: chavesAdv.detalhe(id) });
      void cliente.invalidateQueries({ queryKey: ['m', 'advertencias', 'lista'] });
    },
  });
}
export const useLiberarGestorAdv = () => useMudar((v: { user: number; observacao: string }) => advertencias.liberarGestor(v.user, v.observacao));
export const useRemoverGestorAdv = () => useMudar((id: number) => advertencias.removerGestor(id));
export const useAplicarPlanilhaAdv = () => useMudar((v: { token: string; linhas: number[] }) => advertencias.aplicarPlanilha(v.token, v.linhas));
