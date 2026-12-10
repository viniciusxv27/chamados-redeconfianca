/**
 * Painel do Plano de Carreira (/progresso/painel/, só SUPERADMIN): liberar/esconder do comercial,
 * pedidos de promoção (promover ou "ainda não" com parecer), os consultores do Quadro de HC com o
 * último retrato, o resultado do comissionamento ("Atualizar agora") e as trilhas da Formação.
 * Tudo pelas views do portal.
 */
import { useQuery } from '@tanstack/react-query';
import * as Haptics from 'expo-haptics';
import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert, Platform, Switch, View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { COR_SITUACAO, DecidirPedido } from '@/components/modulos/progresso/jornada';
import { Botao, Campo, Cartao, Entrada, EstadoVazio, Icone, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useAtualizarResultado, useDecidirPedido, useLiberarProgresso, usePainelProgresso, useTrilhasProgresso } from '@/hooks/modulos/progresso';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { type Painel, progresso } from '@/services/modulos/progresso';
import { dataHora } from '@/utils/formatar';

function vibrar() {
  if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
}

/** "Calcular todos" (08/12/2026): a jornada de todos os consultores numa thread do servidor, com o andamento. */
function CalculoTodos({ painel, aoTerminar }: { painel: Painel; aoTerminar: () => void }) {
  const [disparado, setDisparado] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const rodandoNoPainel = Boolean(painel.calculo?.rodando);
  const andamento = useQuery({
    queryKey: ['m', 'progresso', 'calculo'],
    queryFn: progresso.andamentoCalculo,
    enabled: rodandoNoPainel || disparado,
    refetchInterval: (q) => (q.state.data && !q.state.data.rodando ? false : 3000),
  });
  const atual = andamento.data ?? painel.calculo;
  const rodando = Boolean(atual?.rodando);
  const [viuRodando, setViuRodando] = useState(false);
  if (rodando && !viuRodando) setViuRodando(true);
  if (!rodando && viuRodando) {
    setViuRodando(false);
    setDisparado(false);
    aoTerminar();
  }
  async function calcular() {
    setEnviando(true);
    try {
      await progresso.calcularTodos();
      setDisparado(true);
      vibrar();
    } catch (e) {
      Alert.alert('Não deu certo', mensagemDoErro(e));
    } finally {
      setEnviando(false);
    }
  }
  return (
    <Cartao style={{ padding: 16, gap: 8 }}>
      <Texto variante="corpoForte">Jornada de todos</Texto>
      <Texto variante="legenda" tom="fraco">
        {rodando
          ? `Calculando… ${atual?.feitos ?? 0} de ${atual?.total || '?'} consultores.`
          : painel.calculado_em
            ? `Todos calculados (o mais antigo em ${dataHora(painel.calculado_em)}).`
            : 'Há consultor sem cálculo ou com cálculo de outro dia.'}
      </Texto>
      <Botao titulo="Calcular todos" variante="secundario" icone="calculator-outline" carregando={enviando || rodando} onPress={() => void calcular()} />
    </Cartao>
  );
}

