import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, FlatList, RefreshControl, ScrollView, View } from 'react-native';

import { LinhaMenu, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { Aviso, dataBr, ROXO_RENOVA } from '@/components/modulos/renova/pecas';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, Cartao, Entrada, EsqueletoLista, EstadoErro, EstadoVazio, Selo, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { estado } from '@/constants/theme';
import { useMarcarSap, useVisaoSap } from '@/hooks/modulos/renova';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { SituacaoSap, VendaSap } from '@/services/modulos/renova';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

function CartaoVenda({ v }: { v: VendaSap }) {
  const cores = useCores();
  const [aberto, setAberto] = useState(false);
  const [chamado, setChamado] = useState('');
  const [motivo, setMotivo] = useState('');
  const marcar = useMarcarSap();
  const fazer = (acao: 'ligar' | 'dispensar' | 'reabrir') =>
    marcar.mutate(
      { id: v.id, acao, chamado: chamado.trim(), observacao: motivo.trim() },
      { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) },
    );

  return (
    <Cartao style={{ padding: 16, gap: 8 }}>
      <View className="flex-row items-start justify-between gap-3">
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={2}>
            {v.cliente ?? '—'}
          </Texto>
          <Texto variante="legenda" tom="suave">
            {`CPF ${v.cpf ?? '—'}${v.vendas_vivogo.length ? ` · Vivo Go ${v.vendas_vivogo.join(', ')}` : ''}`}
          </Texto>
        </View>
        <Texto variante="legenda" tom="suave">
          {dataBr(v.data_fatura)}
        </Texto>
      </View>
      <Texto variante="legenda">{v.aparelho ?? '—'}</Texto>
      <Texto variante="legenda" tom="fraco">
        {`${v.sem_loja ? `sem loja (${v.escritorio ?? '—'})` : v.loja} · ordem ${v.ordem}${v.nota ? ` · NF ${v.nota}` : ''}${v.desconto ? ` · desc. ${reais(v.desconto)}` : ''}`}
      </Texto>

      {v.chamado ? (
        <View style={{ gap: 4 }}>
          <View className="flex-row flex-wrap items-center gap-2">
            <Selo texto={`#${v.chamado.id} · ${v.chamado.status_nome}`} cor={v.chamado.concluido ? estado.sucesso : estado.info} />
            <Botao titulo="Abrir chamado" variante="fantasma" tamanho="sm" onPress={() => router.push(`/chamado/${v.chamado?.id}` as Href)} />
          </View>
          <Texto variante="legenda" tom="suave">
            {[
              v.chamado.concluido ? `Concluído${v.chamado.concluido_em ? ` em ${dataHora(v.chamado.concluido_em)}` : ''}` : null,
              v.chamado.atendente ? `por ${v.chamado.atendente}` : null,
              v.chamado.como,
            ]
              .filter(Boolean)
              .join(' · ')}
          </Texto>
          {v.chamado.manual ? <Botao titulo="Desligar do chamado" variante="fantasma" tamanho="sm" carregando={marcar.isPending} onPress={() => fazer('reabrir')} /> : null}
        </View>
      ) : v.dispensada ? (
        <View style={{ gap: 4 }}>
          <Selo texto="Não precisa de chamado" cor="#6B7280" />
          <Texto variante="legenda" tom="suave">
            {`${v.observacao ?? ''}${v.dispensada_por ? ` — ${v.dispensada_por}` : ''}${v.dispensada_em ? ` ${dataHora(v.dispensada_em)}` : ''}`}
          </Texto>
          <Botao titulo="Voltar a cobrar" variante="fantasma" tamanho="sm" carregando={marcar.isPending} onPress={() => fazer('reabrir')} />
        </View>
      ) : (
        <View style={{ gap: 8 }}>
          <View className="flex-row flex-wrap items-center gap-2">
            <Selo texto="Sem chamado" cor={estado.perigo} />
            {v.cobrancas ? (
              <Texto variante="legenda" tom="suave">{`cobrada ${v.cobrancas}x${v.ultima_cobranca_em ? ` · última ${dataBr(v.ultima_cobranca_em)}` : ''}`}</Texto>
            ) : null}
          </View>
          {aberto ? (
            <View style={{ gap: 8, paddingTop: 4, borderTopWidth: 1, borderTopColor: cores.borda }}>
              <View className="flex-row items-end gap-2">
                <View className="flex-1">
                  <Campo rotulo="Nº do chamado" value={chamado} onChangeText={(t) => setChamado(t.replace(/\D/g, ''))} keyboardType="number-pad" placeholder="ex.: 8104" />
                </View>
                <Botao titulo="Ligar" carregando={marcar.isPending} desativado={!chamado} onPress={() => fazer('ligar')} />
              </View>
              <Campo rotulo="Ou: por que não precisa de chamado" value={motivo} onChangeText={setMotivo} multiline maxLength={1000} />
              <Botao titulo="Não precisa" variante="secundario" carregando={marcar.isPending} desativado={!motivo.trim()} onPress={() => fazer('dispensar')} />
            </View>
          ) : (
            <Botao titulo="Ligar a um chamado / não precisa" variante="fantasma" tamanho="sm" icone="link-outline" onPress={() => setAberto(true)} />
          )}
        </View>
      )}
    </Cartao>
  );
}

