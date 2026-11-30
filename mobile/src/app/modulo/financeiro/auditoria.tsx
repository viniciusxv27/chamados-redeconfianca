import { useEffect, useMemo, useState } from 'react';
import { FlatList, RefreshControl, ScrollView, View } from 'react-native';

import { AZUL_FINANCEIRO } from '@/components/modulos/financeiro/pecas';
import { BarraDetalhe, CabecalhoGrande, Campo, Cartao, Chip, EsqueletoLista, EstadoErro, EstadoVazio, Selo, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { useAuditoria } from '@/hooks/modulos/financeiro';
import { mensagemDoErro } from '@/services/api';
import type { RegistroLog } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

/** Rastreabilidade (/financeiro/auditoria/): quem fez cada movimento, quando, de onde, com o antes e o depois. */
export default function Rastreabilidade() {
  const [texto, setTexto] = useState('');
  const [q, setQ] = useState('');
  const [area, setArea] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setQ(texto.trim()), 400);
    return () => clearTimeout(t);
  }, [texto]);
  const filtro = useMemo(() => ({ q: q || undefined, area: area || undefined }), [q, area]);
  const consulta = useAuditoria(filtro);
  const primeira = consulta.data?.pages[0];
  const registros = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const [aberto, setAberto] = useState<number | null>(null);

  const cabecalho = (
    <View style={{ gap: 12, paddingBottom: 4 }}>
      <Campo icone="search" placeholder="Descrição, pessoa ou IP" value={texto} onChangeText={setTexto} autoCorrect={false} />
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20 }}>
        <Chip rotulo="Todas as áreas" ativo={area === ''} onPress={() => setArea('')} />
        {(primeira?.areas ?? []).map((a) => (
          <Chip key={a.valor} rotulo={a.rotulo} ativo={area === a.valor} onPress={() => setArea(a.valor)} />
        ))}
      </ScrollView>
    </View>
  );

  return (
    <Tela>
      <BarraDetalhe />
      {consulta.isPending ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Rastreabilidade" />
          <View className="px-5">
            <EsqueletoLista quantos={5} />
          </View>
        </ScrollView>
      ) : consulta.isError && !registros.length ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Rastreabilidade" />
          <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
        </ScrollView>
      ) : (
        <FlatList
          data={registros}
          keyExtractor={(r) => String(r.id)}
          renderItem={({ item }) => <Registro r={item} aberto={aberto === item.id} aoTocar={() => setAberto(aberto === item.id ? null : item.id)} />}
          ListHeaderComponent={
            <View style={{ marginHorizontal: -20 }}>
              <CabecalhoGrande titulo="Rastreabilidade" subtitulo={primeira ? `${primeira.total} registro(s)` : undefined} />
              <View style={{ paddingHorizontal: 20 }}>{cabecalho}</View>
            </View>
          }
          ListFooterComponent={consulta.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          ListEmptyComponent={<EstadoVazio icone="finger-print-outline" titulo="Nada encontrado" />}
          contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 48, gap: 10 }}
          onEndReachedThreshold={0.4}
          onEndReached={() => consulta.hasNextPage && !consulta.isFetchingNextPage && consulta.fetchNextPage()}
          refreshControl={
            <RefreshControl refreshing={consulta.isRefetching && !consulta.isFetchingNextPage} onRefresh={() => void consulta.refetch()} tintColor={AZUL_FINANCEIRO} colors={[AZUL_FINANCEIRO]} />
          }
          keyboardDismissMode="on-drag"
        />
      )}
    </Tela>
  );
}

function valorTexto(v: unknown) {
  if (v == null || v === '') return '—';
  return typeof v === 'object' ? JSON.stringify(v) : String(v);
}

function Registro({ r, aberto, aoTocar }: { r: RegistroLog; aberto: boolean; aoTocar: () => void }) {
  const mudancas = r.depois && r.acao !== 'CRIAR' ? Object.entries(r.depois) : [];
  return (
    <Cartao onPress={aoTocar} style={{ padding: 14, gap: 6 }}>
      <View className="flex-row items-center justify-between gap-2">
        <Selo texto={r.acao_nome} cor={r.acao === 'BAIXAR' ? '#27AE60' : ['ESTORNAR', 'CANCELAR', 'EXCLUIR'].includes(r.acao) ? '#E74C3C' : '#3B82F6'} />
        {r.valor != null ? <Texto variante="legenda">{reais(r.valor)}</Texto> : null}
      </View>
      <Texto variante="legenda">{`${r.usuario}${r.setor ? ` (${r.setor})` : ''} · ${r.descricao}`}</Texto>
      <Texto variante="legenda" tom="fraco">
        {[dataHora(r.quando), r.loja, r.ip].filter(Boolean).join(' · ')}
      </Texto>
      {aberto ? (
        <View className="gap-1">
          {mudancas.map(([k, v]) => (
            <Texto key={k} variante="legenda" tom="suave">{`${k}: ${r.antes && k in r.antes ? `${valorTexto(r.antes[k])} → ` : ''}${valorTexto(v)}`}</Texto>
          ))}
          {r.rota ? <Texto variante="legenda" tom="fraco">{`Tela: ${r.rota}`}</Texto> : null}
          {r.dispositivo ? (
            <Texto variante="legenda" tom="fraco" numberOfLines={2}>
              {`Aparelho: ${r.dispositivo}`}
            </Texto>
          ) : null}
        </View>
      ) : null}
    </Cartao>
  );
}
