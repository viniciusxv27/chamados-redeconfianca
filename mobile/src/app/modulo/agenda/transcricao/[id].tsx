import * as Haptics from 'expo-haptics';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import * as Clipboard from 'expo-clipboard';
import { Alert, Platform, ScrollView, Share, View } from 'react-native';

import { AudioOriginal } from '@/components/modulos/agenda/audio';
import { dataDoIso, duracao, horaValida, isoDaData } from '@/components/modulos/agenda/datas';
import { CampoData, CampoHora, COR_NIVEL, COR_STATUS_TRANSCRICAO, EscolhaDePessoas, Folha, Interruptor, ROTULO_NIVEL, Secao } from '@/components/modulos/agenda/pecas';
import { EsqueletoBloco } from '@/components/modulos/comum';
import { BarraDetalhe, Botao, BotaoIcone, Campo, Cartao, EstadoErro, Icone, Pressionavel, Selo, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import {
  useAgendarSugerido,
  useAndamento,
  useAtribuirTarefa,
  useCompartilharTranscricao,
  useLinkAbertoTranscricao,
  useDescartarTranscricao,
  useImportarImpulso,
  useOpcoesAgenda,
  useReprocessar,
  useTextoTranscricao,
  useTranscricao,
} from '@/hooks/modulos/agenda';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { DetalheTranscricao, MetaCurta, TarefaTranscricao } from '@/services/modulos/agenda';
import { comAlfa, dataHora, tempoRelativo } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const COR_TAREFA: Record<TarefaTranscricao['status'], string> = { PENDING: '#6B7280', DOING: estado.info, DONE: estado.sucesso };
const COR_PRIORIDADE: Record<TarefaTranscricao['prioridade'], string> = { LOW: '#6B7280', MEDIUM: estado.alerta, HIGH: estado.perigo, URGENT: estado.perigo };

function sucesso() {
  if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
}

/** "Enviar para o Impulso de <pessoa>": a tela Nova meta do app com ?tarefa=&colaborador= (o mesmo do meta_create). */
function enviarParaImpulso(url: string) {
  const busca = new URLSearchParams(url.split('?')[1] ?? '');
  const tarefa = busca.get('tarefa');
  if (!tarefa) return void abrirNoPortal(url);
  router.push({ pathname: '/modulo/impulso/nova', params: { tarefa, colaborador: busca.get('colaborador') ?? '' } } as unknown as Href);
}

function abrirMeta(meta: MetaCurta) {
  router.push({ pathname: '/modulo/impulso/[id]', params: { id: String(meta.id) } } as unknown as Href);
}

/** Ata da reunião: resumo, tarefas criadas (com responsável e Impulso), itens de ação, decisões, riscos e seções. */
export default function DetalheTranscricaoTela() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const { data, isPending, isError, error, refetch } = useTranscricao(numero);

  return (
    <Tela>
      <BarraDetalhe
        titulo="Ata da reunião"
        direita={data ? <BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => abrirNoPortal(data.url_web)} /> : undefined}
      />
      {isPending ? (
        <View className="gap-4 p-5">
          <EsqueletoBloco linhas={4} />
          <EsqueletoBloco linhas={5} />
        </View>
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
      ) : (
        <Conteudo t={data} />
      )}
    </Tela>
  );
}

