import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { Alert, FlatList, RefreshControl, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import {
  AZUL_FINANCEIRO,
  avisarResultado,
  CampoData,
  CartaoTitulo,
  Folha,
  isoDaData,
  dataBR,
  SeletorOpcao,
} from '@/components/modulos/financeiro/pecas';
import { compartilharPlanilha } from '@/components/modulos/mercadinho/formulario';
import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Campo, Cartao, Chip, EsqueletoLista, EstadoErro, EstadoVazio, Tela, Texto } from '@/components/ui';
import { EsqueletoRodape } from '@/components/ui/esqueleto';
import { Seletor } from '@/components/ui/seletor';
import { useAcaoFinanceiro, useOpcoesFinanceiro, useTitulos } from '@/hooks/modulos/financeiro';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { financeiro, type TipoTitulo } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { abrirNoPortal } from '@/utils/links';

function useAdiado(valor: string, ms = 400) {
  const [adiado, setAdiado] = useState(valor);
  useEffect(() => {
    const t = setTimeout(() => setAdiado(valor), ms);
    return () => clearTimeout(t);
  }, [valor, ms]);
  return adiado;
}

/** Contas a pagar / a receber (lista da web com filtros) e a Baixa de títulos (sem tipo: marcar e baixar em lote). */
export default function ListaTitulos() {
  const params = useLocalSearchParams<{ tipo?: string; situacao?: string; lote?: string; loja?: string }>();
  const tipo = params.tipo === 'PAGAR' || params.tipo === 'RECEBER' ? (params.tipo as TipoTitulo) : undefined;
  const lote = !tipo;
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const opcoes = useOpcoesFinanceiro(tipo);
  const [situacao, setSituacao] = useState(params.situacao || 'abertos');
  const [texto, setTexto] = useState('');
  const busca = useAdiado(texto.trim());
  const [loja, setLoja] = useState<number | undefined>(Number(params.loja) || undefined);
  // Filtro "Forma de pagamento" (07/12/2026): a prevista no título ou a de alguma baixa; "sem" = sem forma.
  const [forma, setForma] = useState('');
  const filtro = useMemo(() => ({ tipo, situacao, q: busca || undefined, loja, forma: forma || undefined }), [tipo, situacao, busca, loja, forma]);
  const [exportando, setExportando] = useState(false);

  /** Botão Exportar da web: o Excel com os filtros da tela (todas as páginas). */
  async function exportar() {
    setExportando(true);
    try {
      const { url, nome } = await financeiro.linkExportacao(filtro);
      await compartilharPlanilha(url, nome);
    } catch (e) {
      Alert.alert('Não deu para exportar', mensagemDoErro(e));
    } finally {
      setExportando(false);
    }
  }
  const consulta = useTitulos(filtro);
  const primeira = consulta.data?.pages[0];
  const titulos = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const [marcados, setMarcados] = useState<number[]>([]);
  const [folhaLote, setFolhaLote] = useState(false);

  const titulo = tipo === 'PAGAR' ? 'Contas a pagar' : tipo === 'RECEBER' ? 'Contas a receber' : 'Baixa de títulos';
  const subtitulo = lote ? 'Marque e baixe pelo saldo' : 'Toque para ver, pagar ou editar';

  const cabecalho = (
    <View style={{ gap: 14, paddingBottom: 4 }}>
      <Campo icone="search" placeholder="Nº, descrição, fornecedor, documento, CNPJ…" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" />
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20 }}>
        {(opcoes.data?.situacoes ?? [{ valor: 'abertos', rotulo: 'Em aberto' }]).map((s) => (
          <Chip key={s.valor} rotulo={s.rotulo} ativo={situacao === s.valor} onPress={() => setSituacao(s.valor)} />
        ))}
      </ScrollView>
      {(opcoes.data?.lojas.length ?? 0) > 1 || (opcoes.data?.setores_filtro?.length ?? 0) > 0 ? (
        <Seletor
          rotulo={opcoes.data?.setores_filtro?.length ? 'Loja / setor' : 'Loja'}
          placeholder="Todas as lojas"
          itens={[
            { id: 0, nome: 'Todas as lojas' },
            ...(opcoes.data?.lojas ?? []),
            // O setor traz os títulos rateados para ele (filtrar_titulos da web).
            ...(opcoes.data?.setores_filtro ?? []).map((x) => ({ ...x, detalhe: 'Setor' })),
          ]}
          valor={loja ?? 0}
          aoEscolher={(id) => setLoja(id || undefined)}
        />
      ) : null}
      {!lote ? (
        <SeletorOpcao
          rotulo="Forma de pagamento"
          placeholder="Todas as formas"
          opcoes={[{ valor: '', rotulo: 'Todas as formas' }, ...(opcoes.data?.formas_filtro ?? opcoes.data?.formas ?? [])]}
          valor={forma}
          aoEscolher={setForma}
        />
      ) : null}
      {tipo === 'RECEBER' && !lote ? (
        <Botao titulo="Vendas: Agora Cred e Renova" icone="phone-portrait-outline" variante="secundario" tamanho="sm" onPress={() => router.push('/modulo/financeiro/receber-vendas' as Href)} />
      ) : null}
      {primeira ? (
        <Cartao style={{ padding: 14, gap: 6 }}>
          <View className="flex-row justify-between">
            <Texto variante="legenda" tom="suave">{`${primeira.totais.n} título(s)`}</Texto>
            <Texto variante="corpoForte">{`Saldo ${reais(primeira.totais.saldo)}`}</Texto>
          </View>
          <View className="flex-row justify-between">
            <Texto variante="legenda" tom="fraco">{`Valor ${reais(primeira.totais.valor)}`}</Texto>
            <Texto variante="legenda" tom="fraco">{`Baixado ${reais(primeira.totais.baixado)}`}</Texto>
          </View>
        </Cartao>
      ) : null}
    </View>
  );

  function alternar(id: number) {
    setMarcados((m) => (m.includes(id) ? m.filter((x) => x !== id) : [...m, id]));
  }

  return (
    <Tela>
      <BarraDetalhe
        direita={
          tipo ? (
            <View className="flex-row items-center gap-1">
              <BotaoIcone icone={exportando ? 'hourglass-outline' : 'download-outline'} rotulo="Exportar Excel com estes filtros" onPress={() => (exportando ? undefined : void exportar())} />
              {tipo === 'PAGAR' ? (
                <BotaoIcone icone="cloud-upload-outline" rotulo="Importar CSV no portal" onPress={() => void abrirNoPortal('/financeiro/pagar/importar/', 'Importar contas a pagar')} />
              ) : null}
            </View>
          ) : undefined
        }
      />
      {consulta.isPending ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo={titulo} subtitulo={subtitulo} />
          <View className="px-5">
            <EsqueletoLista quantos={5} />
          </View>
        </ScrollView>
      ) : consulta.isError && !titulos.length ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo={titulo} subtitulo={subtitulo} />
          <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
        </ScrollView>
      ) : (
        <FlatList
          data={titulos}
          keyExtractor={(t) => String(t.id)}
          renderItem={({ item }) => (
            <CartaoTitulo
              t={item}
              marcado={marcados.includes(item.id)}
              aoMarcar={lote && (item.status !== 'QUITADO' && item.status !== 'CANCELADO') ? () => alternar(item.id) : undefined}
            />
          )}
          ListHeaderComponent={
            <View style={{ marginHorizontal: -20 }}>
              <CabecalhoGrande titulo={titulo} subtitulo={subtitulo} />
              <View style={{ paddingHorizontal: 20 }}>{cabecalho}</View>
            </View>
          }
          ListFooterComponent={consulta.isFetchingNextPage ? <EsqueletoRodape /> : undefined}
          ListEmptyComponent={<EstadoVazio icone="document-text-outline" titulo="Nenhum título" texto="Mude a situação, a loja ou a busca." />}
          contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 120 + insets.bottom, gap: 12 }}
          onEndReachedThreshold={0.4}
          onEndReached={() => consulta.hasNextPage && !consulta.isFetchingNextPage && consulta.fetchNextPage()}
          refreshControl={
            <RefreshControl refreshing={consulta.isRefetching && !consulta.isFetchingNextPage} onRefresh={() => void consulta.refetch()} tintColor={AZUL_FINANCEIRO} colors={[AZUL_FINANCEIRO]} />
          }
          keyboardDismissMode="on-drag"
          keyboardShouldPersistTaps="handled"
        />
      )}
      {lote && marcados.length ? (
        <View style={{ position: 'absolute', left: 20, right: 20, bottom: insets.bottom + 16, padding: 12, borderRadius: 18, backgroundColor: cores.superficie, gap: 8 }}>
          <Botao titulo={`Baixar ${marcados.length} título(s) pelo saldo`} icone="checkmark-done" onPress={() => setFolhaLote(true)} />
          <Botao titulo="Limpar seleção" variante="fantasma" tamanho="sm" onPress={() => setMarcados([])} />
        </View>
      ) : !lote && primeira?.pode_lancar ? (
        <View style={{ position: 'absolute', left: 20, right: 20, bottom: insets.bottom + 16 }}>
          <Botao titulo={tipo === 'PAGAR' ? 'Lançar conta a pagar' : 'Lançar conta a receber'} icone="add" onPress={() => router.push(`/modulo/financeiro/novo?tipo=${tipo}` as Href)} />
        </View>
      ) : null}
      <FolhaLote aberta={folhaLote} ids={marcados} aoFechar={() => setFolhaLote(false)} aoConcluir={() => setMarcados([])} />
    </Tela>
  );
}

