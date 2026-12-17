import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { RefreshControl, View } from 'react-native';
import Animated, { useAnimatedScrollHandler, useAnimatedStyle, useSharedValue, withSpring } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { CartaoChamado } from '@/components/chamados/cartao-chamado';
import { FiltrosChamados, contarFiltros, type FiltrosExtras } from '@/components/chamados/filtros';
import { CabecalhoGrande, Campo, Chip, Entrada, EsqueletoLista, EstadoErro, EstadoVazio, Icone, type NomeIcone, Pressionavel, Segmentado, Tela, Texto } from '@/components/ui';
import { marca, movimento, raios } from '@/constants/theme';
import { useChamados } from '@/hooks/consultas';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { CartaoContagemChamados, FiltroChamados } from '@/services/portal';
import type { ChamadoResumo, Pagina, Prioridade } from '@/services/tipos';
import { EsqueletoRodape } from '@/components/ui/esqueleto';

const ESCOPOS: { valor: FiltroChamados['escopo']; rotulo: string }[] = [
  { valor: 'todos', rotulo: 'Todos' },
  { valor: 'comigo', rotulo: 'Comigo' },
  { valor: 'meus', rotulo: 'Abertos por mim' },
  { valor: 'setor', rotulo: 'Do meu setor' },
];