function Conteudo({ t }: { t: DetalheTranscricao }) {
  const cores = useCores();
  const cor = COR_STATUS_TRANSCRICAO[t.status] ?? '#6B7280';
  return (
    <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 40 }}>
      <Cartao style={{ padding: 16, gap: 10 }}>
        <View className="flex-row flex-wrap items-center gap-2">
          <Selo texto={t.status_nome} cor={cor} />
          {t.tipo_detectado ? <Selo texto={t.tipo_detectado} cor="#8B5CF6" ponto={false} /> : null}
          {t.sentimento_nome ? <Selo texto={t.sentimento_nome} cor={t.sentimento === 'negative' ? estado.perigo : t.sentimento === 'positive' ? estado.sucesso : '#6B7280'} ponto={false} /> : null}
        </View>
        <Texto variante="titulo2" selectable>
          {t.titulo}
        </Texto>
        <Texto variante="legenda" tom="fraco">
          {[dataHora(t.criada_em), duracao(t.duracao_segundos), t.sou_dono ? null : `de ${t.dono}`].filter(Boolean).join(' · ')}
        </Texto>
        {t.evento ? (
          <Pressionavel
            onPress={() => t.evento && router.push({ pathname: '/modulo/agenda/[id]', params: { id: String(t.evento.id) } } as unknown as Href)}
            accessibilityLabel={`Abrir o evento ${t.evento.titulo}`}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            <Icone nome="calendar-outline" tamanho={15} cor={marca[500]} />
            <Texto variante="legenda" tom="marca" numberOfLines={1} className="flex-1">
              {t.evento.titulo}
            </Texto>
          </Pressionavel>
        ) : null}
        {t.participantes_identificados.length ? (
          <Texto variante="legenda" tom="suave">
            {`Participantes: ${t.participantes_identificados.join(', ')}`}
          </Texto>
        ) : null}
        {t.papeis.length ? (
          <View className="flex-row flex-wrap gap-1.5">
            {t.papeis.map((pp, i) => (
              <View key={i} style={{ paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999, backgroundColor: comAlfa(marca[500], 0.12) }}>
                <Texto variante="legenda" style={{ fontSize: 12, color: marca[600] }}>
                  {`${pp.nome} · ${pp.papel}`}
                </Texto>
              </View>
            ))}
          </View>
        ) : null}
        {t.tags.length ? (
          <View className="flex-row flex-wrap gap-1.5">
            {t.tags.map((tag) => (
              <View key={tag} style={{ paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999, backgroundColor: comAlfa(cores.texto3, 0.14) }}>
                <Texto variante="legenda" tom="suave" style={{ fontSize: 12 }}>
                  {`#${tag}`}
                </Texto>
              </View>
            ))}
          </View>
        ) : null}
      </Cartao>

      {t.status === 'processing' || t.status === 'recording' ? <Andamento t={t} /> : null}
      {t.status === 'error' ? (
        <Cartao style={{ padding: 16, gap: 8, borderColor: comAlfa(estado.perigo, 0.4) }}>
          <View className="flex-row items-center gap-2">
            <Icone nome="alert-circle-outline" tamanho={20} cor={estado.perigo} />
            <Texto variante="corpoForte">O processamento falhou</Texto>
          </View>
          {t.erro ? (
            <Texto variante="legenda" tom="suave">
              {t.erro}
            </Texto>
          ) : null}
          {t.pode_reprocessar ? (
            <AcoesDoProcessamento t={t} />
          ) : (
            <Texto variante="legenda" tom="fraco">
              Quem gravou pode tentar de novo.
            </Texto>
          )}
        </Cartao>
      ) : null}

      {t.resumo ? (
        <Secao icone="document-text-outline" titulo="Resumo">
          <Texto selectable>{t.resumo}</Texto>
        </Secao>
      ) : null}

      {t.lista_tarefas.length ? <TarefasCriadas t={t} /> : null}

      {t.itens_acao.length ? (
        <Secao icone="flash-outline" titulo={`Itens de ação (${t.itens_acao.length})`} cor={estado.sucesso}>
          {t.itens_acao.map((item, i) => (
            <View key={i} className="flex-row gap-2.5">
              <Icone nome="ellipse" tamanho={9} cor={item.prioridade ? COR_NIVEL[item.prioridade] : cores.texto3} style={{ marginTop: 7 }} />
              <View className="flex-1 gap-0.5">
                <Texto selectable>{item.texto}</Texto>
                <Texto variante="legenda" tom="fraco">
                  {[item.responsavel, item.prazo, item.prioridade ? ROTULO_NIVEL[item.prioridade] : null].filter(Boolean).join(' · ')}
                </Texto>
              </View>
            </View>
          ))}
        </Secao>
      ) : null}

      {t.decisoes.length ? (
        <Secao icone="hammer-outline" titulo={`Decisões (${t.decisoes.length})`} cor={estado.alerta}>
          {t.decisoes.map((d, i) => (
            <View key={i} className="gap-0.5">
              <View className="flex-row items-start gap-2">
                {d.impacto ? <Selo texto={ROTULO_NIVEL[d.impacto]} cor={COR_NIVEL[d.impacto]} ponto={false} /> : null}
                <Texto variante="corpoForte" className="flex-1" selectable>
                  {d.texto}
                </Texto>
              </View>
              {d.contexto ? (
                <Texto variante="legenda" tom="fraco">
                  {d.contexto}
                </Texto>
              ) : null}
            </View>
          ))}
        </Secao>
      ) : null}

      {t.riscos.length ? (
        <Secao icone="shield-outline" titulo={`Riscos e bloqueios (${t.riscos.length})`} cor={estado.perigo}>
          {t.riscos.map((r, i) => (
            <View key={i} className="gap-0.5">
              <View className="flex-row items-start gap-2">
                {r.severidade ? <Selo texto={ROTULO_NIVEL[r.severidade]} cor={COR_NIVEL[r.severidade]} ponto={false} /> : null}
                <Texto variante="corpoForte" className="flex-1" selectable>
                  {r.texto}
                </Texto>
              </View>
              {r.mitigacao ? (
                <Texto variante="legenda" tom="suave">
                  {`Como evitar: ${r.mitigacao}`}
                </Texto>
              ) : null}
              {r.responsavel ? (
                <Texto variante="legenda" tom="fraco">
                  {r.responsavel}
                </Texto>
              ) : null}
            </View>
          ))}
        </Secao>
      ) : null}

      {t.secoes.length ? (
        <View className="gap-3">
          <Texto variante="titulo3">Seções da reunião</Texto>
          {t.secoes.map((s, i) => (
            <SecaoDaReuniao key={i} secao={s} />
          ))}
        </View>
      ) : null}

      {t.eventos_sugeridos.length ? <EventosSugeridos t={t} /> : null}

      {t.pode_compartilhar ? <Compartilhar t={t} /> : null}

      {t.tem_audio ? (
        <Secao icone="headset-outline" titulo="Áudio original" cor="#6B7280">
          <AudioOriginal transcricao={t.id} />
        </Secao>
      ) : null}

      {t.tem_texto ? (
        <Botao
          titulo="Ver a transcrição completa"
          variante="secundario"
          icone="document-text-outline"
          onPress={() => router.push({ pathname: '/modulo/agenda/texto/[id]', params: { id: String(t.id) } } as unknown as Href)}
        />
      ) : null}

      {t.status === 'completed' && t.pode_reprocessar ? <Retranscrever t={t} /> : null}
    </ScrollView>
  );
}

