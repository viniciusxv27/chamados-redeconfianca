/** Auditoria SAP × Vivo GO (a /sap/ da web): abas, filtros, busca e a lista de divergências. */
import { type Href, Redirect, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { FlatList, RefreshControl, View } from 'react-native';

import { Indicador } from '@/components/modulos/comum';
import { FiltrosAuditoria, RodapeAuditoria } from '@/components/modulos/sap/filtros';
import { AZUL_SAP, CartaoLinha, textoDaRota } from '@/components/modulos/sap/pecas';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BarraDetalhe, CabecalhoGrande, EsqueletoLista, EsqueletoRodape, EstadoErro, EstadoVazio, Tela } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAuditoria } from '@/hooks/modulos/sap';
import { ErroApi, mensagemDoErro } from '@/services/api';
import type { FiltroAuditoria } from '@/services/modulos/sap';
import { numero, reais } from '@/utils/dinheiro';

export default function AuditoriaSap() {
  // O aviso "linha resolvida" e os atalhos do painel chegam com os filtros da URL da web.
  const p = useLocalSearchParams<Record<keyof FiltroAuditoria, string>>();
  const [filtro, setFiltro] = useState<FiltroAuditoria>(() => ({
    grupo: textoDaRota(p.grupo) ?? (textoDaRota(p.q) || textoDaRota(p.situacao) ? 'todos' : undefined),
    mes: textoDaRota(p.mes) ?? (textoDaRota(p.q) ? 'todos' : undefined),
    de: textoDaRota(p.de),
    ate: textoDaRota(p.ate),
    tipo: textoDaRota(p.tipo),
    loja: textoDaRota(p.loja),
    situacao: textoDaRota(p.situacao),
    presenca: textoDaRota(p.presenca),
    comparacao: textoDaRota(p.comparacao),
    ordem: textoDaRota(p.ordem),
  }));
  const { texto, setTexto, busca } = useBuscaAdiada(textoDaRota(p.q) ?? '');
  const q = useAuditoria(useMemo(() => ({ ...filtro, q: busca || undefined }), [filtro, busca]));
  const primeira = q.data?.pages[0];
  const itens = useMemo(() => q.data?.pages.flatMap((x) => x.resultados) ?? [], [q.data]);
  const r = primeira?.resumo;

  // Sem liberação, a web leva para o estoque; aqui também.
  if (q.error instanceof ErroApi && q.error.status === 403) return <Redirect href={'/modulo/sap/estoque' as Href} />;

  return (
    <Tela>
      <BarraDetalhe />
      <FlatList
        data={itens}
        keyExtractor={(l) => String(l.id)}
        renderItem={({ item }) => <CartaoLinha l={item} />}
        ListHeaderComponent={
          <View style={{ marginHorizontal: -20 }}>
            <CabecalhoGrande titulo="Auditoria" subtitulo="SAP × Vivo GO" />
            <View style={{ paddingHorizontal: 20, gap: 14 }}>
              <FiltrosAuditoria filtro={filtro} aoMudar={setFiltro} escolhas={primeira} texto={texto} aoDigitar={setTexto} />
              {r ? (
                <View className="flex-row flex-wrap gap-3">
                  <Indicador rotulo="Abertas" valor={numero(r.abertas)} detalhe={`de ${numero(r.total)} linha(s) no filtro`} icone="alert-circle-outline" cor={r.abertas ? estado.alerta : estado.sucesso} />
                  <Indicador rotulo="Diferença de valor" valor={reais(r.em_risco)} detalhe={`${numero(r.resolvidas)} resolvida(s) · ${r.percentual}%`} icone="cash-outline" cor={AZUL_SAP} />
                </View>
              ) : null}
            </View>
          </View>
        }
        ListEmptyComponent={
          q.isPending ? (
            <EsqueletoLista quantos={4} />
          ) : q.isError ? (
            <EstadoErro mensagem={mensagemDoErro(q.error)} aoTentar={() => void q.refetch()} />
          ) : primeira?.tem_espelho === false ? (
            <EstadoVazio icone="server-outline" titulo="A auditoria ainda não foi trazida do SAP" texto={primeira.e_gestor ? 'Use "Atualizar do SAP" na entrada da Visão SAP.' : 'Peça para a administração atualizar a auditoria.'} />
          ) : (
            <EstadoVazio icone="checkmark-done-outline" titulo="Nenhuma linha com esse filtro" texto="Troque o filtro ou veja também as já resolvidas." />
          )
        }
        ListFooterComponent={q.isFetchingNextPage ? <EsqueletoRodape /> : q.hasNextPage ? undefined : <RodapeAuditoria escolhas={primeira} />}
        contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 48, gap: 12 }}
        onEndReachedThreshold={0.4}
        onEndReached={() => q.hasNextPage && !q.isFetchingNextPage && q.fetchNextPage()}
        refreshControl={<RefreshControl refreshing={q.isRefetching && !q.isFetchingNextPage} onRefresh={() => void q.refetch()} tintColor={AZUL_SAP} colors={[AZUL_SAP]} />}
        keyboardDismissMode="on-drag"
        keyboardShouldPersistTaps="handled"
      />
    </Tela>
  );
}