/** Visão Renova do SAP (a /sap/renova/ da web): ordens ZVNB × chamado de Renova pelo CPF. */
export default function VisaoRenovaSap() {
  const { texto, setTexto, busca } = useBuscaAdiada();
  const [situacao, setSituacao] = useState<SituacaoSap>('sem_chamado');
  const [mes, setMes] = useState<string | undefined>(undefined);
  const [loja, setLoja] = useState<string | undefined>(undefined);
  const filtro = useMemo(() => ({ situacao, mes, loja, q: busca || undefined }), [situacao, mes, loja, busca]);
  const consulta = useVisaoSap(filtro);
  const primeira = consulta.data?.pages[0];
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);

  const cabecalho = (
    <View style={{ gap: 14, paddingBottom: 4 }}>
      {primeira?.atualizado_em ? <Texto variante="legenda" tom="fraco">{`Espelho do SAP lido em ${dataHora(primeira.atualizado_em)}`}</Texto> : null}
      {primeira && !primeira.tem_espelho ? <Aviso texto="O espelho do SAP ainda não tem vendas com Renova." cor={estado.alerta} icone="information-circle-outline" /> : null}
      {primeira?.e_gestor ? (
        <LinhaMenu
          icone="settings-outline"
          titulo="Cobrança e leitura do SAP"
          texto="Cobrança das 15h no grupo da loja, janela, reler o SAP e cobrar agora"
          cor="#6B7280"
          onPress={() => void abrirNoPortal(primeira.caminho_web ?? '/sap/renova/', 'Visão Renova')}
        />
      ) : null}
      <Pilulas
        opcoes={(primeira?.situacoes ?? []).map((s) => ({ valor: s.valor, rotulo: `${s.rotulo} (${s.n})` }))}
        valor={situacao}
        aoMudar={(v) => setSituacao(v as SituacaoSap)}
      />
      <Campo icone="search" placeholder="Cliente, CPF, ordem, NF, IMEI, venda ou nº do chamado" value={texto} onChangeText={setTexto} autoCorrect={false} clearButtonMode="while-editing" />
      {primeira?.meses?.length ? (
        <Pilulas opcoes={[{ valor: undefined as string | undefined, rotulo: 'Todos os meses' }, ...primeira.meses.map((m) => ({ valor: m.valor as string | undefined, rotulo: m.rotulo }))]} valor={mes} aoMudar={setMes} />
      ) : null}
      {primeira?.lojas?.length ? (
        <Pilulas
          opcoes={[
            { valor: undefined as string | undefined, rotulo: 'Todas as lojas' },
            ...primeira.lojas.map((l) => ({ valor: String(l.id) as string | undefined, rotulo: l.nome })),
            ...(primeira.tem_sem_loja ? [{ valor: 'sem' as string | undefined, rotulo: 'Sem loja' }] : []),
          ]}
          valor={loja}
          aoMudar={setLoja}
        />
      ) : null}
    </View>
  );

  return (
    <Tela>
      <BarraDetalhe />
      {consulta.isPending ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Visão Renova" subtitulo="SAP · ZVNB × chamado" />
          <View className="px-5">
            <EsqueletoLista quantos={4} />
          </View>
        </ScrollView>
      ) : consulta.isError && !itens.length ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Visão Renova" subtitulo="SAP · ZVNB × chamado" />
          <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
        </ScrollView>
      ) : (
        <FlatList
          data={itens}
          keyExtractor={(v) => String(v.id)}
          renderItem={({ item, index }) => (
            <Entrada indice={index < 10 ? index : 0}>
              <CartaoVenda v={item} />
            </Entrada>
          )}
          ListHeaderComponent={
            <View style={{ marginHorizontal: -20, paddingBottom: 2 }}>
              <CabecalhoGrande titulo="Visão Renova" subtitulo="SAP · ZVNB × chamado" />
              <View style={{ paddingHorizontal: 20 }}>{cabecalho}</View>
            </View>
          }
          ListFooterComponent={consulta.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          ListEmptyComponent={
            <EstadoVazio
              icone="checkmark-done-outline"
              titulo={situacao === 'sem_chamado' ? 'Nenhuma venda com Renova sem chamado' : situacao === 'concluidas' ? 'Nenhum chamado concluído' : 'Nada neste filtro'}
              texto="Mude o mês, a loja ou a busca."
            />
          }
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