function Andamento({ t }: { t: DetalheTranscricao }) {
  const cores = useCores();
  const gravando = t.status === 'recording';
  const andamento = useAndamento(t.id, t.status === 'processing');
  const parado = !!andamento.data?.parado && andamento.data.status === 'processing';
  return (
    <Cartao style={{ padding: 16, gap: 10 }}>
      <View className="flex-row items-center gap-2">
        <Icone nome={gravando ? 'radio-button-on' : 'sync-outline'} tamanho={18} cor={gravando ? estado.perigo : estado.info} />
        <Texto variante="corpoForte" className="flex-1">
          {gravando ? 'Gravação em andamento' : t.aguardando_nova_tentativa ? 'Vai tentar de novo em instantes' : (t.etapa_rotulo ?? 'Processando')}
        </Texto>
        <Texto variante="legenda" tom="fraco">{`${t.progresso_pct}%`}</Texto>
      </View>
      <View style={{ height: 8, borderRadius: 4, backgroundColor: cores.superficie3, overflow: 'hidden' }}>
        <View style={{ width: `${Math.max(3, t.progresso_pct)}%`, height: '100%', backgroundColor: gravando ? estado.perigo : estado.info }} />
      </View>
      {gravando ? (
        <Texto variante="legenda" tom="fraco">
          {`${t.partes_recebidas} parte${t.partes_recebidas === 1 ? '' : 's'} no portal${t.ultima_parte_em ? ` · a última chegou ${tempoRelativo(t.ultima_parte_em)}` : ''}. Se quem grava fechar o gravador, o portal encerra sozinho depois de 20 minutos sem partes novas e processa o que chegou.`}
        </Texto>
      ) : parado ? (
        <Texto variante="legenda" tom="perigo">
          Processamento sem sinal. O portal retoma sozinho em instantes; se preferir, reinicie.
        </Texto>
      ) : (
        <Texto variante="legenda" tom="fraco">
          {`A ata aparece aqui quando terminar. A tela se atualiza sozinha.${t.finalizada_automaticamente ? ' A gravação foi fechada automaticamente.' : ''}`}
        </Texto>
      )}
      {t.pode_reprocessar ? <AcoesDoProcessamento t={t} parado={parado} /> : null}
    </Cartao>
  );
}

