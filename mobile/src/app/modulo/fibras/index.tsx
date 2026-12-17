/**
 * Fibras — a lista do /fibras/ (a tela principal da web desde 27/11/2026): período (abre no mês da última
 * Esteira até o fim do mês corrente), filtros, categorias com contagem e valor, a faixa da Validação
 * Base × Esteira (toque filtra), Cruzar, Importar Esteira, exportações e as vendas com o "Por quê".
 */
import { MaisNoPortal } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import {
  Atalho,
  CampoDataBr,
  CartaoVendaFibra,
  COR_FIBRAS,
  corDaCategoria,
  dataBr,
  exportar,
  irPara,
  isoDeBr,
} from '@/components/modulos/fibras/pecas';
import { Botao, Campo, Cartao, Chip, Entrada, EstadoVazio, Pressionavel, Segmentado, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useListaFibras, useRecarregarFibras } from '@/hooks/modulos/fibras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { fibras, type FiltroFibras } from '@/services/modulos/fibras';
import { numero, reais } from '@/utils/dinheiro';
import { comAlfa, tempoRelativo } from '@/utils/formatar';
import { useMemo, useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

type ModoPeriodo = 'padrao' | 'todos' | 'escolher';
const MODOS: { valor: ModoPeriodo; rotulo: string }[] = [
  { valor: 'padrao', rotulo: 'Mês da Esteira' },
  { valor: 'todos', rotulo: 'Tudo' },
  { valor: 'escolher', rotulo: 'Escolher' },
];

export default function ListaFibras() {
  const cores = useCores();
  const recarregar = useRecarregarFibras();
  const [modo, setModo] = useState<ModoPeriodo>('padrao');
  const [deBr, setDeBr] = useState('');
  const [ateBr, setAteBr] = useState('');
  const [periodoEscolhido, setPeriodoEscolhido] = useState<{ de?: string; ate?: string }>({});
  const [busca, setBusca] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [verFiltros, setVerFiltros] = useState(false);
  const [campos, setCampos] = useState({ pdv: '', vendedor: '', venda: '', ordem: '' });
  const [camposAplicados, setCamposAplicados] = useState(campos);
  const [b2b, setB2b] = useState(false);
  const [categoria, setCategoria] = useState('');
  const [val, setVal] = useState('');
  const [cruzando, setCruzando] = useState(false);

  const filtro = useMemo<FiltroFibras>(() => {
    const f: FiltroFibras = { ...camposAplicados, b2b, status: categoria, val, busca: buscaAplicada };
    if (modo === 'todos') f.periodo = 'todos';
    if (modo === 'escolher') {
      f.de = periodoEscolhido.de ?? '';
      f.ate = periodoEscolhido.ate ?? '';
      if (!f.de && !f.ate) f.periodo = 'todos';
    }
    return f;
  }, [camposAplicados, b2b, categoria, val, buscaAplicada, modo, periodoEscolhido]);

  const lista = useListaFibras(filtro);
  const topo = lista.data?.pages[0];
  const vendas = lista.data?.pages.flatMap((p) => p.resultados) ?? [];
  const pode = topo?.pode;

  function aplicarPeriodo() {
    const de = isoDeBr(deBr);
    const ate = isoDeBr(ateBr);
    if ((deBr && !de) || (ateBr && !ate)) {
      Alert.alert('Período', 'Use datas no formato DD/MM/AAAA.');
      return;
    }
    setPeriodoEscolhido({ de, ate });
  }

  function limparFiltros() {
    const vazio = { pdv: '', vendedor: '', venda: '', ordem: '' };
    setCampos(vazio);
    setCamposAplicados(vazio);
    setB2b(false);
    setBusca('');
    setBuscaAplicada('');
    setCategoria('');
    setVal('');
  }

  function confirmarCruzar() {
    const c = topo?.cruzar;
    if (!c) return;
    Alert.alert(
      'Cruzar Base × Esteira',
      `Sincroniza a Base de Vendas do Vivo GO e cruza com a Esteira Vivo de ${dataBr(c.ini)} a ${dataBr(c.fim)} (a mesma conta da tela de Validação). Pode levar mais de um minuto.`,
      [
        { text: 'Voltar', style: 'cancel' },
        { text: 'Cruzar', onPress: () => void cruzar(c.ini, c.fim) },
      ],
    );
  }

  async function cruzar(ini: string, fim: string) {
    setCruzando(true);
    try {
      const r = await fibras.cruzar(ini, fim);
      recarregar();
      Alert.alert('Cruzamento feito', r.mensagem);
    } catch (e) {
      Alert.alert('Falha ao cruzar', mensagemDoErro(e));
    } finally {
      setCruzando(false);
    }
  }

  const periodoExport = { de: topo?.periodo?.de ?? undefined, ate: topo?.periodo?.ate ?? undefined };
  const filtrosAtivos = Boolean(camposAplicados.pdv || camposAplicados.vendedor || camposAplicados.venda || camposAplicados.ordem || b2b || categoria || val || buscaAplicada);

  return (
    <TelaModulo
      titulo="Fibras"
      subtitulo={topo?.periodo ? `Acompanhamento · ${topo.periodo.rotulo}` : 'Acompanhamento'}
      esqueleto="lista"
      carregando={lista.isPending}
      erro={lista.isError && !topo ? lista.error : undefined}
      aoAtualizar={() => void lista.refetch()}
      atualizando={lista.isRefetching && !lista.isFetchingNextPage}>
      {topo && pode ? (
        <>
          <View className="flex-row flex-wrap gap-3">
            <Atalho icone="bar-chart-outline" titulo="Relatório" detalhe="Situações, cancelamentos e vendedores" aoTocar={() => irPara('/modulo/fibras/relatorio')} />
            {pode.validacao ? (
              <Atalho icone="git-compare-outline" cor={estado.info} titulo="Validação" detalhe="Base de Vendas × Esteira Vivo" aoTocar={() => irPara('/modulo/fibras/validacao')} />
            ) : null}
            {pode.importar || pode.validacao ? (
              <Atalho icone="cloud-upload-outline" cor={estado.sucesso} titulo="Importar Esteira" detalhe="ANALÍTICO ou Base analítica – FIXA" aoTocar={() => irPara('/modulo/fibras/importar')} />
            ) : null}
            {topo.inconsistencias ? (
              <Atalho icone="alert-circle-outline" cor={estado.alerta} titulo="Ordens inconsistentes" detalhe={`${numero(topo.inconsistencias)} na Esteira`} aoTocar={() => irPara('/modulo/fibras/inconsistencias')} />
            ) : null}
            {pode.acessos ? (
              <Atalho icone="key-outline" cor="#0F766E" titulo="Acessos" detalhe="Quem entra e o que pode" aoTocar={() => irPara('/modulo/fibras/acessos')} />
            ) : null}
          </View>

          {pode.validacao || pode.exportar ? (
            <View className="gap-2">
              {pode.validacao ? (
                <Botao
                  titulo={cruzando ? 'Cruzando…' : 'Cruzar Base × Esteira'}
                  icone="git-compare-outline"
                  carregando={cruzando}
                  desativado={!topo.validacao?.importacao}
                  onPress={confirmarCruzar}
                />
              ) : null}
              {pode.validacao && !topo.validacao?.importacao ? (
                <Texto variante="legenda" tom="fraco">
                  Importe a Esteira primeiro.
                </Texto>
              ) : null}
              {pode.exportar ? (
                <View className="flex-row gap-2">
                  <Botao titulo="Excel" icone="download-outline" variante="secundario" tamanho="sm" style={{ flex: 1 }} onPress={() => void exportar({ tipo: 'excel', ...periodoExport, status: categoria && categoria !== 'nao_localizado' ? categoria : undefined })} />
                  <Botao titulo="Canceladas (CSV)" icone="document-text-outline" variante="secundario" tamanho="sm" style={{ flex: 1 }} onPress={() => void exportar({ tipo: 'canceladas', ...periodoExport }, 'Fibras canceladas')} />
                </View>
              ) : null}
              {pode.exportar ? (
                <Botao titulo="Exportar todas as vendas" icone="download-outline" variante="secundario" tamanho="sm" onPress={() => void exportar({ tipo: 'todas' }, 'Todas as vendas de fibra')} />
              ) : null}
            </View>
          ) : null}

          <View className="gap-3">
            <Segmentado opcoes={MODOS} valor={modo} aoMudar={setModo} />
            {modo === 'escolher' ? (
              <Cartao style={{ padding: 14, gap: 10 }}>
                <View className="flex-row gap-3">
                  <View style={{ flex: 1 }}>
                    <CampoDataBr rotulo="De" valor={deBr} aoMudar={setDeBr} />
                  </View>
                  <View style={{ flex: 1 }}>
                    <CampoDataBr rotulo="Até" valor={ateBr} aoMudar={setAteBr} />
                  </View>
                </View>
                <Botao titulo="Aplicar período" tamanho="sm" variante="secundario" onPress={aplicarPeriodo} />
              </Cartao>
            ) : null}
            <Campo
              icone="search-outline"
              placeholder="Buscar venda, cliente, CPF, ORDEM, vendedor…"
              value={busca}
              onChangeText={setBusca}
              returnKeyType="search"
              onSubmitEditing={() => setBuscaAplicada(busca.trim())}
              onBlur={() => setBuscaAplicada(busca.trim())}
            />
            <View className="flex-row flex-wrap gap-2">
              <Chip rotulo={verFiltros ? 'Esconder filtros' : 'Mais filtros'} ativo={verFiltros} onPress={() => setVerFiltros(!verFiltros)} />
              <Chip rotulo="Só B2B (CNPJ)" ativo={b2b} onPress={() => setB2b(!b2b)} />
              {filtrosAtivos ? <Chip rotulo="Limpar filtros" ativo={false} onPress={limparFiltros} /> : null}
            </View>
            {verFiltros ? (
              <Cartao style={{ padding: 14, gap: 10 }}>
                <Campo rotulo="PDV / loja" value={campos.pdv} onChangeText={(v) => setCampos({ ...campos, pdv: v })} />
                <Campo rotulo="Vendedor" value={campos.vendedor} onChangeText={(v) => setCampos({ ...campos, vendedor: v })} />
                <Campo rotulo="Nº da venda" value={campos.venda} onChangeText={(v) => setCampos({ ...campos, venda: v })} />
                <Campo rotulo="Ordem / Protocolo" value={campos.ordem} keyboardType="number-pad" onChangeText={(v) => setCampos({ ...campos, ordem: v })} />
                <Botao titulo="Filtrar" icone="funnel-outline" tamanho="sm" onPress={() => setCamposAplicados(campos)} />
              </Cartao>
            ) : null}
          </View>

          {topo.validacao ? (
            <View className="gap-2">
              <Texto variante="rotulo" tom="fraco" className="px-1">
                Validação Base × Esteira
              </Texto>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                {topo.validacao.cartoes.map((c) => {
                  const ativo = val === c.filtro;
                  return (
                    <Pressionavel
                      key={c.chave}
                      onPress={() => setVal(ativo ? '' : c.filtro)}
                      accessibilityLabel={`${c.rotulo}: ${c.n}`}
                      style={{ padding: 12, borderRadius: 14, minWidth: 118, gap: 2, backgroundColor: ativo ? comAlfa(COR_FIBRAS, 0.14) : cores.superficie, borderWidth: 1, borderColor: ativo ? COR_FIBRAS : cores.bordaSuave }}>
                      <Texto variante="titulo3">{numero(c.n)}</Texto>
                      <Texto variante="legenda" numberOfLines={1}>
                        {c.rotulo}
                      </Texto>
                      <Texto variante="legenda" tom="fraco" numberOfLines={1} style={{ fontSize: 11 }}>
                        {c.detalhe}
                      </Texto>
                    </Pressionavel>
                  );
                })}
                {topo.validacao.nao_lancada !== null ? (
                  <View style={{ padding: 12, borderRadius: 14, minWidth: 118, gap: 2, backgroundColor: cores.superficie }}>
                    <Texto variante="titulo3">{numero(topo.validacao.nao_lancada)}</Texto>
                    <Texto variante="legenda">Não lançadas</Texto>
                    <Texto variante="legenda" tom="fraco" style={{ fontSize: 11 }}>
                      na Esteira, sem venda
                    </Texto>
                  </View>
                ) : null}
              </ScrollView>
              <Texto variante="legenda" tom="fraco" className="px-1">
                {[
                  topo.validacao.importacao ? `Esteira: ${topo.validacao.importacao.nome || 'importada'} ${tempoRelativo(topo.validacao.importacao.em)}` : 'Esteira ainda não importada',
                  topo.fim_esteira ? `vai até ${dataBr(topo.fim_esteira)}` : '',
                  topo.validacao.cruzamento ? `último cruzamento ${tempoRelativo(topo.validacao.cruzamento.em)}` : '',
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </Texto>
            </View>
          ) : null}

          <View className="gap-2">
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
              <Chip rotulo={`Todas (${numero((topo.situacoes ?? []).reduce((s, x) => s + x.n, 0))})`} ativo={!categoria} onPress={() => setCategoria('')} />
              {(topo.situacoes ?? [])
                .filter((s) => s.n > 0 || s.chave === categoria)
                .map((s) => (
                  <Chip key={s.chave} rotulo={`${s.rotulo} (${numero(s.n)})`} ativo={categoria === s.chave} onPress={() => setCategoria(categoria === s.chave ? '' : s.chave)} />
                ))}
            </ScrollView>
            {categoria ? (
              <View style={{ height: 3, borderRadius: 2, backgroundColor: corDaCategoria(categoria) }} />
            ) : null}
            <Texto variante="legenda" tom="suave" className="px-1">
              {`${numero(lista.data?.pages[0]?.total ?? 0)} venda(s) · ${reais(topo.total_valor ?? 0)}`}
            </Texto>
          </View>

          <View className="gap-3" style={{ opacity: lista.isPlaceholderData ? 0.5 : 1 }}>
            {vendas.length ? (
              vendas.map((v, i) => (
                <Entrada key={v.id} indice={i % 10}>
                  <CartaoVendaFibra venda={v} podeMudarAgenda={Boolean(pode?.status)} aoGravar={recarregar} />
                </Entrada>
              ))
            ) : (
              <EstadoVazio icone="git-network-outline" titulo="Nenhuma venda" texto="Nenhuma venda de fibra com esses filtros." />
            )}
            {lista.hasNextPage ? (
              <Botao titulo="Carregar mais" variante="secundario" carregando={lista.isFetchingNextPage} onPress={() => void lista.fetchNextPage()} />
            ) : null}
          </View>

          <MaisNoPortal
            itens={[
              { rotulo: 'Lista no portal', caminho: '/fibras/', icone: 'list-outline' },
              pode.validacao && { rotulo: 'Validação completa no portal', caminho: '/fibras/validacao/', icone: 'git-compare-outline' },
            ]}
          />
        </>
      ) : null}
    </TelaModulo>
  );
}
