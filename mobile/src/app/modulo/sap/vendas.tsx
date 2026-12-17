/** Todas as vendas do SAP (a /sap/vendas/ da web): mini dash, busca, filtros e a ZS103 item a item, com o
 * "levou junto" do Projeto Varejo. Gerente e consultor veem só a loja do setor principal (a API garante). */
import { useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { FlatList, RefreshControl, ScrollView, View } from 'react-native';

import { CampoData, dataDoIso, Folha, isoDaData, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { AvisoSap, AZUL_SAP, copiar, dia, SeletorTexto, textoDaRota } from '@/components/modulos/sap/pecas';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, Cartao, EsqueletoLista, EsqueletoRodape, EstadoErro, EstadoVazio, Icone, type NomeIcone, Pressionavel, Selo, Tela, Texto } from '@/components/ui';
import { estado, fontes, raios } from '@/constants/theme';
import { useVendasSap } from '@/hooks/modulos/sap';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { CategoriaVenda, DashVendas, FiltroVendas, JuntoVarejo, LinhaVendaSap, PaginaVendasSap } from '@/services/modulos/sap';
import { numero, reais } from '@/utils/dinheiro';
import { comAlfa, dataHora } from '@/utils/formatar';

const ROXO = '#7C3AED';
const AMARELO = '#D97706';
const VERDE = '#059669';
const COR: Record<CategoriaVenda, string> = { normal: AZUL_SAP, manual: '#0F766E', renova: '#16A34A', varejo: ROXO };
const ICONE: Record<CategoriaVenda, NomeIcone> = { normal: 'cart-outline', manual: 'hand-left-outline', renova: 'sync-outline', varejo: 'star' };

const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

export default function TodasAsVendas() {
  const p = useLocalSearchParams<Record<keyof FiltroVendas, string>>();
  const [filtro, setFiltro] = useState<FiltroVendas>(() => ({
    tipo: textoDaRota(p.tipo),
    loja: textoDaRota(p.loja),
    nf: textoDaRota(p.nf) as FiltroVendas['nf'],
    pagamento: textoDaRota(p.pagamento),
    de: textoDaRota(p.de),
    ate: textoDaRota(p.ate),
  }));
  const { texto, setTexto, busca } = useBuscaAdiada(textoDaRota(p.q) ?? '');
  const [aberta, setAberta] = useState(false);
  // O detalhe do Projeto Varejo: aberto já com o filtro de varejo; tocar inverte só aquela ordem.
  const [trocados, setTrocados] = useState<Record<string, boolean>>({});
  const q = useVendasSap(useMemo(() => ({ ...filtro, q: busca || undefined }), [filtro, busca]));
  const primeira = q.data?.pages[0];
  const itens = useMemo(() => {
    // A ZS103 muda a cada carga: entre uma página e outra um item pode escorregar; não repete na tela.
    const vistos = new Set<number>();
    return (q.data?.pages.flatMap((x) => x.resultados) ?? []).filter((l) => {
      if (vistos.has(l.id)) return false;
      vistos.add(l.id);
      return true;
    });
  }, [q.data]);
  const abertoPadrao = !!primeira?.varejo_aberto;
  const mudar = (f: FiltroVendas) => {
    setFiltro(f);
    setTrocados({});
  };
  const ligados = [filtro.tipo, filtro.loja, filtro.nf, filtro.pagamento, filtro.de !== undefined || filtro.ate !== undefined].filter(Boolean).length;
  const periodo = primeira?.filtros ? (primeira.filtros.de || primeira.filtros.ate ? `${dia(primeira.filtros.de)} a ${dia(primeira.filtros.ate)}` : 'Todo o período (desde junho/2026)') : '…';

  const cabecalho = (
    <View style={{ marginHorizontal: -20 }}>
      <CabecalhoGrande titulo="Todas as vendas" subtitulo={primeira?.ultima_carga ? `SAP (ZS103) · carga de ${dataHora(primeira.ultima_carga)}` : 'SAP (ZS103)'} />
      <View style={{ paddingHorizontal: 20, gap: 14 }}>
        {primeira && !primeira.ve_a_rede ? (
          <AvisoSap icone="storefront-outline" cor={AZUL_SAP} texto={primeira.sem_loja ? 'Seu cadastro não tem uma loja: não há vendas para mostrar.' : `Só a sua loja: ${primeira.loja_do_usuario ?? '—'}`} />
        ) : null}
        {primeira?.erro ? <AvisoSap icone="warning-outline" cor={estado.perigo} texto={`Não deu para ler o SAP agora: ${primeira.erro}`} /> : null}
        {primeira?.dash ? <Dash d={primeira.dash} filtro={filtro} aoMudar={mudar} /> : null}
        <Campo icone="search" placeholder="CPF, IMEI, nota, ordem, produto, vendedor…" value={texto} onChangeText={setTexto} autoCorrect={false} autoCapitalize="none" clearButtonMode="while-editing" returnKeyType="search" />
        <View className="flex-row items-center gap-3">
          <Texto variante="corpoForte" className="flex-1">
            {periodo}
          </Texto>
          <Botao titulo={ligados ? `Filtros (${ligados})` : 'Filtros'} icone="options-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setAberta(true)} />
        </View>
        {primeira && !primeira.sem_loja && !primeira.erro ? (
          <Texto variante="legenda" tom="suave">
            {primeira.total ? `${numero(primeira.total)} ${primeira.total === 1 ? 'item' : 'itens'} no filtro` : 'Nenhuma venda neste filtro'}
          </Texto>
        ) : null}
      </View>
    </View>
  );

  return (
    <Tela>
      <BarraDetalhe />
      <FlatList
        data={itens}
        keyExtractor={(l) => String(l.id)}
        renderItem={({ item }) => {
          const ordem = item.ordem ?? '';
          const abertoAqui = item.junto ? (trocados[ordem] ?? abertoPadrao) : false;
          return <CartaoVenda l={item} aberto={abertoAqui} soDaLoja={!primeira?.ve_a_rede} aoTocar={item.junto ? () => setTrocados((x) => ({ ...x, [ordem]: !abertoAqui })) : undefined} />;
        }}
        ListHeaderComponent={cabecalho}
        ListEmptyComponent={
          q.isPending ? (
            <EsqueletoLista quantos={4} />
          ) : q.isError ? (
            <EstadoErro mensagem={mensagemDoErro(q.error)} aoTentar={() => void q.refetch()} />
          ) : primeira?.sem_loja || primeira?.erro ? undefined : (
            <EstadoVazio icone="receipt-outline" titulo="Nenhuma venda com esse filtro" texto="Mude o período, o tipo ou a busca." />
          )
        }
        ListFooterComponent={q.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
        contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 48, gap: 12 }}
        onEndReachedThreshold={0.4}
        onEndReached={() => q.hasNextPage && !q.isFetchingNextPage && void q.fetchNextPage()}
        refreshControl={<RefreshControl refreshing={q.isRefetching && !q.isFetchingNextPage} onRefresh={() => void q.refetch()} tintColor={AZUL_SAP} colors={[AZUL_SAP]} />}
        keyboardDismissMode="on-drag"
        keyboardShouldPersistTaps="handled"
      />
      <FolhaFiltros key={String(aberta)} aberta={aberta} filtro={filtro} escolhas={primeira} aoFechar={() => setAberta(false)} aoAplicar={(f) => {
          mudar(f);
          setAberta(false);
        }} />
    </Tela>
  );
}