/** Reprocessar (reiniciar / tentar de novo / encerrar a gravação aberta) e descartar — dono ou SUPERADMIN. */
function AcoesDoProcessamento({ t, parado }: { t: DetalheTranscricao; parado?: boolean }) {
  const destaque = !!parado;
  const reprocessar = useReprocessar(t.id);
  const descartar = useDescartarTranscricao(t.id);
  const gravando = t.status === 'recording';
  const rotulo = gravando ? 'Encerrar agora e processar' : t.status === 'error' ? 'Tentar de novo' : 'Reiniciar processamento';
  // Como na página da ata: "Reiniciar Processamento" sempre que processa, "Tentar de novo" no erro e
  // "Encerrar agora e processar" na gravação aberta que já tem parte (transcription_detail.html:204, :615, :637).
  const mostrarReprocessar = gravando ? t.partes_recebidas > 0 : t.status === 'error' || t.status === 'processing';

  function confirmarReprocessar() {
    Alert.alert(
      rotulo,
      gravando ? 'A gravação é fechada com as partes que já chegaram e o portal começa a transcrever.' : 'O portal recomeça o processamento desta ata em segundo plano.',
      [
        { text: 'Voltar', style: 'cancel' },
        {
          text: rotulo,
          onPress: () => reprocessar.mutate(undefined, { onSuccess: (r) => (sucesso(), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }),
        },
      ],
    );
  }

  function confirmarDescartar() {
    Alert.alert('Descartar esta gravação?', 'O áudio que chegou ao portal e o registro serão apagados. Não dá para desfazer.', [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Descartar',
        style: 'destructive',
        onPress: () =>
          descartar.mutate(undefined, {
            onSuccess: () => {
              sucesso();
              if (router.canGoBack()) router.back();
              else router.replace('/modulo/agenda/transcricoes' as Href);
            },
            onError: (e) => Alert.alert('Não deu para descartar', mensagemDoErro(e)),
          }),
      },
    ]);
  }

  if (!mostrarReprocessar && !t.pode_descartar) return null;
  return (
    <View className="flex-row gap-2">
      {mostrarReprocessar ? (
        <Botao titulo={rotulo} icone={gravando ? 'stop' : 'refresh'} variante={destaque || t.status !== 'processing' ? 'primario' : 'secundario'} tamanho="sm" larguraTotal={false} style={{ flex: 1 }} carregando={reprocessar.isPending} onPress={confirmarReprocessar} />
      ) : null}
      {t.pode_descartar ? (
        <Botao titulo="Descartar" icone="trash-outline" variante="secundario" tamanho="sm" larguraTotal={false} carregando={descartar.isPending} onPress={confirmarDescartar} />
      ) : null}
    </View>
  );
}

/** "Retranscrever" e "Retranscrever com texto bruto" da ata pronta (dono ou SUPERADMIN). */
function Retranscrever({ t }: { t: DetalheTranscricao }) {
  const reprocessar = useReprocessar(t.id);
  const [editando, setEditando] = useState(false);

  function deNovo() {
    Alert.alert('Retranscrever?', 'O portal transcreve e analisa o áudio de novo. As tarefas que ninguém mexeu são trocadas pelas novas.', [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Retranscrever', onPress: () => reprocessar.mutate(undefined, { onSuccess: (r) => (sucesso(), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <Secao icone="refresh-outline" titulo="Refazer a ata" cor="#6B7280">
      <View className="flex-row gap-2">
        <Botao titulo="Retranscrever" icone="refresh" variante="secundario" tamanho="sm" larguraTotal={false} style={{ flex: 1 }} carregando={reprocessar.isPending} onPress={deNovo} />
        {t.tem_texto_bruto ? (
          <Botao titulo="Com texto bruto" icone="document-text-outline" variante="secundario" tamanho="sm" larguraTotal={false} style={{ flex: 1 }} onPress={() => setEditando(true)} />
        ) : null}
      </View>
      <Folha aberta={editando} titulo="Retranscrever com texto bruto" aoFechar={() => setEditando(false)}>
        {editando ? <EditarTextoBruto id={t.id} aoFechar={() => setEditando(false)} /> : null}
      </Folha>
    </Secao>
  );
}

function EditarTextoBruto({ id, aoFechar }: { id: number; aoFechar: () => void }) {
  const texto = useTextoTranscricao(id);
  const reprocessar = useReprocessar(id);
  const [valor, setValor] = useState<string | null>(null);
  const atual = valor ?? texto.data?.bruto ?? '';

  return (
    <ScrollView contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 8, gap: 14, paddingBottom: 12 }} keyboardShouldPersistTaps="handled">
      <Texto variante="legenda" tom="suave">
        Corrija nomes e trechos do texto e o portal refaz a análise (resumo, decisões e tarefas) a partir dele, sem transcrever o áudio de novo.
      </Texto>
      {texto.isPending ? (
        <EsqueletoBloco linhas={5} />
      ) : texto.isError ? (
        <EstadoErro mensagem={mensagemDoErro(texto.error)} aoTentar={() => void texto.refetch()} />
      ) : (
        <Campo rotulo="Texto bruto" value={atual} onChangeText={setValor} multiline style={{ minHeight: 220, maxHeight: 420 }} />
      )}
      <Botao
        titulo="Retranscrever com este texto"
        icone="refresh"
        carregando={reprocessar.isPending}
        desativado={!atual.trim()}
        onPress={() =>
          reprocessar.mutate(atual, {
            onSuccess: (r) => {
              sucesso();
              aoFechar();
              Alert.alert('Pronto', r.mensagem);
            },
            onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
          })
        }
      />
    </ScrollView>
  );
}

