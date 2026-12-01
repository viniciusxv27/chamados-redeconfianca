import { type Href, router } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { FlatList, RefreshControl, ScrollView, View } from 'react-native';

import { Indicador } from '@/components/modulos/comum';
import { LinhaMenu, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { Aviso, CartaoRenova, irPara, ROXO_RENOVA } from '@/components/modulos/renova/pecas';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BarraDetalhe, CabecalhoGrande, Campo, Entrada, EsqueletoLista, EstadoErro, EstadoVazio, Tela } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { estado } from '@/constants/theme';
import { useInicioRenova } from '@/hooks/modulos/renova';
import { mensagemDoErro } from '@/services/api';
import { abrirNoPortal } from '@/utils/links';

const NOMES_MES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];

/** Os últimos 6 meses para o filtro (a web tem o campo de mês; aqui, pílulas). */
function ultimosMeses() {
  const hoje = new Date();
  const saida: { valor: string | undefined; rotulo: string }[] = [{ valor: undefined, rotulo: 'Todos os meses' }];
  for (let i = 0; i < 6; i++) {
    const d = new Date(hoje.getFullYear(), hoje.getMonth() - i, 1);
    saida.push({ valor: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`, rotulo: `${NOMES_MES[d.getMonth()]}/${String(d.getFullYear()).slice(2)}` });
  }
  return saida;
}

/** Vini Renova: números, atalhos (nova avaliação, tabela, passo a passo, gestão, Visão SAP) e a lista com filtros. */
export default function Renova() {
  const { texto, setTexto, busca } = useBuscaAdiada();
  const [recebimento, setRecebimento] = useState<string | undefined>(undefined);
  const [aprovacao, setAprovacao] = useState<string | undefined>(undefined);
  const [loja, setLoja] = useState<number | undefined>(undefined);
  const [mes, setMes] = useState<string | undefined>(undefined);
  const filtro = useMemo(() => ({ q: busca || undefined, recebimento, aprovacao, loja, mes }), [busca, recebimento, aprovacao, loja, mes]);
  const consulta = useInicioRenova(filtro);
  const primeira = consulta.data?.pages[0];
  const acesso = primeira?.acesso;
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const meses = useMemo(() => ultimosMeses(), []);
  const filtrando = Boolean(busca || recebimento || aprovacao || loja || mes);

  // Quem só tem a Visão Renova do SAP cai direto nela.
  const soSap = acesso ? !acesso.renova && acesso.visao_sap : false;
  useEffect(() => {
    if (soSap) router.replace('/modulo/renova/sap' as Href);
  }, [soSap]);

  const k = primeira?.kpis;
  const cabecalho = (
    <View style={{ gap: 18, paddingBottom: 4 }}>
      {k ? (
        <View className="flex-row flex-wrap gap-4">
          <Indicador rotulo="Avaliações" valor={String(k.total)} detalhe={`${k.no_mes} neste mês`} icone="phone-portrait-outline" cor={ROXO_RENOVA} />
          <Indicador rotulo="Aguardando aprovação" valor={String(k.a_aprovar)} icone="hourglass-outline" cor={estado.alerta} />
          <Indicador rotulo="A caminho" valor={String(k.aguardando)} detalhe="aprovadas, aguardando chegada" icone="airplane-outline" cor={estado.info} />
          <Indicador rotulo="Chegaram" valor={String(k.chegaram)} detalhe={`${k.nao_chegaram} não chegaram`} icone="checkmark-done-outline" cor={estado.sucesso} />
        </View>
      ) : null}
      {acesso?.fazer && primeira?.sem_categoria ? (
        <Aviso texto="A categoria do chamado do Renova não está configurada: ninguém consegue concluir uma avaliação. Avise o SUPERADMIN." />
      ) : null}
      <View className="gap-3">
        {acesso?.fazer ? (
          <LinhaMenu icone="add-circle-outline" titulo="Nova avaliação" texto="Checklist, fotos, valor e contrato com o cliente" cor={ROXO_RENOVA} onPress={() => irPara('/modulo/renova/nova')} />
        ) : null}
        {acesso?.gerente && acesso.a_aprovar_na_loja ? (
          <LinhaMenu
            icone="shield-checkmark-outline"
            titulo="Trocas para você aprovar"
            texto="Avaliações da sua loja esperando o gerente"
            numero={acesso.a_aprovar_na_loja}
            cor={estado.alerta}
            onPress={() => setAprovacao('PENDENTE')}
          />
        ) : null}
        {acesso?.receber && acesso.aguardando_chegada ? (
          <LinhaMenu icone="cube-outline" titulo="Aparelhos a caminho" texto="Aprovados, esperando você marcar a chegada" numero={acesso.aguardando_chegada} cor={estado.info} onPress={() => setRecebimento('AGUARDANDO')} />
        ) : null}
        <LinhaMenu icone="pricetags-outline" titulo="Tabela de avaliação" texto="Padrões A, B, C e D e o valor de cada modelo" onPress={() => irPara('/modulo/renova/tabela')} />
        <LinhaMenu icone="list-outline" titulo="Passo a passo" texto="Como avaliar o aparelho" onPress={() => irPara('/modulo/renova/passo-a-passo')} />
        {acesso?.gestao ? <LinhaMenu icone="stats-chart-outline" titulo="Quadro de gestão" texto="Situação, valores e planilha (financeiro)" cor={estado.sucesso} onPress={() => irPara('/modulo/renova/gestao')} /> : null}
        {acesso?.visao_sap ? <LinhaMenu icone="git-compare-outline" titulo="Visão Renova (SAP)" texto="Ordens ZVNB do SAP × chamado de Renova" cor={estado.info} onPress={() => irPara('/modulo/renova/sap')} /> : null}
        {primeira?.caminho_configuracao ? (
          <LinhaMenu
            icone="settings-outline"
            titulo="Configuração"
            texto="Quem faz, financeiro, categoria, descontos, imagens, tabela e contrato"
            cor="#6B7280"
            onPress={() => void abrirNoPortal(primeira.caminho_configuracao as string, 'Configuração do Renova')}
          />
        ) : null}
      </View>
      <Campo icone="search" placeholder="Buscar por código, IMEI, modelo, vendedor ou nº da venda" value={texto} onChangeText={setTexto} returnKeyType="search" autoCorrect={false} clearButtonMode="while-editing" />
      <Pilulas opcoes={[{ valor: undefined, rotulo: 'Toda chegada' }, ...(primeira?.opcoes?.recebimento ?? [])]} valor={recebimento} aoMudar={setRecebimento} />
      <Pilulas opcoes={[{ valor: undefined, rotulo: 'Toda aprovação' }, ...(primeira?.opcoes?.aprovacao ?? [])]} valor={aprovacao} aoMudar={setAprovacao} />
      {primeira?.lojas?.length ? (
        <Pilulas opcoes={[{ valor: undefined as number | undefined, rotulo: 'Todas as lojas' }, ...primeira.lojas.map((l) => ({ valor: l.id as number | undefined, rotulo: l.nome }))]} valor={loja} aoMudar={setLoja} />
      ) : null}
      <Pilulas opcoes={meses} valor={mes} aoMudar={setMes} />
    </View>
  );

  return (
    <Tela>
      <BarraDetalhe />
      {consulta.isPending ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Vini Renova" subtitulo="Aparelho usado na troca" />
          <View className="px-5">
            <EsqueletoLista quantos={4} />
          </View>
        </ScrollView>
      ) : consulta.isError && !itens.length ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo="Vini Renova" subtitulo="Aparelho usado na troca" />
          <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
        </ScrollView>
      ) : (
        <FlatList
          data={itens}
          keyExtractor={(r) => String(r.id)}
          renderItem={({ item, index }) => (
            <Entrada indice={index < 10 ? index : 0}>
              <CartaoRenova r={item} />
            </Entrada>
          )}
          ListHeaderComponent={
            <View style={{ marginHorizontal: -20, paddingBottom: 2 }}>
              <CabecalhoGrande titulo="Vini Renova" subtitulo="Aparelho usado na troca" />
              <View style={{ paddingHorizontal: 20 }}>{cabecalho}</View>
            </View>
          }
          ListFooterComponent={consulta.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          ListEmptyComponent={
            <EstadoVazio
              icone="phone-portrait-outline"
              titulo={filtrando ? 'Nenhuma avaliação neste filtro' : 'Nenhuma avaliação ainda'}
              texto={filtrando ? 'Tente outra busca ou filtro.' : acesso?.fazer ? 'Toque em "Nova avaliação" para começar.' : 'As avaliações que você pode ver aparecem aqui.'}
            />
          }
          contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 48, gap: 12 }}
          onEndReachedThreshold={0.4}
          onEndReached={() => consulta.hasNextPage && !consulta.isFetchingNextPage && consulta.fetchNextPage()}
          refreshControl={
            <RefreshControl refreshing={consulta.isRefetching && !consulta.isFetchingNextPage} onRefresh={() => void consulta.refetch()} tintColor={ROXO_RENOVA} colors={[ROXO_RENOVA]} />
          }
          keyboardDismissMode="on-drag"
          keyboardShouldPersistTaps="handled"
        />
      )}
    </Tela>
  );
}
