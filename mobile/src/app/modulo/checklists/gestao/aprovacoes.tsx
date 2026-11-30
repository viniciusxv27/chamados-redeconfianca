import { useMemo, useState } from 'react';
import { FlatList, RefreshControl, View } from 'react-native';

import { confirmar, FiltroLista, PedirTexto, Pilulas, Resultado } from '@/components/modulos/checklists/gestao';
import { CartaoExecucao } from '@/components/modulos/checklists/pecas';
import { BarraDetalhe, Botao, CabecalhoGrande, EsqueletoLista, EstadoErro, EstadoVazio, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { marca } from '@/constants/theme';
import { useAcaoGestao, useAprovacoes } from '@/hooks/modulos/checklists';
import { mensagemDoErro } from '@/services/api';
import { checklists, type ExecucaoResumo } from '@/services/modulos/checklists';

const STATUS = [
  { valor: 'awaiting_approval', rotulo: 'Aguardando' },
  { valor: 'completed', rotulo: 'Aprovados' },
  { valor: 'in_progress', rotulo: 'Em andamento' },
  { valor: 'pending', rotulo: 'Pendentes' },
  { valor: 'overdue', rotulo: 'Atrasados' },
];

/** Fila de aprovação (admin_approvals da web): aprovar e devolver um a um ou todos de uma vez. */
export default function Aprovacoes() {
  const [status, setStatus] = useState('awaiting_approval');
  const [setor, setSetor] = useState<number | null>(null);
  const [modelo, setModelo] = useState<number | null>(null);
  const [reprovar, setReprovar] = useState<ExecucaoResumo | 'todos' | null>(null);
  const filtros = useMemo(() => ({ status, setor, modelo }), [status, setor, modelo]);
  const { data, isPending, isError, error, refetch, isRefetching, fetchNextPage, hasNextPage, isFetchingNextPage } = useAprovacoes(filtros);
  const itens = useMemo(() => data?.pages.flatMap((p) => p.resultados) ?? [], [data]);
  const primeira = data?.pages[0];
  const aprovar = useAcaoGestao((id: number) => checklists.aprovarExecucao(id));
  const devolver = useAcaoGestao(({ id, motivo }: { id: number; motivo: string }) => checklists.reprovarExecucao(id, motivo));
  const todos = useAcaoGestao(() => checklists.aprovarTodos());
  const devolverTodos = useAcaoGestao((motivo: string) => checklists.reprovarTodos(motivo));
  const ultima = [aprovar, devolver, todos, devolverTodos].find((m) => m.isSuccess || m.isError);

  return (
    <Tela>
      <BarraDetalhe titulo="Aprovações" />
      <FlatList<ExecucaoResumo>
        data={isPending || (isError && !itens.length) ? [] : itens}
        keyExtractor={(e) => String(e.id)}
        ListHeaderComponent={
          <View className="gap-3 px-5 pb-3">
            <CabecalhoGrande
              titulo="Aprovações"
              subtitulo={primeira?.totais ? `${primeira.totais.aguardando} aguardando · ${primeira.totais.aprovados_hoje} aprovados hoje` : undefined}
            />
            <Pilulas opcoes={STATUS} valor={status} aoEscolher={setStatus} />
            <View className="flex-row gap-3">
              <View className="flex-1">
                <FiltroLista rotulo="Setor" itens={primeira?.setores} valor={setor} aoEscolher={setSetor} />
              </View>
              <View className="flex-1">
                <FiltroLista rotulo="Checklist" itens={primeira?.modelos} valor={modelo} aoEscolher={setModelo} />
              </View>
            </View>
            {status === 'awaiting_approval' && primeira?.totais?.aguardando ? (
              <View className="flex-row gap-3">
                <View className="flex-1">
                  <Botao
                    titulo="Aprovar todos"
                    icone="checkmark-done"
                    tamanho="sm"
                    carregando={todos.isPending}
                    onPress={() =>
                      confirmar('Aprovar todos?', `Aprova os ${primeira.totais?.aguardando} checklists aguardando dos seus setores (não só os filtrados), como no portal.`, 'Aprovar todos', () =>
                        todos.mutate(undefined),
                      )
                    }
                  />
                </View>
                <View className="flex-1">
                  <Botao titulo="Devolver todos" icone="arrow-undo" tamanho="sm" variante="secundario" onPress={() => setReprovar('todos')} />
                </View>
              </View>
            ) : null}
            {ultima?.isSuccess && ultima.data ? <Resultado texto={ultima.data.mensagem} /> : null}
            {ultima?.isError ? <Resultado texto={mensagemDoErro(ultima.error)} erro /> : null}
            {isPending ? <EsqueletoLista quantos={4} /> : isError && !itens.length ? <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} /> : null}
          </View>
        }
        renderItem={({ item }) => (
          <View className="gap-2 px-5">
            <CartaoExecucao e={item} />
            {item.responsavel ? (
              <Texto variante="legenda" tom="suave">
                {item.responsavel.nome}
              </Texto>
            ) : null}
            {item.status === 'awaiting_approval' ? (
              <View className="flex-row gap-3">
                <View className="flex-1">
                  <Botao titulo="Aprovar" icone="checkmark" tamanho="sm" carregando={aprovar.isPending && aprovar.variables === item.id} onPress={() => aprovar.mutate(item.id)} />
                </View>
                <View className="flex-1">
                  <Botao titulo="Devolver" icone="arrow-undo" tamanho="sm" variante="secundario" onPress={() => setReprovar(item)} />
                </View>
              </View>
            ) : null}
          </View>
        )}
        ListEmptyComponent={!isPending && !isError ? <EstadoVazio icone="shield-checkmark-outline" titulo="Nada aqui" texto="Nenhum checklist com esse filtro." /> : undefined}
        ListFooterComponent={isFetchingNextPage ? <EsqueletoRodape /> : undefined}
        contentContainerStyle={{ paddingBottom: 40, gap: 16 }}
        onEndReachedThreshold={0.4}
        onEndReached={() => hasNextPage && !isFetchingNextPage && fetchNextPage()}
        refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={() => void refetch()} tintColor={marca[500]} colors={[marca[500]]} />}
      />
      <PedirTexto
        aberto={reprovar !== null}
        titulo={reprovar === 'todos' ? 'Devolver todos para correção' : 'Devolver para correção'}
        texto={reprovar === 'todos' ? 'Todos os aguardando dos seus setores voltam para a pessoa corrigir.' : reprovar ? `${reprovar.checklist} volta para quem fez corrigir. O motivo aparece na primeira tarefa.` : undefined}
        botao="Devolver"
        carregando={devolver.isPending || devolverTodos.isPending}
        aoFechar={() => setReprovar(null)}
        aoConfirmar={(motivo) => {
          const alvo = reprovar;
          setReprovar(null);
          if (alvo === 'todos') devolverTodos.mutate(motivo);
          else if (alvo) devolver.mutate({ id: alvo.id, motivo });
        }}
      />
    </Tela>
  );
}
