/**
 * Loja do Quadro de HC: previsto × real × diferença (por função), a composição,
 * as pessoas (status, admissão, férias/afastado, marcas) e as vagas em aberto.
 * Chega com os filtros de item da rede (busca, cargo, rápido) e dá para ver todos.
 * Quem gerencia abre e fecha vaga (quadro_hc/views.py:135-152) e exporta a loja em .xlsx.
 * Com a competência do mês fechada no Gerenciamento de metas, "Metas de <mês>": a meta de cada consultor por
 * pilar, editável por quem gerencia (templates/quadro_hc/_metas_mes.html, quadro_hc/metas_mes.py).
 */
import { useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, RefreshControl, ScrollView, View } from 'react-native';

import { exportarPlanilha, Folha } from '@/components/modulos/quadro_hc/formulario';
import { abrirPessoa, abrirPrevisto } from '@/components/modulos/quadro_hc/navegar';
import { BarraComposicao, CartaoPessoa, CartaoVaga, NumerosHC, SeloHC, TabelaComparacao, corDoGrupo, dataCurta } from '@/components/modulos/quadro_hc/pecas';
import { BarraDetalhe, Botao, BotaoIcone, Campo, Cartao, Chip, Entrada, EsqueletoLista, EstadoErro, EstadoVazio, Pressionavel, Selo, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import { useAbrirVaga, useFecharVaga, useLojaHC, useOpcoesQuadroHC, useSalvarMetaDoMes } from '@/hooks/modulos/quadro_hc';
import { mensagemDoErro } from '@/services/api';
import type { FiltroQuadro, LojaDetalhe, MetasDoMes, PessoaHC, PilarMetaMes, Rapido } from '@/services/modulos/quadro_hc';
import { numero, reais } from '@/utils/dinheiro';

const ROTULO_RAPIDO: Record<Rapido, string> = {
  alerta: 'com alerta',
  vaga: 'vagas',
  novo: 'novos',
  experiencia: 'experiência em 7 dias',
  demissao: 'demissão no cadastro',
  ajustado: 'ajustados',
};

export default function LojaHC() {
  const params = useLocalSearchParams<{ id: string; busca?: string; cargo?: string; rapido?: Rapido }>();
  const id = Number(params.id);
  const filtroRecebido = useMemo<FiltroQuadro>(
    () => ({ busca: params.busca || undefined, cargo: params.cargo || undefined, rapido: params.rapido || '' }),
    [params.busca, params.cargo, params.rapido],
  );
  const temFiltro = Boolean(filtroRecebido.busca || filtroRecebido.cargo || filtroRecebido.rapido);
  const [verTodos, setVerTodos] = useState(false);
  const filtro = verTodos ? {} : filtroRecebido;
  const { data, isPending, isError, error, refetch, isRefetching, isPlaceholderData } = useLojaHC(id, filtro);

  return (
    <Tela>
      <BarraDetalhe titulo={data?.loja.nome ?? 'Loja'} direita={<BotaoIcone icone="download-outline" rotulo="Exportar esta loja (.xlsx)" onPress={() => void exportarPlanilha({ loja: id })} />} />
      {isPending ? (
        <View className="px-5 pt-2">
          <EsqueletoLista quantos={5} />
        </View>
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
      ) : (
        <ScrollView
          contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 40 }}
          refreshControl={<RefreshControl refreshing={isRefetching && !isPlaceholderData} onRefresh={() => void refetch()} tintColor={marca[500]} colors={[marca[500]]} />}>
          <Cabecalho dados={data} />
          <PainelHC dados={data} />
          {data.metas_mes ? <MetasMes loja={data.loja.id} metas={data.metas_mes} podeEditar={data.pode_gerenciar} /> : null}
          {temFiltro ? (
            <Cartao style={{ padding: 12, flexDirection: 'row', alignItems: 'center', gap: 10 }}>
              <Texto variante="legenda" tom="suave" className="flex-1">
                {verTodos ? 'Mostrando todos da loja.' : `Filtro da rede: ${descreverFiltro(filtroRecebido)}.`}
              </Texto>
              <Pressionavel onPress={() => setVerTodos(!verTodos)} accessibilityRole="button" hitSlop={8}>
                <Texto variante="legenda" tom="marca">
                  {verTodos ? 'Voltar ao filtro' : 'Ver todos'}
                </Texto>
              </Pressionavel>
            </Cartao>
          ) : null}
          <Pessoas dados={data} />
        </ScrollView>
      )}
    </Tela>
  );
}

function descreverFiltro(f: FiltroQuadro) {
  return [f.busca ? `"${f.busca}"` : '', f.cargo ?? '', f.rapido ? ROTULO_RAPIDO[f.rapido] : ''].filter(Boolean).join(' · ');
}