// ── Mini dash ────────────────────────────────────────────────────────────────

function Dash({ d, filtro, aoMudar }: { d: DashVendas; filtro: FiltroVendas; aoMudar: (f: FiltroVendas) => void }) {
  const semTipo = { ...filtro, tipo: undefined, nf: undefined };
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 10, paddingRight: 4 }} style={{ marginHorizontal: -20 }}>
      <View style={{ width: 10 }} />
      <CartaoDash rotulo="Todas as vendas" icone="receipt-outline" cor={AZUL_SAP} n={d.vendas} detalhe={`${plural(d.itens, 'item', 'itens')} · ${reais(d.valor)}`} ativo={!filtro.tipo && !filtro.nf} onPress={() => aoMudar(semTipo)} />
      {d.cartoes.map((c) => (
        <CartaoDash
          key={c.chave}
          rotulo={`${c.rotulo} (${c.codigos})`}
          icone={ICONE[c.chave]}
          cor={COR[c.chave]}
          n={c.vendas}
          detalhe={`${plural(c.itens, 'item', 'itens')} · ${reais(c.valor)}`}
          ativo={filtro.tipo === c.chave}
          destaque={c.chave === 'varejo'}
          onPress={() => aoMudar({ ...semTipo, tipo: c.chave })}
        />
      ))}
      <CartaoDash rotulo="Sem NF" icone="warning-outline" cor={estado.perigo} n={d.sem_nf} detalhe={reais(d.valor_sem_nf)} ativo={filtro.nf === 'sem'} onPress={() => aoMudar({ ...semTipo, nf: 'sem' })} />
      <View style={{ width: 10 }} />
    </ScrollView>
  );
}

