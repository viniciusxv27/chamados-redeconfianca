/**
 * Histórico geral das vendas (/vendas/historico/ do portal, só SUPERADMIN, 09/12/2026): lançamentos, edições e
 * exclusões juntos, do mais novo para o mais antigo. Edição e exclusão trazem quem, quando, o motivo e o antes e o
 * depois de cada campo; o lançamento, quem lançou, o PDV, o vendedor, o cliente e o total.
 */
import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { View } from 'react-native';

import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Campo, Cartao, Chip, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useHistoricoVendas } from '@/hooks/modulos/vendas';
import type { EventoHistorico, FiltroHistorico } from '@/services/modulos/vendas';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

const ACOES: { valor: NonNullable<FiltroHistorico['acao']>; rotulo: string }[] = [
  { valor: '', rotulo: 'Tudo' },
  { valor: 'lancamento', rotulo: 'Lançamentos' },
  { valor: 'edicao', rotulo: 'Edições' },
  { valor: 'exclusao', rotulo: 'Exclusões' },
];

const COR_TIPO = { lancamento: estado.sucesso, edicao: estado.info, exclusao: estado.perigo } as const;
const ROTULO_TIPO = { lancamento: 'Lançada', edicao: 'Editada', exclusao: 'Excluída' } as const;

export default function HistoricoVendas() {
  const [acao, setAcao] = useState<NonNullable<FiltroHistorico['acao']>>('');
  const { texto, setTexto, busca } = useBuscaAdiada();
  const { texto: textoPdv, setTexto: setTextoPdv, busca: pdv } = useBuscaAdiada();
  const filtro = useMemo<FiltroHistorico>(() => {
    // Só número = nº da venda; texto = quem lançou/editou.
    const so = busca.trim();
    return { acao, venda: /^\d+$/.test(so) ? so : '', usuario: /^\d+$/.test(so) ? '' : so, pdv: pdv.trim() };
  }, [acao, busca, pdv]);
  const consulta = useHistoricoVendas(filtro);
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const total = consulta.data?.pages[0]?.total ?? 0;

  return (
    <TelaLista
      titulo="Histórico geral"
      subtitulo={consulta.isPending ? ' ' : `${total} ${total === 1 ? 'evento' : 'eventos'}`}
      consulta={consulta}
      itens={itens}
      chave={(e) => `${e.tipo}-${e.venda_id ?? ''}-${e.quando}`}
      item={(e) => <Evento e={e} />}
      vazio={{ icone: 'time-outline', titulo: 'Nada no histórico', texto: 'Nenhum lançamento, edição ou exclusão com esses filtros.' }}
      filtros={
        <>
          <Campo icone="search" placeholder="Nº da venda ou quem lançou/editou" value={texto} onChangeText={setTexto} returnKeyType="search" autoCorrect={false} clearButtonMode="while-editing" />
          <Campo icone="storefront-outline" placeholder="PDV" value={textoPdv} onChangeText={setTextoPdv} returnKeyType="search" autoCorrect={false} clearButtonMode="while-editing" />
          <View className="flex-row flex-wrap gap-2">
            {ACOES.map((a) => (
              <Chip key={a.valor || 'tudo'} rotulo={a.rotulo} ativo={acao === a.valor} onPress={() => setAcao(a.valor)} />
            ))}
          </View>
        </>
      }
    />
  );
}

function Evento({ e }: { e: EventoHistorico }) {
  const abrir = e.venda_id && e.tipo !== 'exclusao' ? () => router.push({ pathname: '/modulo/vendas/[id]', params: { id: String(e.venda_id) } } as unknown as Href) : undefined;
  return (
    <Cartao onPress={abrir} acessibilidade={`${ROTULO_TIPO[e.tipo]} venda ${e.venda_id ?? ''}`} style={{ padding: 14, gap: 6 }}>
      <View className="flex-row items-center gap-2">
        <Selo texto={ROTULO_TIPO[e.tipo]} cor={COR_TIPO[e.tipo]} />
        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
          {e.venda_id ? `Venda #${e.venda_id}` : 'Venda'}
        </Texto>
        {e.tipo === 'lancamento' && e.total !== undefined ? <Texto variante="corpoForte">{reais(e.total)}</Texto> : null}
      </View>
      <Texto variante="legenda" tom="fraco">
        {[dataHora(e.quando), e.por, e.pdv].filter(Boolean).join(' · ')}
      </Texto>
      {e.tipo === 'lancamento' ? (
        <Texto variante="legenda" tom="suave" numberOfLines={2}>
          {[e.cliente, e.vendedor ? `Vendedor: ${e.vendedor}` : '', `${e.produtos ?? 0} produto(s) · ${e.servicos ?? 0} serviço(s)`].filter(Boolean).join(' · ')}
        </Texto>
      ) : null}
      {e.motivo ? (
        <Texto variante="legenda" style={{ color: marca[600] }}>
          {`Motivo: ${e.motivo}`}
        </Texto>
      ) : null}
      {e.resumo ? (
        <Texto variante="legenda" tom="suave" numberOfLines={3}>
          {e.resumo}
        </Texto>
      ) : null}
      {(e.linhas ?? []).map((l, j) => (
        <Texto key={j} variante="legenda" tom="suave">
          {`${l.item ? `${l.item} · ` : ''}${l.campo}: ${l.antes || '—'} → ${l.depois || '—'}`}
        </Texto>
      ))}
    </Cartao>
  );
}
