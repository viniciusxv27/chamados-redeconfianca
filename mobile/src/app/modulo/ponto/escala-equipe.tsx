/**
 * Escala da loja (/ponto/escala/ do portal, para quem monta): a grade da semana de quem a pessoa
 * escala, o editor da semana de cada colaborador (a view escala_salvar) e "Replicar semana passada"
 * (a view escala_replicar). Quem pode é a regra da web (escala.pode_gerenciar).
 * Pessoas sem cadastro (só o nome) aparecem à parte e podem ser atreladas a um usuário PADRÃO do setor
 * delas (a view escala_avulsa_atrelar); os dias delas se editam na web.
 */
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
import { mensagemDoErro } from '@/services/api';
import type { DiaParaSalvar, EscalaEquipe as Dados, TipoDiaEscala } from '@/services/modulos/ponto';
import { useCores } from '@/providers/tema';

type Linha = Dados['linhas'][number];
type SemCadastro = NonNullable<Dados['sem_cadastro']>[number];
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
  const cores = useCores();
  const [inicio, setInicio] = useState('');
  const [setor, setSetor] = useState('');
  const { data, isPending, isError, error, refetch, isRefetching } = useEscalaEquipe(inicio, setor);
  const salvar = useSalvarEscala();
  const replicar = useReplicarEscala();
  const [editando, setEditando] = useState<{ linha: Linha; dias: DiaEditado[] } | null>(null);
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

  function abrir(l: Linha) {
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
      { inicio: data.semana_inicio, colaborador: editando.linha.colaborador.id, setor, dias },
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
    <TelaModulo titulo="Escala da loja" subtitulo="Monte a semana de quem você escala" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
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
          {data.abaixo_da_meta ? <Faixa icone="alert-circle-outline" texto={`${data.abaixo_da_meta} colaborador(es) abaixo de ${data.horas_meta}h na semana.`} cor={estado.alerta} /> : null}
          <Botao titulo="Replicar semana passada" icone="copy-outline" variante="secundario" carregando={replicar.isPending} onPress={replicarSemana} />
          {data.linhas.length ? (
            data.linhas.map((l, i) => (
              <Entrada key={l.colaborador.id} indice={i < 8 ? i : 0}>
                <Cartao onPress={() => abrir(l)} acessibilidade={`Editar a escala de ${l.colaborador.nome}`} style={{ padding: 14, gap: 8 }}>
                  <View className="flex-row items-center gap-2">
                    <View className="flex-1">
                      <Texto variante="corpoForte" numberOfLines={1}>
                        {l.colaborador.nome}
                      </Texto>
                      {l.colaborador.setor ? (
                        <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                          {l.colaborador.setor}
                        </Texto>
                      ) : null}
                    </View>
                    <Selo texto={`${l.horas.toFixed(1).replace('.', ',')}h`} cor={l.abaixo ? estado.alerta : estado.sucesso} />
                  </View>
                  <View className="flex-row flex-wrap gap-x-3 gap-y-1">
                    {l.celulas.map((c, j) => (
                      <Texto key={c.data} variante="legenda" tom={c.tipo === 'FOLGA' || c.tipo === 'FERIADO' ? 'fraco' : 'suave'}>
                        <Texto variante="legenda" style={{ fontFamily: fontes.seminegrito, color: cores.texto }}>
                          {data.dias[j]?.nome}
                        </Texto>{' '}
                        {resumoCelula(c)}
                      </Texto>
                    ))}
                  </View>
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="people-outline" titulo="Ninguém para escalar" texto="Os colaboradores PADRÃO do seu setor aparecem aqui." />
          )}
          {data.sem_cadastro?.length ? (
            <View className="gap-3">
              <Texto variante="rotulo" tom="fraco">
                SEM CADASTRO NO PORTAL
              </Texto>
              {data.sem_cadastro.map((p) => (
                <Cartao key={p.id} style={{ padding: 14, gap: 8 }}>
                  <View className="flex-row items-center gap-2">
                    <View className="flex-1">
                      <Texto variante="corpoForte" numberOfLines={1}>
                        {p.nome}
                      </Texto>
                      <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                        {[p.setor, 'sem cadastro'].filter(Boolean).join(' · ')}
                      </Texto>
                    </View>
                    <Selo texto={`${p.horas.toFixed(1).replace('.', ',')}h`} cor={p.abaixo ? estado.alerta : estado.sucesso} />
                  </View>
                  <View className="flex-row flex-wrap gap-x-3 gap-y-1">
                    {p.celulas.map((c, j) => (
                      <Texto key={c.data} variante="legenda" tom={c.tipo === 'FOLGA' || c.tipo === 'FERIADO' ? 'fraco' : 'suave'}>
                        <Texto variante="legenda" style={{ fontFamily: fontes.seminegrito, color: cores.texto }}>
                          {data.dias[j]?.nome}
                        </Texto>{' '}
                        {resumoCelula(c)}
                      </Texto>
                    ))}
                  </View>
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
                  ) : (
                    <Texto variante="legenda" tom="fraco">
                      Nenhum usuário PADRÃO no setor dela para atrelar.
                    </Texto>
                  )}
                </Cartao>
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

      <Folha aberta={!!editando} titulo={editando ? `Escala · ${editando.linha.colaborador.nome}` : 'Escala'} aoFechar={() => setEditando(null)}>
        {editando ? (
          <>
            <Botao titulo="Copiar a segunda para terça a sexta" variante="fantasma" tamanho="sm" icone="copy-outline" onPress={copiarSegunda} />
            <View style={{ maxHeight: 420 }}>
              <EditorDias dias={editando.dias} mudar={mudar} />
            </View>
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