/** "Agendar Eventos" da ata: o dono escolhe data e hora e o evento sugerido vai para a agenda dele. */
function EventosSugeridos({ t }: { t: DetalheTranscricao }) {
  return (
    <Secao icone="calendar-outline" titulo={`Eventos sugeridos (${t.eventos_sugeridos.length})`} cor={marca[500]}>
      {t.eventos_sugeridos.map((ev, i) => (
        <View key={ev.indice} className="gap-2" style={i ? { paddingTop: 12, borderTopWidth: 1, borderTopColor: 'rgba(127,127,127,0.15)' } : undefined}>
          <Texto variante="corpoForte" selectable>
            {ev.titulo}
          </Texto>
          {ev.descricao ? (
            <Texto variante="legenda" tom="suave">
              {ev.descricao}
            </Texto>
          ) : null}
          {t.pode_agendar ? <AgendarSugerido transcricao={t.id} indice={ev.indice} /> : null}
        </View>
      ))}
    </Secao>
  );
}

function AgendarSugerido({ transcricao, indice }: { transcricao: number; indice: number }) {
  const agendar = useAgendarSugerido(transcricao);
  const [dia, setDia] = useState('');
  const [hora, setHora] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const [feito, setFeito] = useState<number | null>(null);

  if (feito) {
    return (
      <Pressionavel
        onPress={() => router.push({ pathname: '/modulo/agenda/[id]', params: { id: String(feito) } } as unknown as Href)}
        accessibilityRole="link"
        style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
        <Icone nome="checkmark-circle" tamanho={16} cor={estado.sucesso} />
        <Texto variante="legenda" tom="sucesso" className="flex-1">
          Evento criado na sua agenda — ver
        </Texto>
      </Pressionavel>
    );
  }

  function enviar() {
    const d = isoDaData(dia);
    if (!d) return setErro('Informe a data (DD/MM/AAAA).');
    if (!horaValida(hora)) return setErro('Informe a hora (HH:MM).');
    setErro(null);
    agendar.mutate(
      { indice, inicio: `${d}T${hora}`, duracao: 60 },
      { onSuccess: (r) => (sucesso(), setFeito(r.evento_id)), onError: (e) => setErro(mensagemDoErro(e)) },
    );
  }

  return (
    <View className="gap-2">
      <View className="flex-row gap-2">
        <View className="flex-1">
          <CampoData rotulo="Data" valor={dia} aoMudar={setDia} />
        </View>
        <View style={{ width: 110 }}>
          <CampoHora rotulo="Hora" valor={hora} aoMudar={setHora} />
        </View>
      </View>
      {erro ? (
        <Texto variante="legenda" tom="perigo">
          {erro}
        </Texto>
      ) : null}
      <Botao titulo="Agendar (1 hora)" icone="add" tamanho="sm" carregando={agendar.isPending} onPress={enviar} />
    </View>
  );
}

function SecaoDaReuniao({ secao }: { secao: DetalheTranscricao['secoes'][number] }) {
  const cores = useCores();
  const [aberta, setAberta] = useState(false);
  return (
    <Cartao style={{ padding: 16, gap: 8 }}>
      <Pressionavel onPress={() => setAberta((v) => !v)} accessibilityRole="button" accessibilityState={{ expanded: aberta }} style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <Texto variante="corpoForte" className="flex-1">
          {secao.titulo}
        </Texto>
        {secao.minutos ? (
          <Texto variante="legenda" tom="fraco">
            {`~${secao.minutos} min`}
          </Texto>
        ) : null}
        <Icone nome={aberta ? 'chevron-up' : 'chevron-down'} tamanho={18} cor={cores.texto3} />
      </Pressionavel>
      <Texto tom="suave" numberOfLines={aberta ? undefined : 3} selectable={aberta}>
        {secao.conteudo}
      </Texto>
      {aberta && secao.destaques.length ? (
        <View className="gap-1">
          {secao.destaques.map((d, i) => (
            <Texto key={i} variante="legenda" tom="suave">
              {`★ ${d}`}
            </Texto>
          ))}
        </View>
      ) : null}
      {aberta && secao.topicos.length ? (
        <View className="flex-row flex-wrap gap-1.5">
          {secao.topicos.map((tp) => (
            <View key={tp} style={{ paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999, backgroundColor: comAlfa(cores.texto3, 0.14) }}>
              <Texto variante="legenda" tom="suave" style={{ fontSize: 12 }}>
                {tp}
              </Texto>
            </View>
          ))}
        </View>
      ) : null}
    </Cartao>
  );
}

