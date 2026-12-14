/**
 * Escala da semana (/ponto/escala/ do portal): a grade das lojas que a pessoa vê, pela regra única da web
 * (09/12/2026). Quem só tem "ver" enxerga sem editar; cada linha diz se edita. Editor da semana (a view
 * escala_salvar), "Replicar semana passada" (escala_replicar), grupo de cada pessoa (cor, meta pela carga do
 * grupo), GG/GO, alertas automáticos (loja descoberta, uma pessoa só, mais de 8h24, 7 dias sem folga, carga),
 * gerência de folga hoje ("não acionar"), sinalizações do DP com "Já corrigi" e os pedidos ao DP da semana.
 * Pessoas sem cadastro (só o nome) aparecem à parte: os dias se editam aqui e dá para atrelar a um usuário PADRÃO.
 */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { CampoHora, EscolhaEmChips } from '@/components/modulos/ponto/campos';
import { Folha } from '@/components/modulos/ponto/folha';
import { NavegaPeriodo, SeletorTexto } from '@/components/modulos/ponto/gestao';
import { dataCurta, Faixa } from '@/components/modulos/ponto/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { Botao, Cartao, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado, fontes } from '@/constants/theme';
import { Seletor } from '@/components/ui/seletor';
import { useAtrelarSemCadastro, useEscalaEquipe, useReplicarEscala, useSalvarEscala } from '@/hooks/modulos/ponto';
import { useSinalizacaoCorrigida } from '@/hooks/modulos/ponto-escala';
import { mensagemDoErro } from '@/services/api';
import type { DiaParaSalvar, EscalaEquipe as Dados, LinhaEscalaBase, TipoDiaEscala } from '@/services/modulos/ponto';
import { useCores } from '@/providers/tema';
import { horasTexto } from '@/utils/calendario-escala';

type Linha = Dados['linhas'][number];
type SemCadastro = NonNullable<Dados['sem_cadastro']>[number];
type Editavel = { titulo: string; carga?: Linha['carga']; colaborador?: number; avulsa?: number; celulas: Linha['celulas'] };

const COR_NIVEL: Record<string, string> = { alto: estado.perigo, medio: estado.alerta, baixo: estado.info };
type DiaEditado = { data: string; nome: string; tipo: TipoDiaEscala | ''; entrada: string; saida_almoco: string; volta_almoco: string; saida: string };

const TIPOS = [
  { valor: '', rotulo: 'Vazio' },
  { valor: 'TRABALHO', rotulo: 'Trabalho' },
  { valor: 'FOLGA', rotulo: 'Folga' },
  { valor: 'FERIADO', rotulo: 'Feriado' },
];

function resumoCelula(c: Linha['celulas'][number]) {
  if (c.tipo === 'FOLGA') return 'Folga';
  if (c.tipo === 'FERIADO') return 'Feriado';
  if (!c.entrada && !c.saida) return '—';
  return `${c.entrada ?? '?'}–${c.saida ?? '?'}`;
}

