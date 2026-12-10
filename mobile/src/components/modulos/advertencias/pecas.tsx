/** Peças do módulo Advertências: selo do status, cartão da lista e datas. */
import { router, type Href } from 'expo-router';
import { View } from 'react-native';

import { Cartao, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import type { AdvertenciaResumo, StatusAdvertencia } from '@/services/modulos/advertencias';

export const VERMELHO_ADV = '#B91C1C';

export const COR_STATUS: Record<StatusAdvertencia, string> = {
  SOLICITADA: estado.alerta,
  DOCUMENTO_ENVIADO: estado.info,
  ASSINADA: estado.sucesso,
  CANCELADA: '#6B7280',
};

/** AAAA-MM-DD (ou ISO com hora) → DD/MM/AAAA. */
export function dataBR(iso: string | null | undefined) {
  if (!iso) return '—';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

export function irPara(pathname: string, params?: Record<string, string>) {
  router.push({ pathname, params } as unknown as Href);
}

export function SeloAdv({ status, nome }: { status: StatusAdvertencia; nome: string }) {
  return <Selo texto={nome} cor={COR_STATUS[status] ?? '#6B7280'} />;
}

export function SeloReincidencia({ a }: { a: Pick<AdvertenciaResumo, 'reincidente' | 'numero' | 'mesmo_motivo'> }) {
  if (!a.reincidente) return null;
  return <Selo texto={`${a.numero}ª advertência${a.mesmo_motivo ? ' · mesmo motivo' : ''}`} cor={VERMELHO_ADV} />;
}

export function CartaoAdvertencia({ a, aoAbrir }: { a: AdvertenciaResumo; aoAbrir?: () => void }) {
  const cancelada = a.status === 'CANCELADA';
  return (
    <Cartao onPress={aoAbrir ?? (() => irPara(`/modulo/advertencias/${a.id}`))} acessibilidade={`Advertência de ${a.nome}`} style={{ padding: 14, gap: 8, opacity: cancelada ? 0.75 : 1 }}>
      <View className="flex-row items-start gap-2">
        <View className="flex-1">
          <Texto variante="corpoForte" numberOfLines={1} style={cancelada ? { textDecorationLine: 'line-through' } : undefined}>
            {a.nome}
          </Texto>
          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
            {[`Nº ${a.id}`, a.loja, a.chamado ? `chamado #${a.chamado}` : null].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        <SeloAdv status={a.status} nome={a.status_nome} />
      </View>
      <Texto variante="legenda" tom="suave" numberOfLines={2}>
        {`${a.motivo_texto} · ${a.tipo_nome} · aplicação ${dataBR(a.data_prevista ?? a.solicitada_em)}`}
      </Texto>
      {a.reincidente ? <SeloReincidencia a={a} /> : null}
    </Cartao>
  );
}

/** Escolha por texto sobre o Seletor do app (que trabalha com id numérico). '' = sem filtro. */
export function SeletorTextoAdv({ rotulo, opcoes, valor, aoEscolher, todos = 'Todos' }: { rotulo: string; opcoes: { valor: string; nome: string }[]; valor: string; aoEscolher: (v: string) => void; todos?: string | null }) {
  const lista = [...(todos ? [{ valor: '', nome: todos }] : []), ...opcoes];
  const atual = lista.findIndex((o) => o.valor === valor);
  return (
    <Seletor
      rotulo={rotulo}
      placeholder={todos ?? 'Escolha'}
      itens={lista.map((o, i) => ({ id: i + 1, nome: o.nome }))}
      valor={atual >= 0 ? atual + 1 : null}
      aoEscolher={(id) => aoEscolher(lista[id - 1]?.valor ?? '')}
    />
  );
}
