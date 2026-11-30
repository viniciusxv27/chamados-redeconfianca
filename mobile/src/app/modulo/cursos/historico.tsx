import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { FlatList, RefreshControl, View } from 'react-native';

import { abrirArquivo, Indicador } from '@/components/modulos/comum';
import { COR_SITUACAO, dataCurta } from '@/components/modulos/cursos/pecas';
import { Pilulas } from '@/components/modulos/mercadinho/formulario';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, Cartao, EsqueletoLista, EstadoErro, EstadoVazio, Segmentado, Selo, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { estado, marca } from '@/constants/theme';
import { useHistoricoCursos } from '@/hooks/modulos/cursos';
import { mensagemDoErro } from '@/services/api';
import type { Historico } from '@/services/modulos/cursos';

type Linha = NonNullable<Historico['linhas']>[number];
type Item = NonNullable<Historico['itens']>[number];

/** Cursos encerrados (cursos/historico.html): o gestor vê todos com os números; o colaborador, os dele. */
export default function HistoricoCursos() {
  const [ver, setVer] = useState<'meu' | 'todos'>('todos');
  const [tipo, setTipo] = useState('');
  const { texto, setTexto, busca } = useBuscaAdiada();
  const consulta = useHistoricoCursos({ ver, q: busca, tipo });
  const primeira = consulta.data?.pages[0];
  const modo = primeira?.modo ?? ver;
  const linhas = useMemo(() => consulta.data?.pages.flatMap((p) => p.linhas ?? []) ?? [], [consulta.data]);
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.itens ?? []) ?? [], [consulta.data]);

  const topo = (
    <View style={{ gap: 14, paddingBottom: 6 }}>
      {primeira?.gestor ? (
        <Segmentado
          opcoes={[
            { valor: 'todos', rotulo: 'Todos os cursos' },
            { valor: 'meu', rotulo: 'Os meus' },
          ]}
          valor={ver}
          aoMudar={setVer}
        />
      ) : null}
      <Campo icone="search" placeholder="Buscar curso" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" />
      <Pilulas opcoes={[{ valor: '', rotulo: 'Todos os tipos' }, ...(primeira?.tipos ?? [])]} valor={tipo} aoMudar={setTipo} />
      {modo === 'meu' && primeira?.meu ? (
        <View className="flex-row flex-wrap gap-4">
          <Indicador rotulo="Concluídos (aprovados)" valor={`${primeira.meu.conclusao}%`} detalhe={`${primeira.meu.aprovados} de ${primeira.meu.total}`} icone="ribbon-outline" cor={estado.sucesso} />
          <Indicador rotulo="Ficaram faltando" valor={String(primeira.meu.faltou)} detalhe={`${primeira.meu.no_prazo} no prazo`} icone="alert-circle-outline" cor={estado.alerta} />
        </View>
      ) : null}
    </View>
  );

  const dados: (Linha | Item)[] = modo === 'meu' ? linhas : itens;

  return (
    <Tela>
      <BarraDetalhe />
      {consulta.isPending ? (
        <View className="px-5">
          <CabecalhoGrande titulo="Cursos encerrados" />
          <EsqueletoLista quantos={4} />
        </View>
      ) : consulta.isError && !dados.length ? (
        <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
      ) : (
        <FlatList
          data={dados}
          keyExtractor={(x) => String(x.curso.id)}
          ListHeaderComponent={
            <View style={{ marginHorizontal: -20 }}>
              <CabecalhoGrande titulo="Cursos encerrados" subtitulo={modo === 'meu' ? 'Como você foi em cada curso' : 'Números de cada curso'} />
              <View style={{ paddingHorizontal: 20 }}>{topo}</View>
            </View>
          }
          renderItem={({ item }) => ('resumo' in item ? <CartaoItem item={item} /> : <CartaoLinha linha={item} />)}
          ListEmptyComponent={<EstadoVazio icone="time-outline" titulo="Nenhum curso encerrado" texto={busca || tipo ? 'Nada com esses filtros.' : undefined} />}
          ListFooterComponent={consulta.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 48, gap: 12 }}
          onEndReachedThreshold={0.4}
          onEndReached={() => consulta.hasNextPage && !consulta.isFetchingNextPage && consulta.fetchNextPage()}
          refreshControl={<RefreshControl refreshing={consulta.isRefetching && !consulta.isFetchingNextPage} onRefresh={() => void consulta.refetch()} tintColor={marca[500]} colors={[marca[500]]} />}
          keyboardDismissMode="on-drag"
        />
      )}
    </Tela>
  );
}

function CartaoItem({ item: { curso: c, resumo: r } }: { item: Item }) {
  return (
    <Cartao onPress={() => router.push({ pathname: '/modulo/cursos/analitico', params: { id: String(c.id) } } as unknown as Href)} acessibilidade={`Analítico de ${c.titulo}`} style={{ padding: 16, gap: 8 }}>
      <Texto variante="rotulo" tom="fraco">
        {`${c.tipo_nome} · prazo ${dataCurta(c.prazo ?? '')}`}
      </Texto>
      <Texto variante="corpoForte">{c.titulo}</Texto>
      <Texto variante="legenda" tom="suave">
        {`Conclusão ${r.conclusao}% · adesão ${r.adesao}% · pontualidade ${r.pontualidade}%`}
      </Texto>
      <Texto variante="legenda" tom="fraco">
        {`${r.total} pessoa(s) · ${r.aprovados} aprovado(s) · ${r.conferir} em conferência · ${r.nao_fez + r.recusados} faltaram`}
      </Texto>
    </Cartao>
  );
}

function CartaoLinha({ linha: l }: { linha: Linha }) {
  const cor = COR_SITUACAO[l.situacao];
  return (
    <Cartao style={{ padding: 16, gap: 8, borderLeftWidth: 4, borderLeftColor: cor }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="rotulo" tom="fraco" className="flex-1" numberOfLines={1}>
          {`${l.curso.tipo_nome} · prazo ${dataCurta(l.curso.prazo ?? '')}`}
        </Texto>
        <Selo texto={l.situacao_nome} cor={cor} />
      </View>
      <Texto variante="corpoForte">{l.curso.titulo}</Texto>
      <Texto variante="legenda" tom="suave">
        {[l.no_prazo === true ? 'No prazo' : l.no_prazo === false ? 'Depois do prazo' : null, l.tentativas > 1 ? `${l.tentativas} envios` : null].filter(Boolean).join(' · ') || 'Sem comprovante'}
      </Texto>
      {l.envio?.url ? <Botao titulo="Ver comprovante" icone="document-attach-outline" tamanho="sm" variante="secundario" onPress={() => void abrirArquivo(l.envio!.url!)} /> : null}
    </Cartao>
  );
}