function FolhaLote({ aberta, ids, aoFechar, aoConcluir }: { aberta: boolean; ids: number[]; aoFechar: () => void; aoConcluir: () => void }) {
  const opcoes = useOpcoesFinanceiro();
  return (
    <Folha aberta={aberta} titulo={`Baixar ${ids.length} título(s)`} aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave">
        Cada título é baixado pelo saldo em aberto, na mesma data e conta (como a Baixa de títulos da web).
      </Texto>
      {aberta && opcoes.data ? <CorpoLote ids={ids} aoFechar={aoFechar} aoConcluir={aoConcluir} /> : null}
    </Folha>
  );
}

function CorpoLote({ ids, aoFechar, aoConcluir }: { ids: number[]; aoFechar: () => void; aoConcluir: () => void }) {
  const opcoes = useOpcoesFinanceiro();
  const [conta, setConta] = useState<number | null>(null);
  const [forma, setForma] = useState('');
  const [dia, setDia] = useState(dataBR(opcoes.data?.hoje));
  const acao = useAcaoFinanceiro(financeiro.baixarLote);
  const ok = conta && forma && isoDaData(dia);
  return (
    <>
      <Seletor rotulo="Conta bancária" placeholder="Escolha a conta" itens={(opcoes.data?.contas ?? []).map((c) => ({ id: c.id, nome: c.nome, detalhe: c.loja ?? undefined }))} valor={conta} aoEscolher={setConta} />
      <SeletorOpcao rotulo="Forma" placeholder="Escolha a forma" opcoes={opcoes.data?.formas ?? []} valor={forma} aoEscolher={setForma} />
      <CampoData rotulo="Data do pagamento" valor={dia} aoMudar={setDia} hoje={opcoes.data?.hoje} />
      <Botao
        titulo="Baixar"
        icone="checkmark-done"
        desativado={!ok}
        carregando={acao.isPending}
        onPress={() =>
          void avisarResultado(acao.mutateAsync({ titulos: ids, conta: conta!, forma, data: isoDaData(dia) }), () => {
            aoFechar();
            aoConcluir();
          })
        }
      />
    </>
  );
}
