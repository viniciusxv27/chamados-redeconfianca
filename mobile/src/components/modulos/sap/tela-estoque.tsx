/** O estoque do SAP (a /sap/estoque/ da web) e, com `lp`, o Estoque LP: loja, busca, abas, filtros e a lista. */
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, FlatList, RefreshControl, ScrollView, View } from 'react-native';

import { compartilharPlanilha, Folha, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Campo, Cartao, Chip, EsqueletoLista, EsqueletoPainel, EsqueletoRodape, EstadoErro, EstadoVazio, Pressionavel, Tela, Texto } from '@/components/ui';
import { useAberturaEstoque, useExportarEstoque, useListaEstoque, useSugestoesSap } from '@/hooks/modulos/sap';
import { mensagemDoErro } from '@/services/api';
import type { AbaEstoque, FiltroEstoque } from '@/services/modulos/sap';
import { numero } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

import { CartaoDoEstoque, CartaoUnidade, chaveDoItem, irParaVouchers } from './itens-estoque';
import { Panorama } from './panorama';
import { AZUL_SAP, SeletorTexto, textoDaRota } from './pecas';

const ABAS: AbaEstoque[] = ['inicio', 'disponivel', 'simples', 'transito', 'reposicao', 'detalhado', 'produtos'];
type Params = Partial<Record<keyof FiltroEstoque, string>>;