function CartaoDash({ rotulo, icone, cor, n, detalhe, ativo, destaque, onPress }: { rotulo: string; icone: NomeIcone; cor: string; n: number; detalhe: string; ativo: boolean; destaque?: boolean; onPress: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={onPress}
      escala={0.97}
      accessibilityLabel={`${rotulo}: ${n} vendas. Filtrar`}
      style={{ width: 160, padding: 14, gap: 6, borderRadius: raios.lg, borderWidth: ativo ? 2 : 1, borderColor: ativo ? cor : cores.borda, backgroundColor: destaque ? comAlfa(cor, 0.1) : cores.superficie }}>
      <View className="flex-row items-center gap-2">
        <Icone nome={icone} tamanho={15} cor={cor} />
        <Texto variante="legenda" numberOfLines={2} className="flex-1" style={{ color: cor, fontFamily: fontes.seminegrito }}>
          {rotulo}
        </Texto>
      </View>
      <Texto variante="titulo2">{numero(n)}</Texto>
      <Texto variante="legenda" tom="suave" numberOfLines={1}>
        {detalhe}
      </Texto>
    </Pressionavel>
  );
}

// ── Item da venda ────────────────────────────────────────────────────────────

function SeloCategoria({ l }: { l: { categoria: CategoriaVenda; categoria_rotulo: string } }) {
  return <Selo texto={l.categoria === 'varejo' ? '★ PROJETO VAREJO' : l.categoria_rotulo} cor={COR[l.categoria]} ponto={false} />;
}

function SeloJunto({ j }: { j: JuntoVarejo }) {
  if (j.nada) return <Selo texto="Não levou nada junto" cor={AMARELO} />;
  const partes = [j.n_produtos ? plural(j.n_produtos, 'produto', 'produtos') : '', j.n_servicos ? plural(j.n_servicos, 'serviço', 'serviços') : ''].filter(Boolean);
  return <Selo texto={`Levou junto: ${partes.join(' · ')}`} cor={VERDE} />;
}

