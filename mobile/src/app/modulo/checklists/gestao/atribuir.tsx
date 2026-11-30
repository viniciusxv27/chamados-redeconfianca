import * as Haptics from 'expo-haptics';
import { router } from 'expo-router';
import { useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { CalendarioDatas, CampoData, Marcador, Pilulas, Resultado } from '@/components/modulos/checklists/gestao';
import { COR_CHECKLIST, Faixa, isoDoDia, somarDias } from '@/components/modulos/checklists/pecas';
import { EsqueletoBloco } from '@/components/modulos/comum';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, Cartao, EstadoErro, Icone, Pressionavel, Segmentado, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useAcaoGestao, useBuscaPessoas, useMembrosDoGrupo, useOpcoesAtribuir } from '@/hooks/modulos/checklists';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { type Agenda, checklists, type PedidoAtribuir, type PeriodoAtribuicao, type PessoaCurta } from '@/services/modulos/checklists';
import { comAlfa } from '@/utils/formatar';

/** Datas que a web põe sozinha ao escolher o tipo (templates/checklists/create_assignment.html:609-627). */
function periodoPadrao(agenda: Agenda): [string, string] {
  const hoje = new Date();
  if (agenda === 'this_week') {
    const inicio = new Date(hoje);
    inicio.setDate(hoje.getDate() - hoje.getDay());
    const iso = isoDoDia(inicio);
    return [iso, somarDias(iso, 6)];
  }
  return [isoDoDia(new Date(hoje.getFullYear(), hoje.getMonth(), 1)), isoDoDia(new Date(hoje.getFullYear(), hoje.getMonth() + 1, 0))];
}

