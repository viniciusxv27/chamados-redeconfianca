import { useMemo, useState } from 'react';
import { FlatList, RefreshControl, View } from 'react-native';

import { CampoData, confirmar, dataBr, FiltroLista, Marcador, Pilulas, Resultado } from '@/components/modulos/checklists/gestao';
import { CartaoExecucao } from '@/components/modulos/checklists/pecas';
import { BarraDetalhe, Botao, CabecalhoGrande, EsqueletoLista, EstadoErro, EstadoVazio, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { marca } from '@/constants/theme';
import { useAcaoGestao, useExecucoesAdmin } from '@/hooks/modulos/checklists';
import { mensagemDoErro } from '@/services/api';
import { checklists, type ExecucaoResumo, type FiltrosExecucoes } from '@/services/modulos/checklists';

const STATUS = [
  { valor: '', rotulo: 'Todos' },
  { valor: 'pending', rotulo: 'Pendentes' },
  { valor: 'in_progress', rotulo: 'Em andamento' },
  { valor: 'awaiting_approval', rotulo: 'Aguardando' },
  { valor: 'completed', rotulo: 'Concluídos' },
  { valor: 'overdue', rotulo: 'Atrasados' },
];
const PERIODOS = [
  { valor: '', rotulo: 'Os dois turnos' },
  { valor: 'morning', rotulo: 'Manhã' },
  { valor: 'afternoon', rotulo: 'Tarde' },
];

/** Controle de execuções (admin_executions da web): filtrar, excluir as marcadas, as duplicadas ou todas do filtro. */
export default function ExecucoesAdmin() {
  const [modelo, setModelo] = useState<number | null>(null);
  const [setor, setSetor] = useState<number | null>(null);
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [status, setStatus] = useState('');
  const [periodo, setPeriodo] = useState('');
  const [de, setDe] = useState('');
  const [ate, setAte] = useState('');
  const [marcadas, setMarcadas] = useState<Set<number>>(new Set());
  const filtros: FiltrosExecucoes = useMemo(() => ({ modelo, setor, pessoa, status, periodo, de, ate }), [modelo, setor, pessoa, status, periodo, de, ate]);
  const { data, isPending, isError, error, refetch, isRefetching, fetchNextPage, hasNextPage, isFetchingNextPage } = useExecucoesAdmin(filtros);
  const itens = useMemo(() => data?.pages.flatMap((p) => p.resultados) ?? [], [data]);
  const primeira = data?.pages[0];
  const total = primeira?.total ?? 0;
  const excluir = useAcaoGestao((ids: number[]) => checklists.excluirExecucoes(ids));
  const duplicadas = useAcaoGestao((f: FiltrosExecucoes) => checklists.excluirDuplicadas(f));
  const filtradas = useAcaoGestao(({ f, n }: { f: FiltrosExecucoes; n: number }) => checklists.excluirFiltradas(f, n));
  const ultima = [excluir, duplicadas, filtradas].find((m) => m.isSuccess || m.isError);

  function alternar(id: number) {
    setMarcadas((atual) => {
      const novo = new Set(atual);
      if (novo.has(id)) novo.delete(id);
      else novo.add(id);
      return novo;
    });
  }

  const periodoTexto = primeira ? `${dataBr(primeira.de)} a ${dataBr(primeira.ate)}` : '';

  return (
    <Tela>
      <BarraDetalhe titulo="Execuções" />
      <FlatList<ExecucaoResumo>
        data={isPending || (isError && !itens.length) ? [] : itens}
        keyExtractor={(e) => String(e.id)}
        ListHeaderComponent={
          <View className="gap-3 px-5 pb-3">
            <CabecalhoGrande titulo="Controle de execuções" subtitulo={primeira ? `${total} no filtro · ${periodoTexto}` : undefined} />
            <View className="flex-row gap-3">
              <View className="flex-1">
                <CampoData rotulo="De" iso={de} aoMudar={setDe} />
              </View>
              <View className="flex-1">
                <CampoData rotulo="Até" iso={ate} aoMudar={setAte} />
              </View>
            </View>
            <Texto variante="legenda" tom="fraco">
              Sem datas: últimos 30 dias (como no portal).
            </Texto>
            <FiltroLista rotulo="Checklist" itens={primeira?.modelos} valor={modelo} aoEscolher={setModelo} />
            <View className="flex-row gap-3">
              <View className="flex-1">
                <FiltroLista rotulo="Setor" itens={primeira?.setores} valor={setor} aoEscolher={setSetor} />
              </View>
              <View className="flex-1">
                <FiltroLista rotulo="Pessoa" itens={primeira?.pessoas} valor={pessoa} aoEscolher={setPessoa} />
              </View>
            </View>
            <Pilulas opcoes={STATUS} valor={status} aoEscolher={setStatus} />
            <Pilulas opcoes={PERIODOS} valor={periodo} aoEscolher={setPeriodo} />
            {primeira?.totais ? (
              <Texto variante="legenda" tom="suave">
                {`${primeira.totais.pending} pendentes · ${primeira.totais.in_progress} em andamento · ${primeira.totais.awaiting_approval} aguardando · ${primeira.totais.completed} concluídos · ${primeira.totais.overdue} atrasados`}
              </Texto>
            ) : null}
            <View className="gap-2">
              {marcadas.size ? (
                <Botao
                  titulo={`Excluir ${marcadas.size} marcada${marcadas.size > 1 ? 's' : ''}`}
                  icone="trash-outline"
                  variante="perigo"
                  tamanho="sm"
                  carregando={excluir.isPending}
                  onPress={() =>
                    confirmar('Excluir execuções?', `${marcadas.size} execução(ões) e as respostas e evidências delas somem. Não tem volta.`, 'Excluir', () =>
                      excluir.mutate([...marcadas], { onSuccess: () => setMarcadas(new Set()) }),
                      true,
                    )
                  }
                />
              ) : null}
              <View className="flex-row gap-3">
                <View className="flex-1">
                  <Botao
                    titulo="Remover duplicadas"
                    icone="copy-outline"
                    variante="secundario"
                    tamanho="sm"
                    carregando={duplicadas.isPending}
                    onPress={() =>
                      confirmar('Remover duplicadas?', `No filtro atual (${periodoTexto}), de cada checklist repetido para a mesma pessoa, dia e turno fica só o mais novo. Não tem volta.`, 'Remover', () =>
                        duplicadas.mutate(filtros),
                        true,
                      )
                    }
                  />
                </View>
                <View className="flex-1">
                  <Botao
                    titulo={`Excluir as ${total}`}
                    icone="trash-bin-outline"
                    variante="secundario"
                    tamanho="sm"
                    desativado={!total}
                    carregando={filtradas.isPending}
                    onPress={() =>
                      confirmar('Excluir TODAS do filtro?', `${total} execução(ões) de ${periodoTexto} somem com respostas e evidências. Não tem volta.`, `Excluir ${total}`, () =>
                        filtradas.mutate({ f: filtros, n: total }),
                        true,
                      )
                    }
                  />
                </View>
              </View>
            </View>
            {ultima?.isSuccess && ultima.data ? <Resultado texto={ultima.data.mensagem} /> : null}
            {ultima?.isError ? <Resultado texto={mensagemDoErro(ultima.error)} erro /> : null}
            {isPending ? <EsqueletoLista quantos={4} /> : isError && !itens.length ? <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} /> : null}
          </View>
        }
        renderItem={({ item }) => (
          <View className="flex-row items-center gap-3 px-5">
            <Marcador marcado={marcadas.has(item.id)} aoMudar={() => alternar(item.id)} rotulo={`Marcar ${item.checklist}`} />
            <View className="flex-1 gap-1">
              <CartaoExecucao e={item} />
              {item.responsavel ? (
                <Texto variante="legenda" tom="suave" numberOfLines={1}>
                  {item.responsavel.nome}
                </Texto>
              ) : null}
            </View>
          </View>
        )}
        ListEmptyComponent={!isPending && !isError ? <EstadoVazio icone="file-tray-outline" titulo="Nada no filtro" texto="Mude as datas ou os filtros." /> : undefined}
        ListFooterComponent={isFetchingNextPage ? <EsqueletoRodape /> : undefined}
        contentContainerStyle={{ paddingBottom: 40, gap: 12 }}
        onEndReachedThreshold={0.4}
        onEndReached={() => hasNextPage && !isFetchingNextPage && fetchNextPage()}
        refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={() => void refetch()} tintColor={marca[500]} colors={[marca[500]]} />}
      />
    </Tela>
  );
}