export default function EscalaDaEquipe() {
  // O calendário dos grupos abre a semana e a loja que estavam na tela.
  const p = useLocalSearchParams<{ inicio?: string; setor?: string }>();
  const [inicio, setInicio] = useState(p.inicio ?? '');
  const [setor, setSetor] = useState(p.setor ?? '');
  const { data, isPending, isError, error, refetch, isRefetching } = useEscalaEquipe(inicio, setor);
  const salvar = useSalvarEscala();
  const replicar = useReplicarEscala();
  const [editando, setEditando] = useState<{ linha: Editavel; dias: DiaEditado[] } | null>(null);
  const corrigida = useSinalizacaoCorrigida();
  const [erro, setErro] = useState<string | null>(null);
  const atrelar = useAtrelarSemCadastro();
  const [atrelando, setAtrelando] = useState<SemCadastro | null>(null);
  const [usuario, setUsuario] = useState<number | null>(null);

  function confirmarAtrelar() {
    if (!atrelando || !usuario) return;
    const alvo = atrelando.atrelar.find((u) => u.id === usuario);
    Alert.alert('Atrelar a um usuário?', `Todas as semanas de ${atrelando.nome} passam para o cadastro de ${alvo?.nome ?? 'quem você escolheu'}. O que já estava preenchido no cadastro fica.`, [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Atrelar',
        onPress: () =>
          atrelar.mutate(
            { id: atrelando.id, usuario, setor },
            {
              onSuccess: (r) => {
                setAtrelando(null);
                setUsuario(null);
                Alert.alert('Escala', r.mensagem);
              },
              onError: (e) => Alert.alert('Não deu para atrelar', mensagemDoErro(e)),
            },
          ),
      },
    ]);
  }

  function abrir(l: Editavel) {
    if (!data) return;
    setErro(null);
    setEditando({
      linha: l,
      dias: l.celulas.map((c, i) => ({
        data: c.data,
        nome: data.dias[i]?.nome ?? '',
        tipo: c.tipo ?? (c.entrada || c.saida ? 'TRABALHO' : ''),
        entrada: c.entrada ?? '',
        saida_almoco: c.saida_almoco ?? '',
        volta_almoco: c.volta_almoco ?? '',
        saida: c.saida ?? '',
      })),
    });
  }

  function mudar(i: number, campo: keyof DiaEditado, valor: string) {
    if (!editando) return;
    const dias = editando.dias.map((d, j) => (j === i ? { ...d, [campo]: valor } : d));
    setEditando({ ...editando, dias });
  }

  function copiarSegunda() {
    if (!editando) return;
    const seg = editando.dias[0];
    setEditando({ ...editando, dias: editando.dias.map((d, i) => (i > 0 && i < 5 ? { ...d, tipo: seg.tipo, entrada: seg.entrada, saida_almoco: seg.saida_almoco, volta_almoco: seg.volta_almoco, saida: seg.saida } : d)) });
  }

  function gravar() {
    if (!editando || !data) return;
    const ruim = editando.dias.find((d) => d.tipo === 'TRABALHO' && [d.entrada, d.saida_almoco, d.volta_almoco, d.saida].some((h) => h && !/^\d{2}:\d{2}$/.test(h)));
    if (ruim) {
      setErro(`Confira os horários de ${ruim.nome} (HH:MM).`);
      return;
    }
    const dias: DiaParaSalvar[] = editando.dias.map((d) =>
      d.tipo === 'TRABALHO' ? { data: d.data, tipo: 'TRABALHO', entrada: d.entrada, saida_almoco: d.saida_almoco, volta_almoco: d.volta_almoco, saida: d.saida } : { data: d.data, tipo: d.tipo },
    );
    salvar.mutate(
      { inicio: data.semana_inicio, colaborador: editando.linha.colaborador, avulsa: editando.linha.avulsa, setor, dias },
      {
        onSuccess: (r) => {
          setEditando(null);
          Alert.alert('Escala', r.mensagem);
        },
        onError: (e) => setErro(mensagemDoErro(e)),
      },
    );
  }

  function replicarSemana() {
    if (!data) return;
    Alert.alert(
      'Replicar a semana passada?',
      `Quem tinha escala na semana de ${dataCurta(data.anterior)} fica com a mesma escala nesta semana (${dataCurta(data.semana_inicio)} a ${dataCurta(data.semana_fim)}).${setor ? ' Só o setor filtrado.' : ''}`,
      [
        { text: 'Voltar', style: 'cancel' },
        {
          text: 'Replicar',
          onPress: () =>
            replicar.mutate(
              { inicio: data.semana_inicio, setor },
              { onSuccess: (r) => Alert.alert('Escala', r.mensagem), onError: (e) => Alert.alert('Não deu para replicar', mensagemDoErro(e)) },
            ),
        },
      ],
    );
  }

  return (
    <TelaModulo titulo="Escala da semana" subtitulo={data && !data.pode_editar ? 'Você vê a escala das lojas liberadas' : 'Monte a semana de quem você escala'} carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <NavegaPeriodo
            rotulo={`${dataCurta(data.semana_inicio)} a ${dataCurta(data.semana_fim, true)}`}
            detalhe={data.hoje >= data.semana_inicio && data.hoje <= data.semana_fim ? 'Esta semana' : undefined}
            aoVoltar={() => setInicio(data.anterior)}
            aoAvancar={() => setInicio(data.proxima)}
          />
          {data.setores.length > 1 ? (
            <SeletorTexto rotulo="Setor" opcoes={data.setores.map((s) => ({ valor: String(s.id), nome: s.nome }))} valor={setor} aoEscolher={setSetor} todos="Todos os meus setores" />
          ) : null}
          <Topo
            dados={data}
            corrigindo={corrigida.isPending}
            aoCorrigir={(id) =>
              corrigida.mutate(id, { onSuccess: (r) => Alert.alert('Escala', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })
            }
          />
          {data.pode_editar ? <Botao titulo="Replicar semana passada" icone="copy-outline" variante="secundario" carregando={replicar.isPending} onPress={replicarSemana} /> : null}
          {data.linhas.length ? (
            data.linhas.map((l, i) => (
              <Entrada key={l.colaborador.id} indice={i < 8 ? i : 0}>
                <CartaoLinha
                  linha={l}
                  nome={l.colaborador.nome}
                  detalhe={l.colaborador.setor}
                  dias={data.dias}
                  aoEditar={l.editavel ? () => abrir({ titulo: l.colaborador.nome, colaborador: l.colaborador.id, carga: l.carga, celulas: l.celulas }) : undefined}
                />
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="people-outline" titulo="Ninguém na escala" texto="Os colaboradores das lojas que você vê aparecem aqui." />
          )}
          {data.sem_cadastro?.length ? (
            <View className="gap-3">
              <Texto variante="rotulo" tom="fraco">
                SEM CADASTRO NO PORTAL
              </Texto>
              {data.sem_cadastro.map((p) => (
                <View key={p.id} className="gap-2">
                  <CartaoLinha
                    linha={p}
                    nome={p.nome}
                    detalhe={[p.setor, 'sem cadastro'].filter(Boolean).join(' · ')}
                    dias={data.dias}
                    aoEditar={p.editavel ? () => abrir({ titulo: p.nome, avulsa: p.id, carga: p.carga, celulas: p.celulas }) : undefined}
                  />
                  {p.atrelar.length ? (
                    <Botao
                      titulo="Atrelar a um usuário"
                      icone="link-outline"
                      variante="secundario"
                      tamanho="sm"
                      onPress={() => {
                        setUsuario(null);
                        setAtrelando(p);
                      }}
                    />
                  ) : p.editavel ? (
                    <Texto variante="legenda" tom="fraco">
                      Nenhum usuário PADRÃO no setor dela para atrelar.
                    </Texto>
                  ) : null}
                </View>
              ))}
            </View>
          ) : null}
        </>
      ) : null}

      <Folha aberta={!!atrelando} titulo={atrelando ? `Atrelar · ${atrelando.nome}` : 'Atrelar'} aoFechar={() => setAtrelando(null)}>
        {atrelando ? (
          <>
            <Texto variante="legenda" tom="suave">
              {`Só usuários PADRÃO de ${atrelando.setor ?? 'setor dela'}. Todas as semanas desta pessoa passam para o cadastro escolhido.`}
            </Texto>
            <Seletor rotulo="Usuário do portal" placeholder="Escolha o usuário" itens={atrelando.atrelar} valor={usuario} aoEscolher={setUsuario} />
            <Botao titulo="Atrelar" icone="link-outline" desativado={!usuario} carregando={atrelar.isPending} onPress={confirmarAtrelar} />
          </>
        ) : null}
      </Folha>

      <Folha aberta={!!editando} titulo={editando ? `Escala · ${editando.linha.titulo}` : 'Escala'} aoFechar={() => setEditando(null)}>
        {editando ? (
          <>
            <Botao titulo="Copiar a segunda para terça a sexta" variante="fantasma" tamanho="sm" icone="copy-outline" onPress={copiarSegunda} />
            <View style={{ maxHeight: 420 }}>
              <EditorDias dias={editando.dias} mudar={mudar} />
            </View>
            <ContaDaSemana dias={editando.dias} carga={editando.linha.carga} />
            {erro ? (
              <Texto variante="legenda" tom="perigo">
                {erro}
              </Texto>
            ) : null}
            <Botao titulo="Salvar a semana" icone="save-outline" carregando={salvar.isPending} onPress={gravar} />
          </>
        ) : null}
      </Folha>
    </TelaModulo>
  );
}