function CartaoVenda({ l, aberto, soDaLoja, aoTocar }: { l: LinhaVendaSap; aberto: boolean; soDaLoja: boolean; aoTocar?: () => void }) {
  const varejo = l.categoria === 'varejo';
  return (
    <Cartao
      onPress={aoTocar}
      acessibilidade={`Ordem ${l.ordem ?? 'sem número'}, ${l.categoria_rotulo}${l.junto ? '. Tocar mostra o que o cliente levou junto' : ''}`}
      style={{ padding: 14, gap: 8, ...(varejo ? { borderColor: ROXO, borderWidth: 1.5, backgroundColor: comAlfa(ROXO, 0.06) } : {}), ...(l.sem_nf && !varejo ? { borderColor: comAlfa(estado.perigo, 0.5) } : {}) }}>
      <View className="flex-row items-start justify-between gap-3">
        <View className="flex-1" style={{ gap: 2 }}>
          <Texto variante="corpoForte" numberOfLines={2}>
            {l.material ?? '—'}
          </Texto>
          <Texto variante="legenda" tom="suave" numberOfLines={1}>
            {`${dia(l.data)} · ${l.loja ?? '—'}${l.escritorio ? ` (${l.escritorio})` : ''}`}
          </Texto>
        </View>
        <View style={{ alignItems: 'flex-end' }}>
          <Texto variante="corpoForte">{reais(l.valor)}</Texto>
          {l.desconto ? (
            <Texto variante="legenda" tom="fraco">
              {`desc. ${reais(l.desconto)}`}
            </Texto>
          ) : null}
        </View>
      </View>
      <View className="flex-row flex-wrap items-center gap-2">
        <SeloCategoria l={l} />
        <Texto variante="legenda" tom="fraco">
          {l.tipo ?? 'sem código'}
        </Texto>
        {l.sem_nf ? <Selo texto="Sem NF" cor={estado.perigo} /> : null}
        {l.junto ? <SeloJunto j={l.junto} /> : null}
      </View>
      <Texto variante="legenda" numberOfLines={2}>
        {[`Ordem ${l.ordem ?? '—'}`, `NF ${l.nota ?? '—'}`, l.cpf ? `CPF/CNPJ ${l.cpf}` : null, l.cliente ? `cód. ${l.cliente}` : null].filter(Boolean).join(' · ')}
      </Texto>
      {l.imei ? (
        <Pressionavel onPress={() => void copiar(l.imei!)} accessibilityLabel={`Copiar o IMEI ${l.imei}`} style={{ alignSelf: 'flex-start' }}>
          <Texto variante="legenda" tom="suave">{`IMEI/serial ${l.imei}`}</Texto>
        </Pressionavel>
      ) : null}
      <Texto variante="legenda" tom="fraco" numberOfLines={1}>
        {[l.pagamento, l.vendedor].filter(Boolean).join(' · ') || '—'}
      </Texto>
      {l.junto ? (
        <View className="flex-row items-center gap-1">
          <Icone nome={aberto ? 'chevron-up' : 'chevron-down'} tamanho={14} cor={ROXO} />
          <Texto variante="legenda" style={{ color: ROXO, fontFamily: fontes.seminegrito }}>
            {aberto ? 'esconder o dia do cliente' : 'ver o dia do cliente'}
          </Texto>
        </View>
      ) : null}
      {l.junto && aberto && l.junto_fim ? <DiaDoCliente l={l} j={l.junto} soDaLoja={soDaLoja} /> : null}
    </Cartao>
  );
}

function DiaDoCliente({ l, j, soDaLoja }: { l: LinhaVendaSap; j: JuntoVarejo; soDaLoja: boolean }) {
  const cores = useCores();
  return (
    <View style={{ gap: 10, padding: 12, borderRadius: raios.md, borderWidth: 1, borderColor: j.nada ? AMARELO : comAlfa(ROXO, 0.4), backgroundColor: cores.superficie }}>
      <Texto variante="legenda" style={{ color: ROXO, fontFamily: fontes.negrito }}>
        {`★ Projeto Varejo · ordem ${l.ordem ?? '—'} · o que o cliente (${l.cpf ?? '—'}) levou em ${dia(j.dia)}`}
      </Texto>
      {j.nada ? (
        <View style={{ padding: 10, borderRadius: raios.sm, backgroundColor: comAlfa(AMARELO, 0.14) }}>
          <Texto variante="legenda">
            {`Não comprou nada junto. Nenhum outro produto na ZS103 nem serviço no Vivo GO com esse CPF no mesmo dia${soDaLoja ? ' (nas lojas que você vê)' : ''}.`}
          </Texto>
        </View>
      ) : null}
      <Texto variante="legenda" tom="suave" style={{ fontFamily: fontes.seminegrito }}>
        {`PRODUTOS NO MESMO DIA (ZS103)${j.n_produtos ? ` · ${reais(j.valor_produtos)}` : ''}`}
      </Texto>
      {j.produtos.length ? (
        j.produtos.map((p) => (
          <View key={p.id} className="flex-row items-center gap-2">
            <View className="flex-1" style={{ gap: 2 }}>
              <Texto variante="legenda" style={{ fontFamily: fontes.seminegrito }}>
                {p.material ?? '—'}
              </Texto>
              <Texto variante="legenda" tom="fraco">
                {[`${p.categoria_rotulo} · ordem ${p.ordem ?? '—'}`, p.imei, p.loja].filter(Boolean).join(' · ')}
              </Texto>
            </View>
            <Texto variante="legenda" style={{ fontFamily: fontes.seminegrito }}>
              {reais(p.valor)}
            </Texto>
          </View>
        ))
      ) : (
        <Texto variante="legenda" tom="fraco">
          Nenhum outro produto.
        </Texto>
      )}
      <Texto variante="legenda" tom="suave" style={{ fontFamily: fontes.seminegrito }}>
        SERVIÇO CONVERTIDO (VIVO GO)
      </Texto>
      {j.servicos.length ? (
        j.servicos.map((s, i) => (
          <View key={`${s.venda}-${i}`} className="flex-row items-center gap-2" style={{ opacity: s.cancelado ? 0.6 : 1 }}>
            <Icone nome={s.cancelado ? 'ban-outline' : 'checkmark-circle'} tamanho={16} cor={s.cancelado ? '#9CA3AF' : VERDE} />
            <View className="flex-1">
              <Texto variante="legenda" style={{ fontFamily: fontes.seminegrito, textDecorationLine: s.cancelado ? 'line-through' : 'none' }}>
                {s.servico}
              </Texto>
              <Texto variante="legenda" tom="fraco">
                {`venda nº ${s.venda}${s.cancelado ? ' · cancelado' : ''}`}
              </Texto>
            </View>
          </View>
        ))
      ) : (
        <Texto variante="legenda" tom="fraco">
          {j.sem_vivogo ? 'Vivo GO indisponível agora.' : 'Nenhum serviço convertido.'}
        </Texto>
      )}
    </View>
  );
}