function TarefasCriadas({ t }: { t: DetalheTranscricao }) {
  const [importando, setImportando] = useState<TarefaTranscricao | null>(null);
  return (
    <Secao icone="clipboard-outline" titulo={`Tarefas criadas (${t.lista_tarefas.length})`} cor={estado.sucesso}>
      {t.lista_tarefas.map((tarefa, i) => (
        <View key={tarefa.id} className="gap-2" style={i ? { paddingTop: 12, borderTopWidth: 1, borderTopColor: 'rgba(127,127,127,0.15)' } : undefined}>
          <CartaoTarefa transcricao={t} tarefa={tarefa} aoImportar={() => setImportando(tarefa)} />
        </View>
      ))}
      {t.impulso ? <ImportarParaImpulso transcricao={t} tarefa={importando} aoFechar={() => setImportando(null)} /> : null}
    </Secao>
  );
}

function CartaoTarefa({ transcricao, tarefa, aoImportar }: { transcricao: DetalheTranscricao; tarefa: TarefaTranscricao; aoImportar: () => void }) {
  const opcoes = useOpcoesAgenda();
  const atribuir = useAtribuirTarefa(transcricao.id);
  const pessoas = (opcoes.data?.pessoas ?? []).map((p) => ({ id: p.id, nome: p.nome, detalhe: p.setor ?? undefined }));
  // A pessoa atual pode ter saído da lista (inativa): continua aparecendo como escolhida.
  if (tarefa.responsavel && !pessoas.some((p) => p.id === tarefa.responsavel?.id)) {
    pessoas.unshift({ id: tarefa.responsavel.id, nome: tarefa.responsavel.nome, detalhe: tarefa.responsavel.setor ?? undefined });
  }
  const imp = tarefa.impulso;
  const primeiro = tarefa.responsavel?.nome.split(' ')[0] ?? '';

  return (
    <>
      <Texto variante="corpoForte" selectable>
        {tarefa.titulo}
      </Texto>
      {tarefa.descricao && tarefa.descricao !== tarefa.titulo ? (
        <Texto variante="legenda" tom="suave" numberOfLines={4}>
          {tarefa.descricao}
        </Texto>
      ) : null}
      <View className="flex-row flex-wrap items-center gap-2">
        <Selo texto={tarefa.status_nome} cor={COR_TAREFA[tarefa.status] ?? '#6B7280'} />
        <Selo texto={tarefa.prioridade_nome} cor={COR_PRIORIDADE[tarefa.prioridade] ?? '#6B7280'} ponto={false} />
        {tarefa.prazo ? (
          <Texto variante="legenda" tom="fraco">
            {`Prazo ${new Date(tarefa.prazo).toLocaleDateString('pt-BR')}`}
          </Texto>
        ) : null}
      </View>
      {transcricao.pode_atribuir ? (
        <Seletor
          rotulo="Responsável"
          placeholder="Escolher responsável"
          itens={pessoas}
          valor={tarefa.responsavel?.id ?? null}
          carregando={opcoes.isPending || atribuir.isPending}
          aoEscolher={(usuario) => {
            if (usuario === tarefa.responsavel?.id) return;
            atribuir.mutate({ tarefa: tarefa.id, usuario }, { onSuccess: sucesso, onError: (e) => Alert.alert('Não deu para atribuir', mensagemDoErro(e)) });
          }}
        />
      ) : null}
      {imp ? (
        <View className="gap-2">
          {imp.meta_do_responsavel ? (
            <LinkMeta texto={`No Impulso de ${primeiro}${imp.meta_do_responsavel.pendente ? ' — aguardando aprovação' : ' — ver a meta'}`} onPress={() => imp.meta_do_responsavel && abrirMeta(imp.meta_do_responsavel)} />
          ) : imp.enviar_para_responsavel_url ? (
            <LinkMeta texto={`Enviar para o Impulso de ${primeiro}`} icone="send-outline" onPress={() => imp.enviar_para_responsavel_url && enviarParaImpulso(imp.enviar_para_responsavel_url)} />
          ) : null}
          {imp.minha_meta ? (
            <LinkMeta texto={imp.minha_meta.pendente ? 'No seu Impulso — aguardando o gestor aprovar' : 'No seu Impulso — ver a meta'} onPress={() => imp.minha_meta && abrirMeta(imp.minha_meta)} />
          ) : (
            <Botao titulo="Importar para o meu Impulso" variante="secundario" icone="flash" tamanho="sm" onPress={aoImportar} />
          )}
        </View>
      ) : null}
    </>
  );
}

