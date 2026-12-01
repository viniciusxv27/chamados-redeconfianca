import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { ScrollView, View } from 'react-native';

import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { TelaModulo } from '@/components/modulos/comum';
import { Campo, Cartao, Chip, EstadoVazio, Texto } from '@/components/ui';
import { useHistoricoContestacao } from '@/hooks/modulos/contestacao';
import type { FiltroHistorico } from '@/services/modulos/contestacao';
import { dataHora } from '@/utils/formatar';

/** Histórico de ações nas contestações (/contestacao/historico/): até 200, no escopo do gestor. */
export default function HistoricoContestacao() {
  const { texto, setTexto, busca } = useBuscaAdiada();
  const numero = useBuscaAdiada();
  const [acao, setAcao] = useState('');
  const filtro = useMemo<FiltroHistorico>(() => ({ q: busca || undefined, contestacao: numero.busca || undefined, acao: acao || undefined }), [busca, numero.busca, acao]);
  const consulta = useHistoricoContestacao(filtro);
  const d = consulta.data;
  return (
    <TelaModulo
      titulo="Histórico"
      subtitulo="Contestação"
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}>
      <Campo icone="search" placeholder="Pessoa, vendedor ou observação" value={texto} onChangeText={setTexto} autoCorrect={false} clearButtonMode="while-editing" />
      <Campo icone="pricetag-outline" placeholder="Nº da contestação" value={numero.texto} onChangeText={numero.setTexto} keyboardType="number-pad" />
      {d ? (
        <>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20 }}>
            <Chip rotulo="Todas" ativo={!acao} onPress={() => setAcao('')} />
            {d.acoes.map((a) => (
              <Chip key={a.valor} rotulo={a.rotulo} ativo={acao === a.valor} onPress={() => setAcao(a.valor)} />
            ))}
          </ScrollView>
          <View style={{ gap: 10 }}>
            {d.resultados.map((h) => (
              <Cartao key={h.id} onPress={h.contestacao ? () => router.push(`/modulo/contestacao/contestacao/${h.contestacao}` as Href) : undefined} style={{ padding: 12, gap: 4 }}>
                <Texto variante="corpoForte">
                  {h.acao_rotulo}
                  {h.contestacao ? ` · #${h.contestacao}` : ''}
                  {h.pelo_carrinho ? ' (carrinho)' : ''}
                </Texto>
                <Texto variante="legenda" tom="suave">
                  {h.pessoa?.nome ?? 'Sistema'} · {dataHora(h.em)}
                  {h.venda ? ` · ${h.venda.filial} · ${h.venda.vendedor}` : ''}
                </Texto>
                {h.observacao ? (
                  <Texto variante="legenda" numberOfLines={3}>
                    {h.observacao}
                  </Texto>
                ) : null}
              </Cartao>
            ))}
          </View>
          {!d.resultados.length ? <EstadoVazio icone="reader-outline" titulo="Nada no histórico" texto="Nenhuma ação com esses filtros." /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