const minutosDeHora = (h: string) => (/^\d{2}:\d{2}$/.test(h) ? Number(h.slice(0, 2)) * 60 + Number(h.slice(3)) : null);

/** O total digitado contra a carga exata da loja (a conta que vale é a do servidor, que recusa quem fica fora). */
function ContaDaSemana({ dias, carga }: { dias: DiaEditado[]; carga?: Linha['carga'] }) {
  const total = dias.reduce((s, d) => {
    const [e, sa, va, sd] = [d.entrada, d.saida_almoco, d.volta_almoco, d.saida].map(minutosDeHora);
    if (d.tipo !== 'TRABALHO' || e == null || sd == null) return s;
    return s + (sd < e ? sd + 1440 : sd) - e - (sa != null && va != null && va > sa ? va - sa : 0);
  }, 0);
  if (!carga) return <Texto variante="legenda" tom="suave">{`Total da semana: ${horasTxt(total / 60)}`}</Texto>;
  const uteis = dias.slice(0, 6);
  const marcados = uteis.filter((d) => d.tipo === 'FERIADO').length;
  const folgas = uteis.filter((d) => d.tipo === 'FOLGA' && carga.feriados.includes(d.data)).length;
  const aceitas = Array.from({ length: marcados + folgas + 1 }, (_, k) => carga.base - k * carga.credito);
  const meta = aceitas.includes(total) ? total : carga.base - marcados * carga.credito;
  const dif = total - meta;
  return (
    <Texto variante="legenda" tom={dif ? 'perigo' : 'sucesso'}>
      {`${horasTexto(total)} de ${horasTexto(meta)} da loja (${carga.uf})${dif ? `: ${dif > 0 ? 'sobram' : 'faltam'} ${horasTexto(Math.abs(dif))}` : ': certo'}`}
    </Texto>
  );
}

