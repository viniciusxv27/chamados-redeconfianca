/** Hooks do módulo Câmeras (TanStack Query sobre src/services/modulos/cameras.ts). */
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';

import {
  type AlertaDetalhe,
  type ArquivoPlanilha,
  cameras,
  type EdicaoGravador,
  type FiltroAlertas,
  type FiltroIndicadores,
  type PedidoConfiguracao,
  type PedidoLote,
  type Tratamento,
  type Zona,
} from '@/services/modulos/cameras';

/**
 * A tela está na frente? A imagem só chega enquanto alguém olha (como na web): a tela
 * pergunta de novo de tempos em tempos só enquanto está visível, e para quando sai.
 */
export function useFocado() {
  const [focado, setFocado] = useState(true);
  useFocusEffect(
    useCallback(() => {
      setFocado(true);
      return () => setFocado(false);
    }, []),
  );
  return focado;
}

export function useInicioCameras(focado: boolean) {
  return useQuery({ queryKey: ['m', 'cameras', 'inicio'], queryFn: cameras.inicio, refetchInterval: focado ? 30_000 : false });
}

/** Na loja a web pergunta pelas fotos a cada 10 s; aqui igual, só com a tela aberta. */
export function useLojaCameras(id: number, focado: boolean) {
  return useQuery({ queryKey: ['m', 'cameras', 'loja', id], queryFn: () => cameras.loja(id), enabled: id > 0, refetchInterval: focado ? 10_000 : false });
}

export function useAlertasCameras(f: FiltroAlertas) {
  return useInfiniteQuery({
    queryKey: ['m', 'cameras', 'alertas', f],
    queryFn: ({ pageParam }) => cameras.alertas(f, pageParam),
    initialPageParam: 1,
    getNextPageParam: (ultima) => (ultima.tem_mais ? ultima.pagina + 1 : undefined),
    placeholderData: keepPreviousData,
  });
}

/** O detalhe traz links que valem 5 min (vídeo 15): refaz a busca depois de 4 min parado. */
export function useAlertaCamera(id: number) {
  return useQuery({
    queryKey: ['m', 'cameras', 'alerta', id],
    queryFn: () => cameras.alerta(id),
    enabled: id > 0,
    staleTime: 4 * 60_000,
    // Enquanto a IA analisa (como a tela da web pergunta), pergunta de novo a cada 5 s.
    refetchInterval: (q) => (q.state.data?.ia.status === 'PENDENTE' ? 5_000 : false),
  });
}

export function useTratarAlerta(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (corpo: Tratamento) => cameras.tratar(id, corpo),
    onSuccess: (detalhe: AlertaDetalhe) => {
      cliente.setQueryData(['m', 'cameras', 'alerta', id], detalhe);
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'alertas'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'inicio'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'loja'] });
    },
  });
}

export function useIndicadoresCameras(f: FiltroIndicadores) {
  return useQuery({ queryKey: ['m', 'cameras', 'indicadores', f], queryFn: () => cameras.indicadores(f), placeholderData: keepPreviousData });
}

/** Depois de mexer em alertas: listas, início e loja voltam a perguntar. */
function useRefazerAlertas() {
  const cliente = useQueryClient();
  return () => {
    void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'alertas'] });
    void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'inicio'] });
    void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'loja'] });
    void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'aprendizado'] });
  };
}

export function useLoteAlertas() {
  const refazer = useRefazerAlertas();
  return useMutation({ mutationFn: (p: PedidoLote) => cameras.lote(p), onSuccess: refazer });
}

export function useReanalisar(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: () => cameras.reanalisar(id),
    onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'alerta', id] }),
  });
}

/** A câmera aberta pede a imagem à loja (como a janela da câmera na web): pergunta de novo a cada 10 s, só com a tela na frente. */
export function useCanalCameras(id: number, focado: boolean) {
  return useQuery({ queryKey: ['m', 'cameras', 'canal', id], queryFn: () => cameras.canal(id), enabled: id > 0, refetchInterval: focado ? 10_000 : false });
}

export function useSalvarCanal(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (corpo: { nome?: string; ia_ativa?: boolean; zonas?: Zona[] }) => cameras.salvarCanal(id, corpo),
    onSuccess: (canal) => {
      cliente.setQueryData(['m', 'cameras', 'canal', id], canal);
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'loja'] });
    },
  });
}

export function useAprendizadoCameras() {
  return useQuery({ queryKey: ['m', 'cameras', 'aprendizado'], queryFn: cameras.aprendizado });
}

export function useConfiguracaoCameras() {
  return useQuery({ queryKey: ['m', 'cameras', 'configuracao'], queryFn: cameras.configuracao });
}

export function useSalvarConfiguracao() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (p: PedidoConfiguracao) => cameras.salvarConfiguracao(p),
    onSuccess: (r) => {
      cliente.setQueryData(['m', 'cameras', 'configuracao'], r.configuracao);
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'inicio'] });
    },
  });
}

export function useImportarPlanilha() {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (a: ArquivoPlanilha) => cameras.importar(a),
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'configuracao'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'inicio'] });
    },
  });
}

export function useGravadorCameras(id: number) {
  return useQuery({ queryKey: ['m', 'cameras', 'gravador', id], queryFn: () => cameras.gravador(id), enabled: id > 0 });
}

export function useSalvarGravador(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (corpo: EdicaoGravador) => cameras.salvarGravador(id, corpo),
    onSuccess: (r) => {
      cliente.setQueryData(['m', 'cameras', 'gravador', id], r.gravador);
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'configuracao'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'inicio'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'loja', id] });
    },
  });
}

export function useTokenGravador(id: number) {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: () => cameras.token(id), onSuccess: () => void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'gravador', id] }) });
}

export function useInstaladorGravador(id: number) {
  return useMutation({ mutationFn: () => cameras.instalador(id) });
}

/** Pede ao agente da loja a conexão automática pela API Intelbras (vale no próximo sinal). */
export function useConectarApi(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: () => cameras.conectarApi(id),
    onSuccess: (r) => cliente.setQueryData(['m', 'cameras', 'gravador', id], r.gravador),
  });
}

/** Liga, troca a chave ou desliga a conexão direta Intelbras da loja. */
export function useConexaoDireta(id: number) {
  const cliente = useQueryClient();
  return useMutation({
    mutationFn: (acao: 'ligar' | 'trocar' | 'desligar') => cameras.conexaoDireta(id, acao),
    onSuccess: (r) => {
      cliente.setQueryData(['m', 'cameras', 'gravador', id], r.gravador);
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'configuracao'] });
      void cliente.invalidateQueries({ queryKey: ['m', 'cameras', 'inicio'] });
    },
  });
}