function LinkMeta({ texto, onPress, icone = 'flash' }: { texto: string; onPress: () => void; icone?: Parameters<typeof Icone>[0]['nome'] }) {
  return (
    <Pressionavel onPress={onPress} accessibilityRole="link" style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
      <Icone nome={icone} tamanho={15} cor={marca[600]} />
      <Texto variante="legenda" tom="marca" className="flex-1">
        {texto}
      </Texto>
    </Pressionavel>
  );
}

/** O formulário "Importar para o meu Impulso" do portal (título, descrição, prazo, gestor e aprovação). */
function ImportarParaImpulso({ transcricao, tarefa, aoFechar }: { transcricao: DetalheTranscricao; tarefa: TarefaTranscricao | null; aoFechar: () => void }) {
  return (
    <Folha aberta={!!tarefa} titulo="Importar para o meu Impulso" aoFechar={aoFechar}>
      {tarefa && transcricao.impulso ? <FormularioImpulso key={tarefa.id} transcricaoId={transcricao.id} impulso={transcricao.impulso} tarefa={tarefa} aoFechar={aoFechar} /> : null}
    </Folha>
  );
}

function FormularioImpulso({
  transcricaoId,
  impulso,
  tarefa,
  aoFechar,
}: {
  transcricaoId: number;
  impulso: NonNullable<DetalheTranscricao['impulso']>;
  tarefa: TarefaTranscricao;
  aoFechar: () => void;
}) {
  const importar = useImportarImpulso(transcricaoId);
  const [titulo, setTitulo] = useState(tarefa.titulo);
  const [descricao, setDescricao] = useState(tarefa.descricao || tarefa.titulo);
  const prazoTarefa = tarefa.prazo ? tarefa.prazo.slice(0, 10) : '';
  const [prazo, setPrazo] = useState(dataDoIso(prazoTarefa && prazoTarefa >= impulso.hoje ? prazoTarefa : ''));
  const [gestor, setGestor] = useState<number | null>(impulso.sou_gestor ? (impulso.gestores.find((g) => g.sou_eu)?.id ?? null) : null);
  const [aprovacao, setAprovacao] = useState(true);
  const [erro, setErro] = useState<string | null>(null);
  const semGestor = !impulso.sou_gestor && !impulso.gestores.length;

  function enviar() {
    const prazoIso = isoDaData(prazo);
    if (!titulo.trim() || !descricao.trim()) return setErro('Preencha o título e a descrição.');
    if (!prazoIso) return setErro('Informe o prazo (DD/MM/AAAA).');
    if (prazoIso < impulso.hoje) return setErro('O prazo não pode ser anterior a hoje.');
    if (!gestor) return setErro('Escolha o gestor.');
    setErro(null);
    importar.mutate(
      { tarefa: tarefa.id, campos: { titulo: titulo.trim(), descricao: descricao.trim(), prazo: prazoIso, gestor, precisa_aprovacao: impulso.sou_gestor ? false : aprovacao } },
      {
        onSuccess: (r) => {
          sucesso();
          aoFechar();
          Alert.alert(r.aprovada ? 'Meta criada' : 'Pedido enviado', r.mensagem);
        },
        onError: (e) => setErro(mensagemDoErro(e)),
      },
    );
  }

  return (
    <ScrollView contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 8, gap: 14, paddingBottom: 12 }} keyboardShouldPersistTaps="handled">
      {semGestor ? (
        <Cartao style={{ padding: 12, borderColor: comAlfa(estado.alerta, 0.5) }}>
          <Texto variante="legenda" tom="suave">
            Ainda não há gestor do Impulso no seu setor, então não há para quem enviar a meta. Fale com o RH para ajustar o cadastro.
          </Texto>
        </Cartao>
      ) : null}
      <Campo rotulo="Título" value={titulo} onChangeText={setTitulo} maxLength={200} />
      <Campo rotulo="Descrição" value={descricao} onChangeText={setDescricao} multiline />
      <CampoData rotulo="Prazo" valor={prazo} aoMudar={setPrazo} />
      <Seletor
        rotulo="Gestor"
        placeholder="Escolher o gestor"
        itens={impulso.gestores.map((g) => ({ id: g.id, nome: g.sou_eu ? `${g.nome} (você)` : g.nome }))}
        valor={gestor}
        aoEscolher={setGestor}
        desativado={semGestor}
      />
      {impulso.sou_gestor ? (
        <Texto variante="legenda" tom="fraco">
          Como gestor do Impulso, a meta já entra no seu Kanban.
        </Texto>
      ) : (
        <Interruptor
          rotulo="Pedir a autorização do gestor"
          ajuda={aprovacao ? 'Entra no Kanban quando o gestor aprovar.' : 'É uma atividade sua: entra no Kanban agora.'}
          valor={aprovacao}
          aoMudar={setAprovacao}
        />
      )}
      {erro ? (
        <Texto variante="legenda" tom="perigo">
          {erro}
        </Texto>
      ) : null}
      <Botao titulo="Importar" icone="flash" carregando={importar.isPending} desativado={semGestor} onPress={enviar} />
    </ScrollView>
  );
}