function EditorDias({ dias, mudar }: { dias: DiaEditado[]; mudar: (i: number, campo: keyof DiaEditado, valor: string) => void }) {
  return (
    <ScrollView contentContainerStyle={{ gap: 14 }} keyboardShouldPersistTaps="handled">
      {dias.map((d, i) => (
        <View key={d.data} className="gap-2">
          <EscolhaEmChips rotulo={`${d.nome} · ${dataCurta(d.data)}`} opcoes={TIPOS} valor={d.tipo} aoEscolher={(v) => mudar(i, 'tipo', v)} />
          {d.tipo === 'TRABALHO' ? (
            <View className="flex-row flex-wrap gap-2">
              {(['entrada', 'saida_almoco', 'volta_almoco', 'saida'] as const).map((campo) => (
                <View key={campo} style={{ flexBasis: '47%', flexGrow: 1 }}>
                  <CampoHora
                    rotulo={{ entrada: 'Entrada', saida_almoco: 'Saída almoço', volta_almoco: 'Volta almoço', saida: 'Saída' }[campo]}
                    valor={d[campo]}
                    aoMudar={(v) => mudar(i, campo, v)}
                  />
                </View>
              ))}
            </View>
          ) : null}
        </View>
      ))}
    </ScrollView>
  );
}


function horasTxt(h: number) {
  return `${h.toFixed(1).replace('.', ',').replace(',0', '')}h`;
}