function Trilhas({ painel }: { painel: Painel }) {
  const cores = useCores();
  const salvar = useTrilhasProgresso();
  const [escolhidas, setEscolhidas] = useState<Set<number> | null>(null);
  const marcadas = escolhidas ?? new Set(painel.trilhas.filter((t) => t.escolhida).map((t) => t.id));

  function alternar(id: number) {
    const novo = new Set(marcadas);
    if (novo.has(id)) novo.delete(id);
    else novo.add(id);
    setEscolhidas(novo);
  }

  return (
    <Cartao style={{ padding: 16, gap: 10 }}>
      <Texto variante="titulo3">Trilhas da Formação</Texto>
      <Texto variante="legenda" tom="suave">
        “Trilha do consultor e formação de responsável de loja”: marque as trilhas que contam.
      </Texto>
      {painel.trilhas.length ? (
        painel.trilhas.map((t) => (
          <View key={t.id} className="flex-row items-center gap-3" style={{ paddingVertical: 4 }}>
            <Switch value={marcadas.has(t.id)} onValueChange={() => alternar(t.id)} trackColor={{ true: marca[500], false: cores.superficie3 }} accessibilityLabel={t.nome} />
            <Texto variante="corpo" className="flex-1">
              {t.nome}
            </Texto>
          </View>
        ))
      ) : (
        <Texto variante="legenda" tom="fraco">
          Nenhuma trilha cadastrada.
        </Texto>
      )}
      <Botao
        titulo="Salvar trilhas"
        variante="secundario"
        icone="checkmark"
        desativado={escolhidas == null}
        carregando={salvar.isPending}
        onPress={() => salvar.mutate([...marcadas], { onSuccess: (r) => (vibrar(), setEscolhidas(null), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })}
      />
    </Cartao>
  );
}

export default function PainelCarreira() {
  const cores = useCores();
  const { data, isPending, error, refetch, isRefetching } = usePainelProgresso();
  const liberar = useLiberarProgresso();
  const resultado = useAtualizarResultado();
  const decidir = useDecidirPedido();
  const [busca, setBusca] = useState('');
  const [verDecididos, setVerDecididos] = useState(false);
  const termo = busca.trim().toLowerCase();
  const pessoas = (data?.pessoas ?? []).filter((p) => !termo || `${p.nome ?? ''} ${p.setor ?? ''}`.toLowerCase().includes(termo));

  function alternarLiberado() {
    if (!data) return;
    const vai = !data.liberado;
    Alert.alert(vai ? 'Liberar o Plano de Carreira para todo o comercial?' : 'Esconder o Plano de Carreira dos consultores?', undefined, [
      { text: 'Cancelar', style: 'cancel' },
      { text: vai ? 'Liberar' : 'Esconder', onPress: () => liberar.mutate(vai, { onSuccess: (r) => (vibrar(), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <TelaModulo titulo="Painel do Plano de Carreira" subtitulo="O caminho do consultor até Pleno" esqueleto="painel" carregando={isPending} erro={data ? undefined : error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data ? (
        <>
          <Cartao style={{ padding: 16, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
            <View className="flex-1">
              <Texto variante="corpoForte">{data.liberado ? 'Liberado para o comercial' : 'Só o SUPERADMIN vê'}</Texto>
              <Texto variante="legenda" tom="suave">
                {data.liberado ? 'Os consultores veem “Plano de Carreira” no menu e no app.' : 'Libere quando quiser mostrar aos consultores.'}
              </Texto>
            </View>
            <Switch value={data.liberado} onValueChange={alternarLiberado} disabled={liberar.isPending} trackColor={{ true: estado.sucesso, false: cores.superficie3 }} accessibilityLabel="Liberado para o comercial" />
          </Cartao>

          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Consultores no quadro de HC" valor={String(data.pessoas.length)} icone="people-outline" cor={marca[500]} />
            <Indicador rotulo="Pedidos em análise" valor={String(data.pedidos.length)} icone="paper-plane-outline" cor={estado.info} />
            <Indicador rotulo="Trilhas da Formação" valor={String(data.trilhas.filter((t) => t.escolhida).length)} icone="school-outline" cor="#EC4899" />
            {data.visao ? (
              <>
                <Indicador rotulo="Perto de subir (faltam até 2)" valor={String(data.visao.resumo.perto)} icone="rocket-outline" cor={estado.alerta} />
                <Indicador rotulo="Cumpriram os 7" valor={String(data.visao.resumo.concluiu)} icone="trophy-outline" cor={estado.sucesso} />
                <Indicador rotulo="Média de requisitos" valor={`${String(data.visao.resumo.media).replace('.', ',')} de 7`} icone="stats-chart-outline" cor={estado.info} />
              </>
            ) : null}
          </View>

          {data.visao?.gargalos.length && data.visao.resumo.calculados ? (
            <Cartao style={{ padding: 16, gap: 10 }}>
              <Texto variante="corpoForte">Gargalos da equipe</Texto>
              <Texto variante="legenda" tom="suave">
                Quantos já cumprem cada requisito (do que mais trava para o que menos trava).
              </Texto>
              {data.visao.gargalos.map((g) => (
                <View key={g.titulo} className="gap-1">
                  <View className="flex-row justify-between">
                    <Texto variante="legenda">{g.titulo}</Texto>
                    <Texto variante="legenda" tom="suave">{`${g.ok} de ${g.com} · ${g.pct}%`}</Texto>
                  </View>
                  <View style={{ height: 6, borderRadius: 3, backgroundColor: cores.superficie3, overflow: 'hidden' }}>
                    <View style={{ width: `${g.pct}%`, height: 6, backgroundColor: g.cor }} />
                  </View>
                </View>
              ))}
            </Cartao>
          ) : null}

          <Texto variante="titulo3">Pedidos de promoção</Texto>
          {data.pedidos.length ? (
            data.pedidos.map((p) => (
              <Cartao key={p.id} style={{ padding: 16, gap: 10 }}>
                <View className="flex-row items-center gap-2">
                  <View className="flex-1">
                    <Texto variante="corpoForte">{p.pessoa ?? '—'}</Texto>
                    <Texto variante="legenda" tom="fraco">
                      {p.setor ?? '—'} · desde {dataHora(p.criado_em).split(' ')[0]}
                    </Texto>
                  </View>
                  <Botao titulo="Ver jornada" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => router.push({ pathname: '/modulo/progresso/pessoa/[id]', params: { id: String(p.pessoa_id) } } as unknown as Href)} />
                </View>
                <DecidirPedido
                  pedido={p}
                  nome={p.pessoa ?? ''}
                  ocupado={decidir.isPending}
                  aoDecidir={(decisao, parecer) =>
                    decidir.mutate({ pedido: p.id, decisao, parecer }, { onSuccess: (r) => (vibrar(), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })
                  }
                />
              </Cartao>
            ))
          ) : (
            <EstadoVazio icone="checkmark-done-outline" titulo="Nenhum pedido esperando decisão" />
          )}
          {data.decididos.length ? (
            <Cartao style={{ padding: 14, gap: 8 }}>
              <Botao titulo={verDecididos ? 'Esconder decisões recentes' : `Decisões recentes (${data.decididos.length})`} variante="fantasma" tamanho="sm" onPress={() => setVerDecididos(!verDecididos)} />
              {verDecididos
                ? data.decididos.map((p) => (
                    <Texto key={p.id} variante="legenda" tom="suave">
                      {dataHora(p.decidido_em).split(' ')[0]} · {p.pessoa} — {p.situacao_nome}
                      {p.decidido_por ? ` (${p.decidido_por.split(' ')[0]})` : ''}
                      {p.parecer ? `: “${p.parecer.slice(0, 100)}”` : ''}
                    </Texto>
                  ))
                : null}
            </Cartao>
          ) : null}

          <Cartao style={{ padding: 16, gap: 8 }}>
            <Texto variante="titulo3">Resultado</Texto>
            <Texto variante="legenda" tom="suave">
              Média dos 7 pilares nos últimos 6 meses, do comissionamento pós-contestação. Atualiza sozinho todo dia às 6h30.
            </Texto>
            <Texto variante="legenda" tom="fraco">
              {data.resultado_em ? `Última leitura: ${dataHora(data.resultado_em)}` : 'Ainda não lido.'}
            </Texto>
            <Botao
              titulo="Atualizar agora"
              variante="secundario"
              icone="refresh"
              carregando={resultado.isPending}
              onPress={() => resultado.mutate(undefined, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })}
            />
          </Cartao>

          <CalculoTodos painel={data} aoTerminar={() => void refetch()} />

          <Texto variante="titulo3">Consultores</Texto>
          <Campo icone="search" placeholder="Filtrar por nome ou loja…" value={busca} onChangeText={setBusca} autoCorrect={false} />
          {pessoas.length ? (
            pessoas.map((p, i) => (
              <Entrada key={p.id} indice={i < 8 ? i : 0}>
                <Cartao onPress={() => router.push({ pathname: '/modulo/progresso/pessoa/[id]', params: { id: String(p.id) } } as unknown as Href)} acessibilidade={`Abrir ${p.nome ?? ''}`} style={{ padding: 14, gap: 8 }}>
                  <View className="flex-row items-center gap-2">
                    <View className="flex-1">
                      <Texto variante="corpoForte" numberOfLines={1}>
                        {p.nome ?? '—'}
                      </Texto>
                      <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                        {[p.setor, p.nivel].filter(Boolean).join(' · ')}
                      </Texto>
                    </View>
                    {p.grupo === 'perto' ? <Selo texto="Perto de subir" cor={estado.alerta} /> : p.grupo === 'concluiu' ? <Selo texto="Cumpriu os 7" cor={estado.sucesso} /> : null}
                    <Texto variante="corpoForte">{p.total ? `${p.cumpridos ?? 0}/${p.total}` : ''}</Texto>
                    <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
                  </View>
                  {p.requisitos.length ? (
                    <View className="flex-row gap-1">
                      {p.requisitos.map((r) => (
                        <View key={r.chave} accessibilityLabel={`${r.chave}: ${r.situacao}`} style={{ width: 14, height: 14, borderRadius: 4, backgroundColor: r.situacao === 'aguardando' ? cores.superficie3 : COR_SITUACAO[r.situacao] }} />
                      ))}
                    </View>
                  ) : (
                    <Texto variante="legenda" tom="fraco">
                      ainda não calculado
                    </Texto>
                  )}
                  {p.grupo === 'perto' && p.faltando?.length ? (
                    <Texto variante="legenda" tom="suave" numberOfLines={2}>
                      {`Falta: ${p.faltando.join(', ')}`}
                    </Texto>
                  ) : null}
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="people-outline" titulo="Nenhum consultor" texto={termo ? 'Nada com esse filtro.' : 'Nenhum consultor no /quadro-hc/.'} />
          )}
          <Texto variante="legenda" tom="fraco">
            Os quadradinhos são o último retrato de cada um (atualiza quando a pessoa ou você abre a jornada).
          </Texto>

          <Trilhas key={data.trilhas.map((t) => `${t.id}${t.escolhida ? 1 : 0}`).join(',')} painel={data} />
        </>
      ) : null}
    </TelaModulo>
  );
}