export function TelaEstoque({ lp = false }: { lp?: boolean }) {
  const p = useLocalSearchParams<Params>();
  const [f, setF] = useState<FiltroEstoque>(() => {
    const filtro: FiltroEstoque = { aba: 'inicio' };
    for (const k of ['loja', 'categoria', 'situacao', 'deposito', 'idade', 'fabricante', 'ordem'] as const) filtro[k] = textoDaRota(p[k]);
    const aba = textoDaRota(p.aba) as AbaEstoque | undefined;
    const filtrou = textoDaRota(p.q) || textoDaRota(p.serial) || filtro.categoria;
    filtro.aba = aba && ABAS.includes(aba) && !(aba === 'inicio' && filtrou) ? aba : filtrou ? 'disponivel' : 'inicio';
    return filtro;
  });
  const produto = useBuscaAdiada(textoDaRota(p.q) ?? '');
  const unidade = useBuscaAdiada(textoDaRota(p.serial) ?? '');
  const [filtrosAbertos, setFiltrosAbertos] = useState(false);
  const [digitando, setDigitando] = useState(false);
  const exportar = useExportarEstoque();

  // Buscar no Panorama mostra onde tem (a mesma regra da web).
  const buscando = !!(produto.busca || unidade.busca);
  const aba: AbaEstoque = f.aba === 'inicio' && buscando ? 'disponivel' : f.aba;
  const filtro = useMemo<FiltroEstoque>(() => {
    // Só vai o filtro da aba: situação da reposição não recorta o detalhado, e vice-versa.
    const t: FiltroEstoque = { aba, loja: f.loja, q: produto.busca || undefined, serial: unidade.busca || undefined, categoria: f.categoria };
    if (aba === 'reposicao') t.situacao = f.situacao;
    if (aba === 'detalhado') Object.assign(t, { deposito: f.deposito, idade: f.idade });
    if (aba === 'produtos') t.fabricante = f.fabricante;
    if (aba === 'disponivel' || aba === 'transito') t.ordem = f.ordem;
    return t;
  }, [aba, f, produto.busca, unidade.busca]);

  const abertura = useAberturaEstoque(lp, f.loja);
  const lista = useListaEstoque(lp, filtro);
  const ultimo = produto.busca.split(/[;,]/).pop()?.trim() ?? '';
  const sugestoes = useSugestoesSap(lp, digitando ? ultimo : '', f.categoria);

  const d = abertura.data;
  const primeira = lista.data?.pages[0];
  const itens = useMemo(() => (aba === 'inicio' ? [] : (lista.data?.pages.flatMap((x) => x.resultados) ?? [])), [aba, lista.data]);
  const mudar = (parte: Partial<FiltroEstoque>) => setF((x) => ({ ...x, ...parte }));
  const loja = d?.loja ?? null;
  const naTela = aba === 'inicio' ? abertura : lista;
  const ligados = [f.categoria, unidade.busca, aba === 'produtos' && f.fabricante, aba === 'detalhado' && f.deposito].filter(Boolean).length;

  const baixar = (tipo: 'detalhado' | 'reposicao') =>
    exportar.mutate({ tipo, filtro: { ...filtro, loja: loja ?? 'todas' } }, { onSuccess: (r) => void compartilharPlanilha(r.url, r.nome), onError: (e) => Alert.alert('Não deu para baixar', mensagemDoErro(e)) });

  function escolherSugestao(nome: string) {
    // Troca só o último produto digitado: "iphone 15; gal" → "iphone 15; Galaxy A55".
    const partes = produto.texto.split(/[;,]/).slice(0, -1);
    produto.setTexto([...partes.map((x) => x.trim()), nome].join('; '));
    setDigitando(false);
  }

  const cabecalho = (
    <View style={{ marginHorizontal: -20 }}>
      <CabecalhoGrande titulo={lp ? 'Estoque LP' : 'Estoque'} subtitulo={d?.quando_mb52 ? `SAP · carga de ${dataHora(d.quando_mb52)}` : 'SAP'} />
      <View style={{ paddingHorizontal: 20, gap: 14 }}>
        <SeletorTexto
          rotulo="Loja"
          todos="Todas as lojas (rede)"
          opcoes={(d?.lojas ?? []).map((l) => ({ valor: l.centro, rotulo: `${l.nome}${l.centro === d?.minha_loja ? ' · minha' : ''}`, detalhe: [l.cidade, l.uf].filter(Boolean).join('/') }))}
          valor={loja ?? undefined}
          aoMudar={(v) => mudar({ loja: v ?? 'todas' })}
        />
        {d?.vizinhas.length ? (
          <View style={{ gap: 6 }}>
            <Texto variante="legenda" tom="fraco">
              Mais perto
            </Texto>
            <Pilulas opcoes={d.vizinhas.map((v) => ({ valor: v.centro, rotulo: `${v.nome} · ${v.km ?? '—'} km` }))} valor={loja ?? ''} aoMudar={(v) => mudar({ loja: v })} />
          </View>
        ) : null}
        <View className="flex-row items-center gap-3">
          <View className="flex-1">
            <Campo
              icone="search"
              placeholder="Produto, cor ou material (vários: ;)"
              value={produto.texto}
              onChangeText={(t) => {
                produto.setTexto(t);
                setDigitando(true);
              }}
              onSubmitEditing={() => setDigitando(false)}
              returnKeyType="search"
              autoCorrect={false}
              clearButtonMode="while-editing"
            />
          </View>
          <BotaoIcone icone="options-outline" rotulo="Filtros" cor={ligados ? AZUL_SAP : undefined} onPress={() => setFiltrosAbertos(true)} />
        </View>
        {digitando && sugestoes.data?.length ? (
          <Cartao style={{ paddingHorizontal: 14, paddingVertical: 4 }}>
            {sugestoes.data.slice(0, 6).map((s) => (
              <Pressionavel key={s.nome} onPress={() => escolherSugestao(s.nome)} escala={0.99} style={{ paddingVertical: 10 }}>
                <Texto variante="legenda">{s.nome}</Texto>
                <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                  {[`${s.livre} livre(s)`, s.categoria, s.cores.join(', ')].filter(Boolean).join(' · ')}
                </Texto>
              </Pressionavel>
            ))}
          </Cartao>
        ) : null}
        {f.categoria || unidade.busca ? (
          <View className="flex-row flex-wrap gap-2">
            {f.categoria ? <Chip rotulo={`${f.categoria}  ✕`} ativo onPress={() => mudar({ categoria: undefined })} /> : null}
            {unidade.busca ? <Chip rotulo={`Serial ${unidade.busca}  ✕`} ativo onPress={() => unidade.setTexto('')} /> : null}
          </View>
        ) : null}
        <Pilulas
          opcoes={(d?.abas ?? [{ valor: 'inicio' as AbaEstoque, rotulo: 'Panorama' }]).map((a) => ({ valor: a.valor, rotulo: a.rotulo }))}
          valor={aba}
          aoMudar={(v) => {
            if (v === 'inicio') {
              produto.setTexto('');
              unidade.setTexto('');
              mudar({ aba: v, categoria: undefined });
            } else mudar({ aba: v });
          }}
        />

        {aba === 'inicio' && d ? (
          <Panorama
            d={d}
            baixando={exportar.isPending}
            aoBaixarPedido={() => baixar('reposicao')}
            aoTrocarLoja={(centro) => mudar({ loja: centro })}
            aoIr={(parte) => setF((x) => ({ ...x, situacao: undefined, deposito: undefined, idade: undefined, ...parte }))}
          />
        ) : null}

        {aba === 'reposicao' && primeira?.situacoes ? <Pilulas opcoes={primeira.situacoes.map((s) => ({ valor: s.valor, rotulo: `${s.rotulo} (${s.n})` }))} valor={f.situacao ?? ''} aoMudar={(v) => mudar({ situacao: v || undefined })} /> : null}
        {aba === 'detalhado' && d ? <Pilulas opcoes={[{ valor: '', rotulo: 'Qualquer tempo' }, ...d.idades]} valor={f.idade ?? ''} aoMudar={(v) => mudar({ idade: v || undefined })} /> : null}
        {aba === 'disponivel' || aba === 'transito' ? (
          <View className="flex-row gap-2">
            <Chip rotulo="Por nome" ativo={f.ordem !== 'rede'} onPress={() => mudar({ ordem: undefined })} />
            <Chip rotulo="Mais na rede" ativo={f.ordem === 'rede'} onPress={() => mudar({ ordem: 'rede' })} />
          </View>
        ) : null}
        {aba !== 'inicio' && primeira ? (
          <View className="flex-row items-center gap-3">
            <Texto variante="legenda" tom="suave" className="flex-1">
              {[
                `${numero(primeira.total)} ${aba === 'detalhado' ? 'unidade(s)' : 'linha(s)'}`,
                primeira.total_unidades != null ? `${numero(primeira.total_unidades)} unidade(s)` : null,
                primeira.sugestao != null ? `pedir ${numero(primeira.sugestao)}` : null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </Texto>
            {aba === 'detalhado' ? <Botao titulo="CSV" icone="download-outline" variante="secundario" tamanho="sm" larguraTotal={false} carregando={exportar.isPending} onPress={() => baixar('detalhado')} /> : null}
            {aba === 'reposicao' && !d?.sem_vendas ? <Botao titulo="O que pedir" icone="download-outline" variante="secundario" tamanho="sm" larguraTotal={false} carregando={exportar.isPending} onPress={() => baixar('reposicao')} /> : null}
          </View>
        ) : null}
        {aba !== 'inicio' && primeira?.achados ? (
          <View style={{ gap: 10 }}>
            <Texto variante="corpoForte">{`Serial "${unidade.busca}" na rede`}</Texto>
            {primeira.achados.length ? (
              primeira.achados.map((u, i) => <CartaoUnidade key={`${u.serial}-${i}`} u={u} lp={lp} minha={loja} />)
            ) : (
              <Texto variante="legenda" tom="suave">
                Nenhuma unidade com esse serial no estoque do SAP (pode ter sido vendida ou ainda não ter entrado).
              </Texto>
            )}
          </View>
        ) : null}
      </View>
    </View>
  );

  if (abertura.isPending || (abertura.isError && !d)) {
    return (
      <Tela>
        <BarraDetalhe />
        <ScrollView>
          <CabecalhoGrande titulo={lp ? 'Estoque LP' : 'Estoque'} subtitulo="SAP" />
          <View className="px-5">{abertura.isPending ? <EsqueletoPainel /> : <EstadoErro mensagem={mensagemDoErro(abertura.error)} aoTentar={() => void abertura.refetch()} />}</View>
        </ScrollView>
      </Tela>
    );
  }

  return (
    <Tela>
      <BarraDetalhe
        direita={
          lp ? undefined : (
            <View className="flex-row gap-2">
              {/* Quem só tem o Estoque cai direto aqui (não vê a entrada da Visão SAP): o atalho de Todas as vendas mora aqui também. */}
              <BotaoIcone icone="receipt-outline" rotulo="Todas as vendas" onPress={() => router.push('/modulo/sap/vendas' as Href)} />
              <BotaoIcone icone="ticket-outline" rotulo="Histórico dos vouchers Renova" onPress={() => irParaVouchers()} />
            </View>
          )
        }
      />
      <FlatList
        data={itens}
        keyExtractor={(i, n) => chaveDoItem(primeira?.aba ?? aba, i, n)}
        renderItem={({ item }) => <CartaoDoEstoque aba={primeira?.aba ?? aba} item={item} lp={lp} minha={loja} comLoja={!loja} />}
        ListHeaderComponent={cabecalho}
        ListFooterComponent={lista.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
        ListEmptyComponent={
          aba === 'inicio' ? undefined : lista.isPending ? (
            <EsqueletoLista quantos={4} />
          ) : lista.isError ? (
            <EstadoErro mensagem={mensagemDoErro(lista.error)} aoTentar={() => void lista.refetch()} />
          ) : (
            <EstadoVazio
              icone="cube-outline"
              titulo={aba === 'reposicao' ? (d?.sem_vendas ? 'Sem as vendas do Vivo GO agora' : 'Nada para repor com esse filtro') : aba === 'transito' ? 'Nada em trânsito aqui' : 'Nada encontrado'}
              texto="Mude a loja, a categoria ou a busca."
            />
          )
        }
        contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 48, gap: 12 }}
        onEndReachedThreshold={0.5}
        onEndReached={() => aba !== 'inicio' && lista.hasNextPage && !lista.isFetchingNextPage && void lista.fetchNextPage()}
        refreshControl={<RefreshControl refreshing={naTela.isRefetching && !lista.isFetchingNextPage} onRefresh={() => void naTela.refetch()} tintColor={AZUL_SAP} colors={[AZUL_SAP]} />}
        keyboardDismissMode="on-drag"
        keyboardShouldPersistTaps="handled"
      />

      <Folha aberta={filtrosAbertos} titulo="Filtros" aoFechar={() => setFiltrosAbertos(false)}>
        <SeletorTexto rotulo="Categoria" todos="Todas" opcoes={(d?.categorias ?? []).map((c) => ({ valor: c, rotulo: c }))} valor={f.categoria} aoMudar={(categoria) => mudar({ categoria, aba: categoria && aba === 'inicio' ? 'disponivel' : f.aba })} />
        {lp ? null : <Campo rotulo="IMEI / serial" placeholder="Achar uma unidade" value={unidade.texto} onChangeText={unidade.setTexto} autoCorrect={false} autoCapitalize="characters" />}
        {aba === 'detalhado' ? <SeletorTexto rotulo="Depósito" todos="Todos os depósitos" opcoes={d?.depositos ?? []} valor={f.deposito} aoMudar={(deposito) => mudar({ deposito })} /> : null}
        {aba === 'produtos' ? <SeletorTexto rotulo="Fabricante" todos="Todos" opcoes={(d?.fabricantes ?? []).map((x) => ({ valor: x, rotulo: x }))} valor={f.fabricante} aoMudar={(fabricante) => mudar({ fabricante })} /> : null}
        <Botao titulo="Ver o resultado" onPress={() => setFiltrosAbertos(false)} />
        <Botao
          titulo="Limpar"
          variante="fantasma"
          onPress={() => {
            unidade.setTexto('');
            mudar({ categoria: undefined, deposito: undefined, fabricante: undefined, idade: undefined, situacao: undefined });
          }}
        />
      </Folha>
    </Tela>
  );
}