/** Atribuir checklist (create_assignment da web): modelos, para quem, quando e em que turno. */
export default function Atribuir() {
  const consulta = useOpcoesAtribuir();
  const cores = useCores();
  const [modelos, setModelos] = useState<number[]>([]);
  const [tipo, setTipo] = useState<'user' | 'group'>('user');
  const [busca, setBusca] = useState('');
  const [pessoa, setPessoa] = useState<PessoaCurta | null>(null);
  const [grupo, setGrupo] = useState<number | null>(null);
  const [agenda, setAgenda] = useState<Agenda>('weekdays_month');
  const [periodo, setPeriodo] = useState<PeriodoAtribuicao>('both');
  const [[inicio, fim], setIntervalo] = useState<[string, string]>(() => periodoPadrao('weekdays_month'));
  const [datas, setDatas] = useState<string[]>([]);
  const [aviso, setAviso] = useState<string | null>(null);
  const pessoas = useBuscaPessoas(tipo === 'user' && !pessoa ? busca : '');
  const membros = useMembrosDoGrupo(tipo === 'group' ? grupo : null);
  const envio = useAcaoGestao((p: PedidoAtribuir) => checklists.atribuir(p));

  if (consulta.isPending) {
    return (
      <Tela>
        <BarraDetalhe />
        <View className="gap-4 p-5">
          <EsqueletoBloco linhas={4} />
          <EsqueletoBloco linhas={4} />
        </View>
      </Tela>
    );
  }
  if (consulta.isError || !consulta.data) {
    return (
      <Tela>
        <BarraDetalhe />
        <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
      </Tela>
    );
  }
  const o = consulta.data;

  function escolherAgenda(a: Agenda) {
    setAgenda(a);
    if (a !== 'custom') setIntervalo(periodoPadrao(a));
  }

  function alternarModelo(id: number) {
    setModelos((atual) => (atual.includes(id) ? atual.filter((x) => x !== id) : [...atual, id]));
  }

  function enviar() {
    if (!modelos.length) return setAviso('Escolha pelo menos um modelo.');
    if (tipo === 'user' && !pessoa) return setAviso('Escolha a pessoa.');
    if (tipo === 'group' && !grupo) return setAviso('Escolha o grupo.');
    if (agenda === 'custom' ? !datas.length : !inicio || !fim) return setAviso(agenda === 'custom' ? 'Marque pelo menos uma data.' : 'Informe início e fim.');
    if (agenda !== 'custom' && fim < inicio) return setAviso('O fim vem antes do início.');
    setAviso(null);
    envio.mutate(
      { modelos, tipo, pessoa: pessoa?.id ?? null, grupo, agenda, periodo, inicio, fim, datas: agenda === 'custom' ? datas : [] },
      {
        onSuccess: () => {
          if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        },
      },
    );
  }

  if (envio.isSuccess) {
    return (
      <Tela>
        <BarraDetalhe />
        <View className="gap-5 p-5">
          <CabecalhoGrande titulo={envio.data.aguardando_aprovacao ? 'Enviado para aprovação' : 'Checklist atribuído'} />
          <Resultado texto={envio.data.mensagem} />
          <Botao
            titulo="Atribuir outro"
            icone="add"
            variante="secundario"
            onPress={() => {
              envio.reset();
              setModelos([]);
              setPessoa(null);
              setBusca('');
            }}
          />
          <Botao titulo="Voltar" onPress={() => router.back()} />
        </View>
      </Tela>
    );
  }

  const porSetor = new Map<string, typeof o.modelos>();
  for (const m of o.modelos) {
    const chave = m.setor ?? 'Sem setor';
    porSetor.set(chave, [...(porSetor.get(chave) ?? []), m]);
  }

  return (
    <Tela>
      <BarraDetalhe titulo="Atribuir checklist" />
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 0, gap: 18, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
          <CabecalhoGrande titulo="Atribuir checklist" subtitulo={o.precisa_aprovacao ? 'Vai para um aprovador antes de valer' : 'Vale na hora'} />
          {o.precisa_aprovacao ? (
            <Faixa icone="hourglass-outline" texto="Como no portal: sua atribuição fica pendente até um aprovador confirmar." cor={estado.alerta} />
          ) : null}

          <View className="gap-2">
            <Texto variante="rotulo" tom="fraco">
              {`Modelos (${modelos.length} escolhido${modelos.length === 1 ? '' : 's'})`}
            </Texto>
            {o.modelos.length ? (
              [...porSetor.entries()].map(([setor, lista]) => (
                <Cartao key={setor} style={{ padding: 12, gap: 4 }}>
                  <Texto variante="legenda" tom="fraco">
                    {setor}
                  </Texto>
                  {lista.map((m) => {
                    const ativo = modelos.includes(m.id);
                    return (
                      <Pressionavel
                        key={m.id}
                        onPress={() => alternarModelo(m.id)}
                        accessibilityLabel={m.nome}
                        accessibilityState={{ selected: ativo }}
                        style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 8, borderRadius: 8, backgroundColor: ativo ? comAlfa(COR_CHECKLIST, 0.08) : 'transparent' }}>
                        <Marcador marcado={ativo} aoMudar={() => alternarModelo(m.id)} rotulo={m.nome} />
                        <View className="flex-1">
                          <Texto variante="corpoForte" numberOfLines={2}>
                            {m.nome}
                          </Texto>
                          <Texto variante="legenda" tom="fraco">{`${m.tarefas ?? 0} tarefa${m.tarefas === 1 ? '' : 's'}`}</Texto>
                        </View>
                      </Pressionavel>
                    );
                  })}
                </Cartao>
              ))
            ) : (
              <Texto tom="suave">Nenhum modelo ativo nos seus setores.</Texto>
            )}
          </View>

          <View className="gap-3">
            <Texto variante="rotulo" tom="fraco">
              Para quem
            </Texto>
            <Segmentado
              opcoes={[
                { valor: 'user', rotulo: 'Uma pessoa' },
                { valor: 'group', rotulo: 'Um grupo' },
              ]}
              valor={tipo}
              aoMudar={setTipo}
            />
            {tipo === 'user' ? (
              pessoa ? (
                <Cartao style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 10 }}>
                  <Icone nome="person-circle-outline" tamanho={26} cor={COR_CHECKLIST} />
                  <View className="flex-1">
                    <Texto variante="corpoForte">{pessoa.nome}</Texto>
                    {pessoa.setor ? (
                      <Texto variante="legenda" tom="fraco">
                        {pessoa.setor}
                      </Texto>
                    ) : null}
                  </View>
                  <Botao titulo="Trocar" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => setPessoa(null)} />
                </Cartao>
              ) : (
                <View className="gap-2">
                  <Campo icone="search" placeholder="Nome, login ou e-mail (2 letras ou mais)" value={busca} onChangeText={setBusca} autoCorrect={false} autoCapitalize="none" />
                  {pessoas.data?.map((p) => (
                    <Pressionavel
                      key={p.id}
                      onPress={() => setPessoa(p)}
                      accessibilityLabel={p.nome}
                      style={{ padding: 12, borderRadius: 12, borderWidth: 1, borderColor: cores.borda, backgroundColor: cores.superficie }}>
                      <Texto variante="corpoForte">{p.nome}</Texto>
                      <Texto variante="legenda" tom="fraco">
                        {p.setor ?? 'Sem setor'}
                      </Texto>
                    </Pressionavel>
                  ))}
                  {busca.trim().length >= 2 && pessoas.data && !pessoas.data.length ? <Texto tom="fraco">Ninguém encontrado.</Texto> : null}
                </View>
              )
            ) : (
              <View className="gap-2">
                <Seletor
                  rotulo="Grupo"
                  placeholder="Escolha o grupo"
                  itens={o.grupos.map((g) => ({ id: g.id, nome: g.nome, detalhe: `${g.membros} membro${g.membros === 1 ? '' : 's'} ativo${g.membros === 1 ? '' : 's'}` }))}
                  valor={grupo}
                  aoEscolher={setGrupo}
                />
                {membros.data ? (
                  <Texto variante="legenda" tom="suave">
                    {membros.data.membros.length
                      ? `Vai para: ${membros.data.membros
                          .slice(0, 8)
                          .map((m) => m.nome)
                          .join(', ')}${membros.data.total > 8 ? ` e mais ${membros.data.total - 8}` : ''}`
                      : 'Este grupo não tem membros ativos.'}
                  </Texto>
                ) : null}
              </View>
            )}
          </View>

          <View className="gap-3">
            <Texto variante="rotulo" tom="fraco">
              Quando
            </Texto>
            <Pilulas opcoes={o.agendas} valor={agenda} aoEscolher={escolherAgenda} />
            {agenda === 'custom' ? (
              <Cartao style={{ padding: 12 }}>
                <CalendarioDatas datas={datas} aoMudar={setDatas} />
              </Cartao>
            ) : (
              <View className="flex-row gap-3">
                <View className="flex-1">
                  <CampoData rotulo="Início" iso={inicio} aoMudar={(v) => setIntervalo([v, fim])} />
                </View>
                <View className="flex-1">
                  <CampoData rotulo="Fim" iso={fim} aoMudar={(v) => setIntervalo([inicio, v])} />
                </View>
              </View>
            )}
          </View>

          <View className="gap-3">
            <Texto variante="rotulo" tom="fraco">
              Turno
            </Texto>
            <Pilulas opcoes={o.periodos} valor={periodo} aoEscolher={setPeriodo} />
          </View>

          {aviso ? <Resultado texto={aviso} erro /> : null}
          {envio.isError ? <Resultado texto={mensagemDoErro(envio.error)} erro /> : null}
          <Botao titulo={envio.isPending ? 'Atribuindo…' : 'Atribuir'} icone="checkmark" tamanho="lg" carregando={envio.isPending} onPress={enviar} />
        </ScrollView>
      </KeyboardAvoidingView>
    </Tela>
  );
}
