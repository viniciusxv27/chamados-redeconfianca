/**
 * Peças do Acompanhamento de Fibras: cor de cada status (as do Kanban da web), o cartão da venda e as
 * linhas de detalhe da ficha.
 */
import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { Cartao, Icone, type NomeIcone, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import type { CartaoFibra } from '@/services/modulos/acompanhamento_fibras';
import { comAlfa } from '@/utils/formatar';

export const COR_ACOMP_FIBRAS = '#6D28D9';

/** Cor do status (templates/acompanhamento_fibras/kanban.html, mesmas famílias do /fibras/). */
export function corDoStatus(chave: string) {
  if (chave === 'instalado') return estado.sucesso;
  if (chave === 'cancelado') return estado.perigo;
  if (chave === 'agendado') return estado.info;
  if (chave === 'problema') return '#DC2626';
  if (chave === 'pendente') return '#B45309';
  if (chave.startsWith('pendente')) return estado.alerta;
  return marca[500];
}

/** "2026-12-15" → "15/12/26". */
export function dataCurta(iso: string | null | undefined) {
  if (!iso) return '';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return a && m && d ? `${d}/${m}/${a.slice(2)}` : '';
}

export function irParaFicha(id: number) {
  router.push({ pathname: '/modulo/acompanhamento_fibras/venda/[id]', params: { id: String(id) } } as unknown as Href);
}

export function irParaChat(id: number, chatId: number) {
  router.push({ pathname: '/modulo/acompanhamento_fibras/chat/[id]', params: { id: String(id), chat: String(chatId) } } as unknown as Href);
}

function Info({ icone, texto }: { icone: NomeIcone; texto: string }) {
  return (
    <View className="flex-row items-center gap-1">
      <Icone nome={icone} tamanho={13} cor="#9CA3AF" />
      <Texto variante="legenda" tom="fraco" numberOfLines={1}>
        {texto}
      </Texto>
    </View>
  );
}

/** Um cartão do Kanban (os campos do cartão da web: cliente, venda, data, plano, loja, vendedor, tags). */
export function CartaoVenda({ f, mostrarLoja }: { f: CartaoFibra; mostrarLoja: boolean }) {
  const cor = corDoStatus(f.status);
  return (
    <Pressionavel onPress={() => irParaFicha(f.id)} accessibilityLabel={`Venda ${f.venda} de ${f.cliente || 'cliente sem nome'}`}>
      <Cartao style={{ padding: 14, gap: 6, borderLeftWidth: 3, borderLeftColor: cor }}>
        <Texto variante="corpo" style={{ fontWeight: '600' }} numberOfLines={1}>
          {f.cliente || 'Cliente sem nome'}
        </Texto>
        <View className="flex-row flex-wrap gap-3">
          <Info icone="pricetag-outline" texto={f.venda} />
          {f.data_venda ? <Info icone="calendar-outline" texto={dataCurta(f.data_venda)} /> : null}
          {mostrarLoja ? <Info icone="storefront-outline" texto={f.loja || '—'} /> : null}
          {f.vendedor ? <Info icone="person-outline" texto={f.vendedor} /> : null}
        </View>
        {f.plano ? (
          <Texto variante="legenda" tom="suave" numberOfLines={2}>
            {f.plano}
          </Texto>
        ) : null}
        {f.agendamento || f.suporte_aberto ? (
          <View className="flex-row flex-wrap gap-2">
            {f.agendamento ? <Selo texto={`Agendado ${dataCurta(f.agendamento).slice(0, 5)}`} cor={estado.info} /> : null}
            {f.suporte_aberto ? <Selo texto={`Suporte ${f.suporte_aberto}`} cor={COR_ACOMP_FIBRAS} /> : null}
          </View>
        ) : null}
      </Cartao>
    </Pressionavel>
  );
}

/** Linha "rótulo: valor" da ficha; some quando o valor é vazio (como o `campo()` da web). */
export function Dado({ rotulo, valor }: { rotulo: string; valor: string | null | undefined }) {
  return (
    <View style={{ paddingVertical: 6, gap: 2 }}>
      <Texto variante="legenda" tom="fraco">
        {rotulo}
      </Texto>
      <Texto variante="corpo" selectable>
        {valor || '—'}
      </Texto>
    </View>
  );
}

export function Secao({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  return (
    <Cartao style={{ paddingHorizontal: 14, paddingVertical: 10, gap: 2 }}>
      <Texto variante="rotulo" tom="fraco" style={{ paddingBottom: 4 }}>
        {titulo}
      </Texto>
      {children}
    </Cartao>
  );
}

export function Faixa({ cor, icone, texto }: { cor: string; icone: NomeIcone; texto: string }) {
  return (
    <View style={{ flexDirection: 'row', gap: 10, padding: 12, borderRadius: 12, backgroundColor: comAlfa(cor, 0.1) }}>
      <Icone nome={icone} tamanho={18} cor={cor} />
      <Texto variante="legenda" tom="suave" className="flex-1">
        {texto}
      </Texto>
    </View>
  );
}
