/** Rotas do Quadro de HC (loja leva junto os filtros de item da rede). */
import { router, type Href } from 'expo-router';

import type { FiltroQuadro } from '@/services/modulos/quadro_hc';

export function abrirLoja(id: number, filtro: FiltroQuadro) {
  const params: Record<string, string> = { id: String(id) };
  if (filtro.busca) params.busca = filtro.busca;
  if (filtro.cargo) params.cargo = filtro.cargo;
  if (filtro.rapido) params.rapido = filtro.rapido;
  router.push({ pathname: '/modulo/quadro_hc/[id]', params } as unknown as Href);
}

export function abrirPessoa(id: number) {
  router.push({ pathname: '/modulo/quadro_hc/pessoa/[id]', params: { id: String(id) } } as unknown as Href);
}

export function abrirAjuste(id: number) {
  router.push({ pathname: '/modulo/quadro_hc/ajuste/[id]', params: { id: String(id) } } as unknown as Href);
}

export function abrirPrevisto(id: number) {
  router.push({ pathname: '/modulo/quadro_hc/previsto/[id]', params: { id: String(id) } } as unknown as Href);
}

export function abrirMovimentacoes() {
  router.push('/modulo/quadro_hc/movimentacoes' as Href);
}

/** Nova movimentação (com a pessoa já escolhida, se vier). */
export function abrirMovimentar(colaborador?: number) {
  router.push({ pathname: '/modulo/quadro_hc/movimentar', params: colaborador ? { colaborador: String(colaborador) } : {} } as unknown as Href);
}

export function abrirCarteiras() {
  router.push('/modulo/quadro_hc/carteiras' as Href);
}

/** Carteira para editar (id) ou nova ('nova'). */
export function abrirCarteira(id: number | 'nova') {
  router.push({ pathname: '/modulo/quadro_hc/carteira/[id]', params: { id: String(id) } } as unknown as Href);
}

export function abrirAcessos() {
  router.push('/modulo/quadro_hc/acessos' as Href);
}

export function abrirImportar() {
  router.push('/modulo/quadro_hc/importar' as Href);
}