function Cabecalho({ dados }: { dados: LojaDetalhe }) {
  const l = dados.loja;
  return (
    <View className="gap-2">
      <Texto variante="titulo1">{l.nome}</Texto>
      <Texto variante="legenda" tom="suave">
        {[l.carteira, dados.coordenacao ? `Coordenação ${dados.coordenacao}` : '', l.adabas].filter(Boolean).join(' · ')}
      </Texto>
      <View className="flex-row flex-wrap gap-1.5">
        {l.total_previsto ? <SeloHC loja={l} /> : null}
        {l.sem_gerente ? <Selo texto="Sem gerente" cor={estado.perigo} ponto={false} /> : null}
        {l.vagas ? <Selo texto={`${l.vagas} ${l.vagas === 1 ? 'vaga' : 'vagas'} em aberto`} cor={estado.alerta} ponto={false} /> : null}
      </View>
    </View>
  );
}

function PainelHC({ dados }: { dados: LojaDetalhe }) {
  const l = dados.loja;
  return (
    <Cartao style={{ padding: 16, gap: 14 }}>
      <NumerosHC real={l.total} previsto={l.total_previsto} diferenca={l.diferenca} />
      <BarraComposicao resumo={l.resumo} total={l.total} />
      <View className="flex-row flex-wrap gap-x-3 gap-y-1.5">
        {l.resumo.map((g) => (
          <View key={g.grupo} className="flex-row items-center gap-1.5">
            <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: corDoGrupo(g.grupo) }} />
            <Texto variante="legenda" tom="suave">
              {g.n} {g.grupo}
            </Texto>
          </View>
        ))}
      </View>
      {l.comparacao.length ? (
        <TabelaComparacao linhas={l.comparacao} />
      ) : (
        <Texto variante="legenda" tom="suave">
          Esta loja ainda não tem HC previsto (o quadro ideal por função).
        </Texto>
      )}
      {dados.pode_gerenciar ? (
        <View className="flex-row gap-2">
          <View className="flex-1">
            <Botao titulo={l.total_previsto ? 'Editar previsto' : 'Cadastrar previsto'} variante="secundario" tamanho="sm" icone="create-outline" onPress={() => abrirPrevisto(l.id)} />
          </View>
          <View className="flex-1">
            <NovaVaga loja={l.id} nomeLoja={l.nome} />
          </View>
        </View>
      ) : null}
    </Cartao>
  );
}

function Pessoas({ dados }: { dados: LojaDetalhe }) {
  const fechar = useFecharVaga();
  function fecharVaga(id: number, cargo: string) {
    Alert.alert(`Fechar a vaga de ${cargo}?`, 'Ela sai das vagas em aberto da loja.', [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Fechar vaga', onPress: () => fechar.mutate(id, { onError: (e) => Alert.alert('Quadro de HC', mensagemDoErro(e)) }) },
    ]);
  }
  // Agrupadas por função, na ordem que o servidor já manda (a da planilha do quadro).
  const grupos = useMemo(() => {
    const mapa = new Map<string, { p: PessoaHC; i: number }[]>();
    dados.pessoas.forEach((p, i) => mapa.set(p.grupo, [...(mapa.get(p.grupo) ?? []), { p, i }]));
    return [...mapa.entries()];
  }, [dados.pessoas]);
  const vazio = !dados.pessoas.length && !dados.vagas.length && !dados.vagas_previstas.length;
  if (vazio) {
    return <EstadoVazio icone={dados.filtrando ? 'search-outline' : 'people-outline'} titulo={dados.filtrando ? 'Ninguém neste filtro' : 'Ninguém nesta loja'} />;
  }
  return (
    <View className="gap-5">
      {grupos.map(([grupo, pessoas]) => (
        <View key={grupo} className="gap-2.5">
          <View className="flex-row items-center gap-2">
            <View style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: corDoGrupo(grupo) }} />
            <Texto variante="rotulo" tom="suave">
              {grupo} · {pessoas.length}
            </Texto>
          </View>
          {pessoas.map(({ p, i }) => (
            <Entrada key={p.id} indice={i}>
              <CartaoPessoa pessoa={p} onPress={() => abrirPessoa(p.id)} />
            </Entrada>
          ))}
        </View>
      ))}
      {dados.vagas.length || dados.vagas_previstas.length ? (
        <View className="gap-2.5">
          <Texto variante="rotulo" tom="suave">
            Vagas em aberto · {dados.vagas.length + dados.vagas_previstas.length}
          </Texto>
          {dados.vagas.map((v) => (
            <CartaoVaga
              key={`v${v.id}`}
              titulo={v.cargo}
              detalhe={[v.observacao, `Aberta ${dataCurta(v.aberta_em) ?? ''}${v.aberta_por ? ` por ${v.aberta_por}` : ''}`].filter(Boolean).join(' · ')}
              aoFechar={dados.pode_gerenciar ? () => fecharVaga(v.id, v.cargo) : undefined}
            />
          ))}
          {dados.vagas_previstas.map((v, i) => (
            <CartaoVaga key={`p${i}`} titulo={v.grupo} detalhe={`Pelo HC previsto: ${v.real} de ${v.previsto}`} />
          ))}
        </View>
      ) : null}
    </View>
  );
}

