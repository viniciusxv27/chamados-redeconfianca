import { useMemo, useState } from 'react';
import { FlatList, RefreshControl, ScrollView, View } from 'react-native';

import { abrirArquivo } from '@/components/modulos/comum';
import { Pilulas } from '@/components/modulos/mercadinho/formulario';
import { CartaoRenova, COR_SITUACAO, ROXO_RENOVA } from '@/components/modulos/renova/pecas';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BarraDetalhe, BotaoIcone, CabecalhoGrande, Campo, Cartao, Entrada, EsqueletoLista, EstadoErro, EstadoVazio, Pressionavel, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { fontes } from '@/constants/theme';
import { useGestaoRenova } from '@/hooks/modulos/renova';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { reais } from '@/utils/dinheiro';
import { comAlfa, dataHora } from '@/utils/formatar';

const DATA = /^\d{4}-\d{2}-\d{2}$/;

/** Quadro de gestão do financeiro (a /renova/gestao/ da web): resumo por situação, filtros, lista e planilha. */
export default function GestaoRenova() {
  const cores = useCores();
  const { texto, setTexto, busca } = useBuscaAdiada();
  const [situacao, setSituacao] = useState<string | undefined>(undefined);
  const [loja, setLoja] = useState<number | undefined>(undefined);
  const [de, setDe] = useState('');
  const [ate, setAte] = useState('');
  const filtro = useMemo(
    () => ({ q: busca || undefined, situacao, loja, de: DATA.test(de) ? de : undefined, ate: DATA.test(ate) ? ate : undefined }),
    [busca, situacao, loja, de, ate],
  );
  const consulta = useGestaoRenova(filtro);
  const primeira = consulta.data?.pages[0];
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);

  const cabecalho = (
    <View style={{ gap: 16, paddingBottom: 4 }}>
      <View className="flex-row flex-wrap gap-3">
        {(primeira?.resumo ?? []).map((s) => {
          const cor = COR_SITUACAO[s.codigo] ?? ROXO_RENOVA;
          const ativo = situacao === s.codigo;
          return (
            <Pressionavel
              key={s.codigo}
              onPress={() => setSituacao(ativo ? undefined : s.codigo)}
              vibrar
              accessibilityRole="button"
              accessibilityState={{ selected: ativo }}
              style={{ flexBasis: '47%', flexGrow: 1, padding: 14, borderRadius: 16, gap: 4, borderWidth: 1.5, borderColor: ativo ? cor : cores.borda, backgroundColor: ativo ? comAlfa(cor, 0.1) : cores.superficie }}>
              <Texto variante="titulo3" style={{ color: cor, fontFamily: fontes.negrito }}>
                {String(s.quantidade)}
              </Texto>
              <Texto variante="legenda" numberOfLines={2}>
                {s.rotulo}
              </Texto>
              <Texto variante="legenda" tom="suave">
                {reais(s.valor)}
              </Texto>
            </Pressionavel>
          );
        })}
      </View>
      <Campo icone="search" placeholder="Código, IMEI, modelo, vendedor ou nº da venda" value={texto} onChangeText={setTexto} autoCorrect={false} clearButtonMode="while-editing" />
      {primeira?.lojas?.length ? (
        <Pilulas opcoes={[{ valor: undefined as number | undefined, rotulo: 'Todas as lojas' }, ...primeira.lojas.map((l) => ({ valor: l.id as number | undefined, rotulo: l.nome }))]} valor={loja} aoMudar={setLoja} />
      ) : null}
      <View className="flex-row gap-3">
        <View className="flex-1">
          <Campo rotulo="De (AAAA-MM-DD)" value={de} onChangeText={setDe} maxLength={10} />
        </View>
        <View className="flex-1">
          <Campo rotulo="Até (AAAA-MM-DD)" value={ate} onChangeText={setAte} maxLength={10} />
        </View>
      </View>
      <Texto variante="legenda" tom="fraco">{`${primeira?.total ?? 0} avaliação(ões) no filtro`}</Texto>
    </View>
  );

  return (
    <Tela>
      <BarraDetalhe
        direita={primeira?.planilha ? <BotaoIcone icone="download-outline" rotulo="Planilha (CSV)" onPress={() => void abrirArquivo(primeira.planilha as string, 'renova-gestao.csv')} /> : undefined}
      />
      {consulta.isPending ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Quadro de gestão" subtitulo="Vini Renova · financeiro" />
          <View className="px-5">
            <EsqueletoLista quantos={4} />
          </View>
        </ScrollView>
      ) : consulta.isError && !itens.length ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Quadro de gestão" subtitulo="Vini Renova · financeiro" />
          <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
        </ScrollView>
      ) : (
        <FlatList
          data={itens}
          keyExtractor={(r) => String(r.id)}
          renderItem={({ item, index }) => (
            <Entrada indice={index < 10 ? index : 0}>
              <View style={{ gap: 4 }}>
                <CartaoRenova r={item} />
                {item.aprovacao_por || item.recebido_por ? (
                  <Cartao style={{ paddingHorizontal: 14, paddingVertical: 8, gap: 2 }}>
                    {item.aprovacao_por ? (
                      <Texto variante="legenda" tom="suave">{`Decidido por ${item.aprovacao_por}${item.aprovacao_em ? ` · ${dataHora(item.aprovacao_em)}` : ''}`}</Texto>
                    ) : null}
                    {item.recebido_por ? (
                      <Texto variante="legenda" tom="suave">{`Recebimento por ${item.recebido_por}${item.recebido_em ? ` · ${dataHora(item.recebido_em)}` : ''}${item.recebimento_obs ? ` — ${item.recebimento_obs}` : ''}`}</Texto>
                    ) : null}
                  </Cartao>
                ) : null}
              </View>
            </Entrada>
          )}
          ListHeaderComponent={
            <View style={{ marginHorizontal: -20, paddingBottom: 2 }}>
              <CabecalhoGrande titulo="Quadro de gestão" subtitulo="Vini Renova · financeiro" />
              <View style={{ paddingHorizontal: 20 }}>{cabecalho}</View>
            </View>
          }
          ListFooterComponent={consulta.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          ListEmptyComponent={<EstadoVazio icone="stats-chart-outline" titulo="Nada neste filtro" texto="Mude a situação, a loja ou o período." />}
          contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 48, gap: 12 }}
          onEndReachedThreshold={0.4}
          onEndReached={() => consulta.hasNextPage && !consulta.isFetchingNextPage && consulta.fetchNextPage()}
          refreshControl={<RefreshControl refreshing={consulta.isRefetching && !consulta.isFetchingNextPage} onRefresh={() => void consulta.refetch()} tintColor={ROXO_RENOVA} colors={[ROXO_RENOVA]} />}
          keyboardDismissMode="on-drag"
          keyboardShouldPersistTaps="handled"
        />
      )}
    </Tela>
  );
}
