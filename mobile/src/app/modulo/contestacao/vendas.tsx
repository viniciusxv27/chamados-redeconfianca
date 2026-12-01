import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { ScrollView, View } from 'react-native';

import { CartaoVenda } from '@/components/modulos/contestacao/pecas';
import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Campo, Chip, Texto } from '@/components/ui';
import { useVendas } from '@/hooks/modulos/contestacao';
import type { FiltroVendas } from '@/services/modulos/contestacao';
import { reais } from '@/utils/dinheiro';

/**
 * A base do ciclo (lote mais novo), no escopo da pessoa: o gerente vê a loja, o CN só as dele.
 * Filtros da tela da web: busca, pilar, loja, vendedor ("ver as vendas dele"), só as sem resposta
 * (o "Faltam" da trava) e as antigas (lotes anteriores, só conferência).
 */
export default function VendasDaBase() {
  const params = useLocalSearchParams<{ vendedor?: string; filial?: string; sem_resposta?: string; antigas?: string }>();
  const { texto, setTexto, busca } = useBuscaAdiada();
  const [pilar, setPilar] = useState('');
  const [filial, setFilial] = useState(params.filial ?? '');
  const [semResposta, setSemResposta] = useState(params.sem_resposta === '1');
  const antigas = params.antigas === '1';
  const vendedor = params.vendedor ?? '';
  const filtro = useMemo<FiltroVendas>(
    () => ({ q: busca || undefined, pilar: pilar || undefined, filial: filial || undefined, vendedor: vendedor || undefined, sem_resposta: semResposta, antigas }),
    [busca, pilar, filial, vendedor, semResposta, antigas],
  );
  const consulta = useVendas(filtro);
  const primeira = consulta.data?.pages[0];
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);

  const filtros = (
    <>
      <Campo icone="search" placeholder="Vendedor, cliente ou CPF/CNPJ" value={texto} onChangeText={setTexto} returnKeyType="search" autoCorrect={false} clearButtonMode="while-editing" />
      {vendedor ? (
        <Texto variante="legenda" tom="suave">
          Vendas de {vendedor}
        </Texto>
      ) : null}
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20 }}>
        {!antigas ? <Chip rotulo="Só sem resposta" ativo={semResposta} onPress={() => setSemResposta((v) => !v)} /> : null}
        {(primeira?.pilares ?? []).map((p) => (
          <Chip key={p} rotulo={p} ativo={pilar === p} onPress={() => setPilar(pilar === p ? '' : p)} />
        ))}
      </ScrollView>
      {(primeira?.filiais?.length ?? 0) > 1 || filial ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20 }}>
          <Chip rotulo="Todas as lojas" ativo={!filial} onPress={() => setFilial('')} />
          {(primeira?.filiais ?? []).map((f) => (
            <Chip key={f} rotulo={f} ativo={filial === f} onPress={() => setFilial(f)} />
          ))}
        </ScrollView>
      ) : null}
      {primeira ? (
        <View className="flex-row justify-between">
          <Texto variante="legenda" tom="suave">
            {primeira.total} venda(s)
          </Texto>
          <Texto variante="legenda" tom="suave">
            {reais(primeira.receita_total)}
          </Texto>
        </View>
      ) : null}
    </>
  );

  return (
    <TelaLista
      titulo={antigas ? 'Contestações antigas' : 'Base do ciclo'}
      subtitulo={antigas ? 'Lotes anteriores' : 'Contestação'}
      consulta={consulta}
      itens={itens}
      chave={(v) => String(v.id)}
      item={(v) => <CartaoVenda v={v} onPress={() => router.push(`/modulo/contestacao/venda/${v.id}` as Href)} />}
      vazio={{
        icone: 'receipt-outline',
        titulo: semResposta ? 'Tudo respondido' : 'Nenhuma venda',
        texto: semResposta ? 'Todas as vendas já têm Sim ou Não.' : 'Nada na base com esses filtros.',
      }}
      filtros={filtros}
    />
  );
}