function valorPilar(v: number | null | undefined, fixa: boolean) {
  if (v == null) return '—';
  return fixa ? numero(v) : reais(v);
}

function situacaoPilar(p: Pick<PilarMetaMes, 'situacao' | 'falta' | 'sobra' | 'fixa'>) {
  if (p.situacao === 'falta') return { texto: `falta ${valorPilar(p.falta, p.fixa)}`, cor: estado.perigo };
  if (p.situacao === 'sobra') return { texto: `passa ${valorPilar(p.sobra, p.fixa)}`, cor: estado.alerta };
  if (p.situacao === 'ok') return { texto: 'fechou', cor: estado.sucesso };
  return { texto: 'sem meta', cor: undefined };
}

/**
 * "Metas de <mês>" (templates/quadro_hc/_metas_mes.html): por pilar, a meta de cada consultor, quanto já está
 * distribuído e a meta da loja (falta/sobra). Quem gerencia muda o valor e sai do campo: grava
 * (quadro_hc/views.py:200, metas_mes.salvar), entra no histórico do Gerenciamento de metas e sincroniza o mês no
 * Power BI. Campo vazio tira a meta da pessoa no pilar.
 */
function MetasMes({ loja, metas, podeEditar }: { loja: number; metas: MetasDoMes; podeEditar: boolean }) {
  const [pilar, setPilar] = useState(metas.pilares.find((p) => p.situacao === 'falta' || p.situacao === 'sobra')?.chave ?? metas.pilares[0]?.chave ?? '');
  const p = metas.pilares.find((x) => x.chave === pilar) ?? metas.pilares[0];
  const resumo = metas.faltando.length
    ? { texto: `Falta em ${metas.faltando.join(', ')}`, cor: estado.perigo }
    : metas.sobrando.length
      ? { texto: `Passa da loja em ${metas.sobrando.join(', ')}`, cor: estado.alerta }
      : { texto: 'Meta da loja distribuída', cor: estado.sucesso };
  return (
    <Cartao style={{ padding: 16, gap: 12 }}>
      <View className="gap-1.5">
        <Texto variante="corpoForte">{`Metas de ${metas.mes_nome}`}</Texto>
        <View className="flex-row">
          <Selo texto={resumo.texto} cor={resumo.cor} ponto={false} />
        </View>
      </View>
      {metas.linhas.length && p ? (
        <>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            {metas.pilares.map((x) => (
              <Chip key={x.chave} rotulo={x.fixa ? `${x.nome} (qtd)` : x.nome} ativo={x.chave === p.chave} onPress={() => setPilar(x.chave)} />
            ))}
          </ScrollView>
          <PilarDoMes key={p.chave} loja={loja} metas={metas} pilar={p} podeEditar={podeEditar} />
          <Texto variante="legenda" tom="fraco">
            {podeEditar
              ? `Mude o valor e saia do campo: grava, entra no histórico do Gerenciamento de metas e sincroniza ${metas.mes_nome} no Power BI. Campo vazio tira a meta da pessoa no pilar.`
              : 'Só quem gerencia o quadro edita as metas.'}
          </Texto>
        </>
      ) : (
        <Texto variante="legenda" tom="suave">
          Nenhum consultor nesta loja para receber meta.
        </Texto>
      )}
    </Cartao>
  );
}