/** Placar, alertas da semana, gerência de folga hoje, sinalizações do DP e pedidos ao DP. */
function Topo({ dados, corrigindo, aoCorrigir }: { dados: Dados; corrigindo: boolean; aoCorrigir: (id: number) => void }) {
  const total = dados.alertas_resumo.total ?? 0;
  return (
    <View className="gap-3">
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={`${dados.na_meta} na meta (${dados.pct_na_meta}%)`} cor={dados.abaixo_da_meta ? estado.alerta : estado.sucesso} />
        {dados.vindas_do_grupo ? <Selo texto={`${dados.vindas_do_grupo} vindas do grupo`} cor={estado.info} /> : null}
        {dados.pedidos_dp_semana ? <Selo texto={`${dados.pedidos_dp_semana} pedido(s) ao DP`} cor="#8B5CF6" /> : null}
        {total ? <Selo texto={`${total} alerta(s)`} cor={estado.perigo} /> : <Selo texto="Sem alertas" cor={estado.sucesso} />}
      </View>
      {total ? (
        <View className="flex-row flex-wrap gap-2">
          {Object.entries(dados.alertas_tipos)
            .filter(([k]) => dados.alertas_resumo[k])
            .map(([k, rotulo]) => (
              <Selo key={k} texto={`${rotulo}: ${dados.alertas_resumo[k]}`} cor={k === 'carga' ? estado.alerta : estado.perigo} ponto={false} />
            ))}
        </View>
      ) : null}
      {!dados.alertas_tem_horario && dados.linhas.length ? (
        <Texto variante="legenda" tom="fraco">
          Sem o horário da loja cadastrado, os alertas de loja descoberta e de uma pessoa só não aparecem.
        </Texto>
      ) : null}
      {dados.gerencia_de_folga.length ? (
        <Faixa icone="moon-outline" texto={`De folga hoje (não acionar): ${dados.gerencia_de_folga.map((g) => `${g.nome} (${g.papel})`).join(', ')}`} cor="#8B5CF6" />
      ) : null}
      {dados.so_ver_algumas ? (
        <Texto variante="legenda" tom="fraco">
          Algumas linhas são só para ver: você edita apenas as lojas liberadas para você.
        </Texto>
      ) : null}
      {dados.sinalizacoes.map((s) => (
        <Cartao key={s.id} style={{ padding: 14, gap: 8, borderLeftWidth: 4, borderLeftColor: estado.perigo }}>
          <Texto variante="corpoForte">{`O DP pediu correção${s.setor ? ` · ${s.setor}` : ''}`}</Texto>
          <Texto variante="corpo">{s.texto}</Texto>
          {s.por ? (
            <Texto variante="legenda" tom="fraco">
              {s.por}
            </Texto>
          ) : null}
          {s.pode_corrigir ? <Botao titulo="Já corrigi" icone="checkmark-done-outline" variante="secundario" tamanho="sm" carregando={corrigindo} onPress={() => aoCorrigir(s.id)} /> : null}
        </Cartao>
      ))}
    </View>
  );
}

/** Uma linha da grade: pessoa, papel, grupo (cor), horas x meta, os 7 dias e os alertas. */
function CartaoLinha({ linha, nome, detalhe, dias, aoEditar }: { linha: LinhaEscalaBase; nome: string; detalhe?: string | null; dias: Dados['dias']; aoEditar?: () => void }) {
  const cores = useCores();
  return (
    <Cartao onPress={aoEditar} acessibilidade={aoEditar ? `Editar a escala de ${nome}` : `Escala de ${nome}`} style={{ padding: 14, gap: 8, borderLeftWidth: linha.cor ? 4 : 0, borderLeftColor: linha.cor ?? 'transparent' }}>
      <View className="flex-row items-center gap-2">
        <View className="flex-1">
          <View className="flex-row items-center gap-2">
            <Texto variante="corpoForte" numberOfLines={1} style={{ flexShrink: 1 }}>
              {nome}
            </Texto>
            {linha.papel ? <Selo texto={linha.papel} cor="#8B5CF6" ponto={false} /> : null}
          </View>
          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
            {[detalhe, linha.grupo ? `grupo ${linha.grupo}${linha.do_grupo ? ' (do grupo)' : ''}` : null, aoEditar ? null : 'só ver'].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        <Selo texto={`${horasTxt(linha.horas)} / ${horasTxt(linha.horas_meta)}`} cor={(linha.fora ?? linha.abaixo) ? estado.alerta : estado.sucesso} />
      </View>
      <View className="flex-row flex-wrap gap-x-3 gap-y-1">
        {linha.celulas.map((c, j) => (
          <Texto key={c.data} variante="legenda" tom={c.tipo === 'FOLGA' || c.tipo === 'FERIADO' ? 'fraco' : 'suave'} style={c.alerta ? { color: estado.perigo } : undefined}>
            <Texto variante="legenda" style={{ fontFamily: fontes.seminegrito, color: c.alerta ? estado.perigo : cores.texto }}>
              {dias[j]?.nome}
            </Texto>{' '}
            {resumoCelula(c)}
          </Texto>
        ))}
      </View>
      {linha.alertas.slice(0, 3).map((a, i) => (
        <Texto key={`${a.tipo}-${i}`} variante="legenda" style={{ color: COR_NIVEL[a.nivel] ?? estado.alerta }}>
          {`• ${a.texto}`}
        </Texto>
      ))}
    </Cartao>
  );
}