// ── Filtros ──────────────────────────────────────────────────────────────────

function FolhaFiltros({ aberta, filtro, escolhas, aoFechar, aoAplicar }: { aberta: boolean; filtro: FiltroVendas; escolhas: PaginaVendasSap | undefined; aoFechar: () => void; aoAplicar: (f: FiltroVendas) => void }) {
  const [f, setF] = useState(filtro);
  // undefined = o mês atual (padrão da web); '' = todo o período.
  const [de, setDe] = useState(dataDoIso(filtro.de ?? escolhas?.filtros.de ?? undefined));
  const [ate, setAte] = useState(dataDoIso(filtro.ate ?? escolhas?.filtros.ate ?? undefined));
  const mudar = (parte: FiltroVendas) => setF((x) => ({ ...x, ...parte }));
  const opcoesTipo = [
    ...(escolhas?.categorias ?? []).map((c) => ({ valor: c.valor, rotulo: `Tipo: ${c.rotulo}` })),
    ...(escolhas?.tipos ?? []).map((t) => ({ valor: t.valor, rotulo: `Código ${t.rotulo}` })),
  ];
  return (
    <Folha aberta={aberta} titulo="Filtros" aoFechar={aoFechar}>
      <SeletorTexto rotulo="Ordem (ZS103)" todos="Todas" opcoes={opcoesTipo} valor={f.tipo} aoMudar={(tipo) => mudar({ tipo })} />
      <View style={{ gap: 6 }}>
        <Texto variante="legenda" tom="suave">
          Nota fiscal
        </Texto>
        <Pilulas<'' | 'sem' | 'com'>
          opcoes={[
            { valor: '', rotulo: 'Todas' },
            { valor: 'sem', rotulo: 'Sem NF' },
            { valor: 'com', rotulo: 'Com NF' },
          ]}
          valor={f.nf ?? ''}
          aoMudar={(nf) => mudar({ nf: nf || undefined })}
        />
      </View>
      <SeletorTexto rotulo="Pagamento" todos="Todos" opcoes={escolhas?.pagamentos ?? []} valor={f.pagamento} aoMudar={(pagamento) => mudar({ pagamento })} />
      {escolhas?.ve_a_rede ? (
        <SeletorTexto rotulo="Loja" todos="Todas" opcoes={escolhas.lojas} valor={f.loja} aoMudar={(loja) => mudar({ loja })} />
      ) : (
        <Campo rotulo="Loja" value={escolhas?.loja_do_usuario ?? '—'} editable={false} />
      )}
      <CampoData rotulo="De" valor={de} aoMudar={setDe} atalhos={[]} />
      <CampoData rotulo="Até" valor={ate} aoMudar={setAte} atalhos={[]} />
      <Texto variante="legenda" tom="fraco">
        Período em branco = desde o início da ZS103 (junho/2026).
      </Texto>
      <Botao titulo="Aplicar" onPress={() => aoAplicar({ ...f, de: isoDaData(de) || '', ate: isoDaData(ate) || '' })} />
      <Botao titulo="Limpar os filtros" variante="fantasma" onPress={() => aoAplicar({})} />
    </Folha>
  );
}