function PilarDoMes({ loja, metas, pilar, podeEditar }: { loja: number; metas: MetasDoMes; pilar: PilarMetaMes; podeEditar: boolean }) {
  const salvar = useSalvarMetaDoMes();
  // O que o servidor devolveu na última gravação (soma e situação do pilar) até a loja recarregar.
  const [conta, setConta] = useState<Pick<PilarMetaMes, 'soma' | 'situacao' | 'falta' | 'sobra'> | null>(null);
  const atual = { ...pilar, ...(conta ?? {}) };
  const sit = situacaoPilar(atual);
  return (
    <View className="gap-3">
      <View className="gap-0.5">
        <View className="flex-row justify-between">
          <Texto variante="legenda" tom="suave">
            Distribuído
          </Texto>
          <Texto variante="legenda">{valorPilar(atual.soma, pilar.fixa)}</Texto>
        </View>
        <View className="flex-row justify-between">
          <Texto variante="legenda" tom="suave">
            Meta da loja
          </Texto>
          <Texto variante="legenda">{valorPilar(pilar.total, pilar.fixa)}</Texto>
        </View>
        <View className="flex-row justify-between">
          <Texto variante="legenda" tom="suave">
            Situação
          </Texto>
          <Texto variante="legenda" style={sit.cor ? { color: sit.cor, fontWeight: '700' } : undefined}>
            {sit.texto}
          </Texto>
        </View>
      </View>
      {metas.linhas.map((l) => {
        const v = l.valores.find((x) => x.pilar === pilar.chave);
        return (
          <CampoMetaDoMes
            key={l.id}
            rotulo={`${l.nome} · ${l.rotulo}${l.no_quadro ? '' : ' · não está mais na loja'}`}
            inicial={v?.campo ?? ''}
            fixa={pilar.fixa}
            podeEditar={podeEditar}
            aoGravar={(meta, voltar) =>
              salvar.mutate(
                { setor: loja, colaborador: l.id, pilar: pilar.chave, meta, competencia: metas.competencia },
                {
                  onSuccess: (r) => setConta({ soma: r.soma, situacao: r.situacao, falta: r.falta, sobra: r.sobra }),
                  onError: (e) => {
                    voltar();
                    Alert.alert('Quadro de HC', mensagemDoErro(e));
                  },
                },
              )
            }
          />
        );
      })}
    </View>
  );
}

function CampoMetaDoMes({ rotulo, inicial, fixa, podeEditar, aoGravar }: { rotulo: string; inicial: string; fixa: boolean; podeEditar: boolean; aoGravar: (meta: string, voltar: () => void) => void }) {
  const [texto, setTexto] = useState(inicial);
  const [gravado, setGravado] = useState(inicial);
  return (
    <Campo
      rotulo={rotulo}
      placeholder="—"
      value={texto}
      onChangeText={setTexto}
      editable={podeEditar}
      keyboardType={fixa ? 'number-pad' : 'decimal-pad'}
      onEndEditing={() => {
        const novo = texto.trim();
        if (novo === gravado.trim()) return;
        const antes = gravado;
        setGravado(novo);
        aoGravar(novo, () => {
          setGravado(antes);
          setTexto(antes);
        });
      }}
    />
  );
}

/** Abrir vaga na loja (quadro_hc/views.py:135): cargo e observação. */
function NovaVaga({ loja, nomeLoja }: { loja: number; nomeLoja: string }) {
  const [aberta, setAberta] = useState(false);
  const [cargoLista, setCargoLista] = useState(0);
  const [cargo, setCargo] = useState('');
  const [obs, setObs] = useState('');
  const opcoes = useOpcoesQuadroHC();
  const abrir = useAbrirVaga();
  const cargos = useMemo(() => (opcoes.data?.cargos ?? []).map((c, i) => ({ id: i + 1, nome: c })), [opcoes.data]);
  const escolhido = cargo.trim() || (cargoLista ? (opcoes.data?.cargos[cargoLista - 1] ?? '') : '');

  function salvar() {
    abrir.mutate(
      { setor: loja, cargo: escolhido, observacao: obs.trim() },
      {
        onSuccess: (r) => {
          setAberta(false);
          setCargo('');
          setCargoLista(0);
          setObs('');
          Alert.alert('Quadro de HC', r.msg ?? 'Vaga aberta.');
        },
      },
    );
  }

  return (
    <>
      <Botao titulo="Abrir vaga" variante="secundario" tamanho="sm" icone="person-add-outline" onPress={() => setAberta(true)} />
      <Folha aberta={aberta} titulo={`Abrir vaga na ${nomeLoja}`} aoFechar={() => setAberta(false)}>
        <ScrollView contentContainerStyle={{ padding: 20, gap: 14 }} keyboardShouldPersistTaps="handled">
          <Seletor rotulo="Cargo" placeholder="Escolha o cargo" itens={cargos} valor={cargoLista || null} aoEscolher={setCargoLista} carregando={opcoes.isPending} />
          <Campo rotulo="Ou escreva o cargo" placeholder="Ex.: CONSULTOR DE VENDAS" value={cargo} onChangeText={setCargo} autoCapitalize="characters" maxLength={100} />
          <Campo rotulo="Observação" placeholder="Opcional" value={obs} onChangeText={setObs} maxLength={300} />
          {abrir.isError ? (
            <Texto variante="legenda" tom="perigo">
              {mensagemDoErro(abrir.error)}
            </Texto>
          ) : null}
          <Botao titulo="Abrir vaga" icone="checkmark" desativado={!escolhido} carregando={abrir.isPending} onPress={salvar} />
        </ScrollView>
      </Folha>
    </>
  );
}
