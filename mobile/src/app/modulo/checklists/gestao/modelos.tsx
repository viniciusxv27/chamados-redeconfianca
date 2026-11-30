import { useMemo, useState } from 'react';
import { FlatList, RefreshControl, View } from 'react-native';

import { FiltroLista, ir, Pilulas } from '@/components/modulos/checklists/gestao';
import { COR_CHECKLIST } from '@/components/modulos/checklists/pecas';
import { BarraDetalhe, BotaoIcone, CabecalhoGrande, Campo, Cartao, EsqueletoLista, EstadoErro, EstadoVazio, Icone, Selo, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { estado, marca } from '@/constants/theme';
import { useModelos } from '@/hooks/modulos/checklists';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { ListaModelos } from '@/services/modulos/checklists';

type Item = ListaModelos['resultados'][number];

const SITUACOES = [
  { valor: '', rotulo: 'Todos' },
  { valor: 'ativos', rotulo: 'Ativos' },
  { valor: 'inativos', rotulo: 'Inativos' },
];

/** Modelos de checklist (admin_templates da web). */
export default function Modelos() {
  const cores = useCores();
  const [setor, setSetor] = useState<number | null>(null);
  const [situacao, setSituacao] = useState('');
  const [busca, setBusca] = useState('');
  const [termo, setTermo] = useState('');
  const filtros = useMemo(() => ({ setor, situacao, busca: termo }), [setor, situacao, termo]);
  const { data, isPending, isError, error, refetch, isRefetching, fetchNextPage, hasNextPage, isFetchingNextPage } = useModelos(filtros);
  const itens = useMemo(() => data?.pages.flatMap((p) => p.resultados) ?? [], [data]);
  const primeira = data?.pages[0];

  return (
    <Tela>
      <BarraDetalhe titulo="Modelos" direita={<BotaoIcone icone="add" rotulo="Novo modelo" onPress={() => ir('/modulo/checklists/gestao/modelo')} />} />
      <FlatList<Item>
        data={isPending || (isError && !itens.length) ? [] : itens}
        keyExtractor={(m) => String(m.id)}
        ListHeaderComponent={
          <View className="gap-3 px-5 pb-3">
            <CabecalhoGrande
              titulo="Modelos de checklist"
              subtitulo={primeira?.totais ? `${primeira.totais.ativos} ativos · ${primeira.totais.inativos} inativos` : undefined}
            />
            <Campo icone="search" placeholder="Buscar pelo nome" value={busca} onChangeText={setBusca} onSubmitEditing={() => setTermo(busca)} onBlur={() => setTermo(busca)} returnKeyType="search" />
            <Pilulas opcoes={SITUACOES} valor={situacao} aoEscolher={setSituacao} />
            <FiltroLista rotulo="Setor" itens={primeira?.setores} valor={setor} aoEscolher={setSetor} />
            {isPending ? <EsqueletoLista quantos={4} /> : isError && !itens.length ? <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} /> : null}
          </View>
        }
        renderItem={({ item }) => (
          <View className="px-5">
            <Cartao
              onPress={() => ir('/modulo/checklists/gestao/modelo', { id: String(item.id) })}
              acessibilidade={item.nome}
              style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: `${COR_CHECKLIST}22`, alignItems: 'center', justifyContent: 'center' }}>
                <Icone nome="document-text-outline" tamanho={20} cor={COR_CHECKLIST} />
              </View>
              <View className="flex-1 gap-0.5">
                <Texto variante="corpoForte" numberOfLines={2}>
                  {item.nome}
                </Texto>
                <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                  {[item.setor, `${item.tarefas ?? 0} tarefa${item.tarefas === 1 ? '' : 's'}`].filter(Boolean).join(' · ')}
                </Texto>
              </View>
              {!item.ativo ? <Selo texto="Inativo" cor={estado.perigo} /> : null}
              <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} />
            </Cartao>
          </View>
        )}
        ListEmptyComponent={!isPending && !isError ? <EstadoVazio icone="document-text-outline" titulo="Nenhum modelo" texto="Toque em + para criar o primeiro." /> : undefined}
        ListFooterComponent={isFetchingNextPage ? <EsqueletoRodape /> : undefined}
        contentContainerStyle={{ paddingBottom: 40, gap: 10 }}
        onEndReachedThreshold={0.4}
        onEndReached={() => hasNextPage && !isFetchingNextPage && fetchNextPage()}
        refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={() => void refetch()} tintColor={marca[500]} colors={[marca[500]]} />}
      />
    </Tela>
  );
}