export default function Chamados() {
  const insets = useSafeAreaInsets();
  const cores = useCores();
  const [extras, setExtras] = useState<FiltrosExtras>({});
  const [filtrosAbertos, setFiltrosAbertos] = useState(false);
  const params = useLocalSearchParams<{ escopo?: FiltroChamados['escopo'] }>();
  const [situacao, setSituacao] = useState<FiltroChamados['situacao']>('abertos');
  const [status, setStatus] = useState<string | undefined>(undefined);
  const [escopo, setEscopo] = useState<FiltroChamados['escopo']>(params.escopo ?? 'todos');
  const [texto, setTexto] = useState('');
  const [busca, setBusca] = useState('');

  // Os atalhos do Início chegam com ?escopo=… (ajuste durante o render, sem efeito).
  const [escopoDoLink, setEscopoDoLink] = useState(params.escopo);
  if (params.escopo !== escopoDoLink) {
    setEscopoDoLink(params.escopo);
    if (params.escopo) setEscopo(params.escopo);
  }

  // Busca espera a pessoa parar de digitar (350 ms).
  useEffect(() => {
    const t = setTimeout(() => setBusca(texto.trim()), 350);
    return () => clearTimeout(t);
  }, [texto]);

  const filtro = useMemo(() => ({ situacao, escopo, busca: busca || undefined, status, ...extras }), [situacao, escopo, busca, status, extras]);
  const ativos = contarFiltros(extras);
  const { data, isPending, isError, error, refetch, isRefetching, fetchNextPage, hasNextPage, isFetchingNextPage } = useChamados(filtro);
  const itens = useMemo(() => data?.pages.flatMap((p) => p.resultados) ?? [], [data]);
  const total = data?.pages[0]?.total ?? 0;
  const cartoes = (data?.pages[0] as (Pagina<ChamadoResumo> & { cartoes?: CartaoContagemChamados[] }) | undefined)?.cartoes ?? [];

  // Cartão do topo: filtra com um toque (status, prioridade ou atrasados); tocar no ativo volta ao padrão.
  function aoTocarCartao(c: CartaoContagemChamados) {
    if (c.ativo) {
      setStatus(undefined);
      setSituacao('abertos');
      setExtras((x) => ({ ...x, prioridade: undefined, atrasados: undefined }));
      return;
    }
    setStatus(c.filtro.status);
    setSituacao(c.filtro.situacao ?? 'todos');
    setExtras((x) => ({ ...x, prioridade: (c.filtro.prioridade || undefined) as Prioridade | undefined, atrasados: c.filtro.atrasados }));
  }

  // O botão "Novo chamado" vira só o "+" quando a pessoa rola para baixo.
  const recolhido = useSharedValue(0);
  const ultimoY = useSharedValue(0);
  const aoRolar = useAnimatedScrollHandler((e) => {
    const y = e.contentOffset.y;
    recolhido.set(withSpring(y > 80 && y > ultimoY.get() ? 1 : 0, movimento.mola));
    ultimoY.set(y);
  });
  const botao = useAnimatedStyle(() => ({ height: 56, width: 56 + (1 - recolhido.get()) * 128 }));
  const rotulo = useAnimatedStyle(() => ({ opacity: 1 - recolhido.get() * 1.6 }));

  return (
    <Tela topo>
      <CabecalhoGrande titulo="Chamados" subtitulo={isPending ? ' ' : `${total} ${total === 1 ? 'chamado' : 'chamados'}`} />
      <View style={{ gap: 14, paddingHorizontal: 20, paddingBottom: 8 }}>
        <View className="flex-row items-center gap-2">
          <View className="flex-1">
            <Campo icone="search" placeholder="Buscar por título, texto ou #número" value={texto} onChangeText={setTexto} returnKeyType="search" autoCorrect={false} clearButtonMode="while-editing" />
          </View>
          <Pressionavel
            onPress={() => setFiltrosAbertos(true)}
            vibrar
            escala={0.92}
            accessibilityLabel={ativos ? `Filtros (${ativos} ativos)` : 'Filtros'}
            style={{ width: 52, height: 52, borderRadius: raios.md, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: ativos ? marca[500] : cores.borda, backgroundColor: ativos ? `${marca[500]}18` : cores.superficie }}>
            <Icone nome="options-outline" tamanho={22} cor={ativos ? marca[500] : cores.texto2} />
            {ativos ? (
              <View style={{ position: 'absolute', top: 6, right: 6, minWidth: 16, height: 16, borderRadius: 8, backgroundColor: marca[500], alignItems: 'center', justifyContent: 'center', paddingHorizontal: 3 }}>
                <Texto variante="legenda" tom="branco" style={{ fontSize: 10 }}>
                  {String(ativos)}
                </Texto>
              </View>
            ) : null}
          </Pressionavel>
        </View>
        <Segmentado
          opcoes={[
            { valor: 'abertos', rotulo: 'Em aberto' },
            { valor: 'concluidos', rotulo: 'Concluídos' },
            { valor: 'todos', rotulo: 'Todos' },
          ]}
          valor={situacao}
          aoMudar={(v) => {
            setStatus(undefined);
            setSituacao(v);
          }}
        />
        {cartoes.length ? (
          <Animated.ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            {cartoes.map((c) => (
              <Pressionavel
                key={c.rotulo}
                onPress={() => aoTocarCartao(c)}
                vibrar
                escala={0.95}
                accessibilityRole="button"
                accessibilityState={{ selected: c.ativo }}
                accessibilityLabel={`${c.rotulo}: ${c.n}. ${c.ajuda}`}
                style={{ minWidth: 92, paddingHorizontal: 12, paddingVertical: 8, borderRadius: raios.md, borderWidth: 1, borderColor: c.ativo ? marca[500] : cores.borda, backgroundColor: c.ativo ? `${marca[500]}18` : cores.superficie, gap: 2 }}>
                <View className="flex-row items-center gap-1.5">
                  <Icone nome={c.icone as NomeIcone} tamanho={14} cor={c.ativo ? marca[500] : cores.texto3} />
                  <Texto variante="legenda" tom="suave" numberOfLines={1}>
                    {c.rotulo}
                  </Texto>
                </View>
                <Texto variante="corpoForte" style={{ color: c.ativo ? marca[500] : cores.texto }}>
                  {String(c.n)}
                </Texto>
              </Pressionavel>
            ))}
          </Animated.ScrollView>
        ) : null}
        <Animated.ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
          {ESCOPOS.map((e) => (
            <Chip key={e.valor} rotulo={e.rotulo} ativo={escopo === e.valor} onPress={() => setEscopo(e.valor)} />
          ))}
        </Animated.ScrollView>
      </View>

      {isPending ? (
        <View className="px-5 pt-1">
          <EsqueletoLista quantos={4} />
        </View>
      ) : isError && !itens.length ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={refetch} />
      ) : (
        <Animated.FlatList<ChamadoResumo>
          data={itens}
          keyExtractor={(c) => String(c.id)}
          renderItem={({ item, index }) => (
            <Entrada indice={index < 10 ? index : 0}>
              <CartaoChamado chamado={item} />
            </Entrada>
          )}
          onScroll={aoRolar}
          scrollEventThrottle={16}
          contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 8, paddingBottom: 120, gap: 16 }}
          onEndReachedThreshold={0.4}
          onEndReached={() => hasNextPage && !isFetchingNextPage && fetchNextPage()}
          refreshControl={<RefreshControl refreshing={isRefetching && !isFetchingNextPage} onRefresh={() => void refetch()} tintColor={marca[500]} colors={[marca[500]]} />}
          ListFooterComponent={isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          ListEmptyComponent={
            <EstadoVazio
              icone={busca ? 'search-outline' : 'checkmark-done-circle-outline'}
              titulo={busca ? 'Nada encontrado' : situacao === 'abertos' ? 'Tudo em dia por aqui' : 'Nenhum chamado'}
              texto={busca ? `Nenhum chamado com "${busca}".` : 'Quando houver chamados neste filtro, eles aparecem aqui.'}
            />
          }
          keyboardDismissMode="on-drag"
        />
      )}

      <View style={{ position: 'absolute', right: 20, bottom: insets.bottom > 0 ? 16 : 20, height: 56, borderRadius: raios.pilula, overflow: 'hidden', boxShadow: '0px 10px 24px rgba(255,107,53,0.45)' }}>
        <Animated.View style={botao}>
        <Pressionavel
          onPress={() => router.push('/chamado/novo')}
          vibrar
          escala={0.92}
          accessibilityLabel="Abrir novo chamado"
          style={{ flex: 1, backgroundColor: marca[500], flexDirection: 'row', alignItems: 'center', paddingLeft: 16, gap: 8 }}>
          <Icone nome="add" tamanho={24} cor="#fff" />
          <Animated.View style={rotulo}>
            <Texto variante="corpoForte" tom="branco" numberOfLines={1}>
              Novo chamado
            </Texto>
          </Animated.View>
        </Pressionavel>
        </Animated.View>
      </View>
      <FiltrosChamados aberta={filtrosAbertos} aoFechar={() => setFiltrosAbertos(false)} valor={extras} aoAplicar={setExtras} />
    </Tela>
  );
}