/** Com quem a transcrição é compartilhada (quem criou ou o SUPERADMIN muda; quem entra na lista recebe aviso). */
function Compartilhar({ t }: { t: DetalheTranscricao }) {
  const opcoes = useOpcoesAgenda();
  const compartilhar = useCompartilharTranscricao(t.id);
  const link = useLinkAbertoTranscricao(t.id);
  const aberto = t.link_aberto;
  const mudarLink = (acao: 'ligar' | 'desligar' | 'novo') =>
    link.mutate(acao, { onSuccess: (r) => (sucesso(), Alert.alert('Link aberto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  const atuais = (t.compartilhada_com ?? []).map((p) => p.id);
  const [escolhidos, setEscolhidos] = useState<number[]>(atuais);
  const mudou = escolhidos.length !== atuais.length || escolhidos.some((id) => !atuais.includes(id));
  const pessoas = (opcoes.data?.pessoas ?? []).filter((p) => p.id !== opcoes.data?.eu);

  return (
    <Secao icone="share-social-outline" titulo="Compartilhar" cor={estado.info}>
      <Texto variante="legenda" tom="suave">
        Quem estiver na lista vê esta transcrição no portal e no app.
      </Texto>
      <EscolhaDePessoas pessoas={pessoas} grupos={opcoes.data?.grupos ?? []} escolhidos={escolhidos} aoMudar={setEscolhidos} rotulo="Compartilhada com" acao="Escolher pessoas" />
      {mudou ? (
        <Botao
          titulo="Salvar compartilhamento"
          icone="checkmark"
          carregando={compartilhar.isPending}
          onPress={() =>
            compartilhar.mutate(escolhidos, {
              onSuccess: (r) => (sucesso(), Alert.alert('Pronto', r.mensagem)),
              onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
            })
          }
        />
      ) : null}
      {aberto ? (
        <View style={{ gap: 8, marginTop: 6 }}>
          <Texto variante="corpoForte">Link aberto</Texto>
          <Texto variante="legenda" tom="suave">
            {aberto.ativo
              ? `Ligado: quem tiver o endereço lê a transcrição, sem login (sem áudio nem tarefas). Aberto ${aberto.acessos} ${aberto.acessos === 1 ? 'vez' : 'vezes'}.`
              : 'Desligado. Ligue para mandar a transcrição a quem não tem acesso ao portal (só leitura).'}
          </Texto>
          {aberto.ativo && aberto.url ? (
            <>
              <Texto variante="legenda" selectable numberOfLines={2}>
                {aberto.url}
              </Texto>
              <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
                <Botao
                  titulo="Copiar"
                  icone="copy-outline"
                  variante="secundario"
                  tamanho="sm"
                  onPress={() => void Clipboard.setStringAsync(aberto.url ?? '').then(() => Alert.alert('Copiado', 'O link está na área de transferência.'))}
                />
                <Botao titulo="Enviar" icone="share-social-outline" variante="secundario" tamanho="sm" onPress={() => void Share.share({ message: `${t.titulo}: ${aberto.url}` })} />
                <Botao
                  titulo="Trocar endereço"
                  icone="refresh-outline"
                  variante="secundario"
                  tamanho="sm"
                  carregando={link.isPending}
                  onPress={() =>
                    Alert.alert('Trocar o endereço?', 'O link antigo deixa de abrir.', [
                      { text: 'Cancelar', style: 'cancel' },
                      { text: 'Trocar', onPress: () => mudarLink('novo') },
                    ])
                  }
                />
                <Botao titulo="Desligar" icone="close-circle-outline" variante="perigo" tamanho="sm" carregando={link.isPending} onPress={() => mudarLink('desligar')} />
              </View>
            </>
          ) : (
            <Botao titulo="Ligar link aberto" icone="link-outline" variante="secundario" carregando={link.isPending} onPress={() => mudarLink('ligar')} />
          )}
        </View>
      ) : null}
    </Secao>
  );
}
