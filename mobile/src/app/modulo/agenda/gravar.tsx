import {
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
  type RecordingOptions,
} from 'expo-audio';
import * as DocumentPicker from 'expo-document-picker';
import { File } from 'expo-file-system';
import * as Haptics from 'expo-haptics';
import { activateKeepAwakeAsync, deactivateKeepAwake } from 'expo-keep-awake';
import { type Href, router, useLocalSearchParams, useNavigation, usePreventRemove } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Alert, Platform, ScrollView, View } from 'react-native';

import { duracao } from '@/components/modulos/agenda/datas';
import {
  apagarGravacaoLocal,
  enviarGravacao,
  guardarGravacao,
  lerGravacoesLocais,
  novoUploadId,
  type GravacaoLocal,
  type Progresso,
} from '@/components/modulos/agenda/envio';
import { COR_STATUS_TRANSCRICAO, Secao } from '@/components/modulos/agenda/pecas';
import { BarraDetalhe, Botao, Campo, Cartao, Chip, Icone, Pressionavel, Selo, Tela, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useAoEnviarGravacao, useOpcoesGravacao, usePendentesServidor } from '@/hooks/modulos/agenda';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { CamposGravacao, PapelParticipante } from '@/services/modulos/agenda';
import { comAlfa, tempoRelativo } from '@/utils/formatar';

/**
 * Gravar fora do app (tela apagada / outro app na frente) depende do `enableBackgroundRecording` no
 * plugin do expo-audio (app.json). Enquanto ele não está ligado, a gravação pausa sozinha quando o app
 * sai da frente e continua quando volta — e a tela fica acesa enquanto grava.
 */
const GRAVAR_EM_SEGUNDO_PLANO = false;

/** Voz: AAC mono a 64 kbps (~29 MB por hora). O portal converte e transcreve no servidor. */
const OPCOES_GRAVACAO: RecordingOptions = { ...RecordingPresets.HIGH_QUALITY, numberOfChannels: 1, bitRate: 64000 };

const TAG_TELA_ACESA = 'agenda-gravar';

type Fase = 'parado' | 'gravando' | 'pausado' | 'enviando';

function vibrar() {
  if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
}

function relogio(ms: number) {
  const s = Math.floor(ms / 1000);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${String(m).padStart(2, '0')}:${ss}`;
}

function abrirAta(id: number) {
  router.replace({ pathname: '/modulo/agenda/transcricao/[id]', params: { id: String(id) } } as unknown as Href);
}

/**
 * Gravar a reunião no celular (ou mandar um áudio do celular) para virar ata: o mesmo caminho do
 * gravador do portal — o áudio vai em partes, o portal junta, transcreve e analisa no servidor.
 * Aceita ?evento= (liga a ata ao evento, se a pessoa pode) e ?titulo=.
 */
export default function GravarReuniao() {
  const p = useLocalSearchParams<{ evento?: string; titulo?: string }>();
  const evento = Number(p.evento) || null;
  const cores = useCores();
  const opcoes = useOpcoesGravacao(evento);
  const pendentes = usePendentesServidor();
  const aoEnviar = useAoEnviarGravacao();
  const navegacao = useNavigation();

  const gravador = useAudioRecorder(OPCOES_GRAVACAO);
  const situacao = useAudioRecorderState(gravador, 500);
  const [fase, setFase] = useState<Fase>('parado');
  const [titulo, setTitulo] = useState(p.titulo ?? '');
  const [papeis, setPapeis] = useState<PapelParticipante[]>([]);
  const [progresso, setProgresso] = useState<Progresso | null>(null);
  const [locais, setLocais] = useState<GravacaoLocal[]>([]);
  const [erroEnvio, setErroEnvio] = useState<string | null>(null);
  const [ataEnviada, setAtaEnviada] = useState<number | null>(null);
  const uploadId = useRef<string>('');
  const ocupado = fase !== 'parado';

  const recarregarLocais = useCallback(() => {
    void lerGravacoesLocais().then(setLocais);
  }, []);
  useEffect(recarregarLocais, [recarregarLocais]);

  // Sair da tela gravando perderia o áudio: pergunta antes.
  usePreventRemove(fase !== 'parado', ({ data }) => {
    if (fase === 'enviando') {
      Alert.alert('Enviando o áudio', 'Espere o envio terminar. Se sair agora, a gravação fica guardada neste celular para enviar depois.', [
        { text: 'Ficar', style: 'cancel' },
        { text: 'Sair', style: 'destructive', onPress: () => navegacao.dispatch(data.action) },
      ]);
      return;
    }
    Alert.alert('A gravação está em andamento', 'Encerre e envie antes de sair, ou descarte o áudio.', [{ text: 'Continuar gravando', style: 'cancel' }]);
  });

  useEffect(() => {
    if (ataEnviada && fase === 'parado') abrirAta(ataEnviada);
  }, [ataEnviada, fase]);

  // Ao sair da tela, a tela volta a poder apagar.
  useEffect(() => () => void deactivateKeepAwake(TAG_TELA_ACESA), []);

  function campos(origem: CamposGravacao['origem'], id: string): CamposGravacao {
    return {
      upload_id: id,
      titulo: titulo.trim(),
      papeis: papeis.map((x) => ({ name: x.name.trim(), role: x.role })).filter((x) => x.name),
      evento: opcoes.data?.evento?.id ?? null,
      origem,
    };
  }

  async function enviar(g: GravacaoLocal) {
    setFase('enviando');
    setErroEnvio(null);
    setProgresso(null);
    try {
      const r = await enviarGravacao(g, opcoes.data?.tamanho_da_parte ?? 4 * 1024 * 1024, setProgresso);
      aoEnviar();
      vibrar();
      setFase('parado');
      if (r.partes_faltando > 0) {
        Alert.alert('Enviado com aviso', `${r.partes_faltando} parte(s) do áudio não chegaram; o portal processa as ${r.partes_recebidas} recebidas.`);
      }
      // Abre a ata depois que a tela já saiu do "enviando" (senão a trava de saída segura a troca).
      setAtaEnviada(r.id);
    } catch (e) {
      setFase('parado');
      setErroEnvio(mensagemDoErro(e));
      recarregarLocais();
    }
  }

  async function comecar() {
    try {
      const permissao = await requestRecordingPermissionsAsync();
      if (!permissao.granted) {
        Alert.alert('Microfone bloqueado', 'Libere o microfone para o app nos ajustes do celular para gravar a reunião.');
        return;
      }
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true, ...(GRAVAR_EM_SEGUNDO_PLANO ? { allowsBackgroundRecording: true, shouldPlayInBackground: true } : {}) });
      await gravador.prepareToRecordAsync();
      gravador.record();
      uploadId.current = novoUploadId();
      await activateKeepAwakeAsync(TAG_TELA_ACESA);
      setErroEnvio(null);
      setFase('gravando');
      vibrar();
    } catch (e) {
      Alert.alert('Não deu para gravar', mensagemDoErro(e));
    }
  }

  function pausarOuContinuar() {
    if (fase === 'gravando') {
      gravador.pause();
      setFase('pausado');
    } else if (fase === 'pausado') {
      gravador.record();
      setFase('gravando');
    }
  }

  async function parar() {
    const segundos = (situacao.durationMillis || gravador.currentTime * 1000) / 1000;
    await gravador.stop();
    void deactivateKeepAwake(TAG_TELA_ACESA);
    await setAudioModeAsync({ allowsRecording: false }).catch(() => undefined);
    return { uri: gravador.uri, segundos };
  }

  function encerrar() {
    Alert.alert('Encerrar a gravação?', 'O áudio vai para o portal, que transcreve e monta a ata. Você acompanha o andamento aqui.', [
      { text: 'Continuar gravando', style: 'cancel' },
      {
        text: 'Encerrar e enviar',
        onPress: () =>
          void (async () => {
            try {
              setFase('enviando');
              const { uri, segundos } = await parar();
              if (!uri) throw new Error('O celular não entregou o arquivo da gravação.');
              const g = await guardarGravacao(uri, campos('gravador', uploadId.current), { nome: 'gravacao.m4a', tipo: 'audio/mp4', duracao_segundos: segundos, copiar: false });
              recarregarLocais();
              await enviar(g);
            } catch (e) {
              setFase('parado');
              setErroEnvio(mensagemDoErro(e));
              recarregarLocais();
            }
          })(),
      },
    ]);
  }

  function descartarGravacao() {
    Alert.alert('Descartar a gravação?', 'O áudio gravado até agora será apagado deste celular. Não dá para desfazer.', [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Descartar',
        style: 'destructive',
        onPress: () =>
          void (async () => {
            const { uri } = await parar().catch(() => ({ uri: null }));
            if (uri) {
              try {
                const f = new File(uri);
                if (f.exists) f.delete();
              } catch {
                // já não existe
              }
            }
            setFase('parado');
          })(),
      },
    ]);
  }

  async function escolherArquivo() {
    const r = await DocumentPicker.getDocumentAsync({ type: ['audio/*', 'video/mp4'], copyToCacheDirectory: true });
    if (r.canceled || !r.assets?.length) return;
    const a = r.assets[0];
    try {
      const g = await guardarGravacao(a.uri, campos('arquivo', novoUploadId()), { nome: a.name || 'audio.m4a', tipo: a.mimeType, duracao_segundos: 0, copiar: true });
      recarregarLocais();
      await enviar(g);
    } catch (e) {
      setFase('parado');
      setErroEnvio(mensagemDoErro(e));
    }
  }

  function apagarLocal(g: GravacaoLocal) {
    Alert.alert('Apagar esta gravação?', 'O áudio sai deste celular e não vai para o portal. Não dá para desfazer.', [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Apagar', style: 'destructive', onPress: () => void apagarGravacaoLocal(g.upload_id).then(recarregarLocais) },
    ]);
  }

  const gravando = fase === 'gravando' || fase === 'pausado';
  const abertasNoPortal = pendentes.data ?? [];

  return (
    <Tela>
      <BarraDetalhe titulo="Gravar reunião" />
      <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <Cartao style={{ padding: 20, gap: 16, alignItems: 'center' }}>
          <View
            style={{
              width: 112,
              height: 112,
              borderRadius: 56,
              alignItems: 'center',
              justifyContent: 'center',
              backgroundColor: comAlfa(gravando ? estado.perigo : marca[500], fase === 'gravando' ? 0.18 : 0.1),
            }}>
            {fase === 'enviando' ? (
              <ActivityIndicator size="large" color={marca[500]} />
            ) : (
              <Icone nome={fase === 'pausado' ? 'pause' : 'mic'} tamanho={52} cor={gravando ? estado.perigo : marca[500]} />
            )}
          </View>
          <Texto variante="display" style={{ fontVariant: ['tabular-nums'] }}>
            {relogio(gravando ? situacao.durationMillis : 0)}
          </Texto>
          <Texto variante="legenda" tom="suave" style={{ textAlign: 'center' }}>
            {fase === 'gravando'
              ? 'Gravando. Deixe o celular perto de quem fala.'
              : fase === 'pausado'
                ? 'Pausada. Toque em Continuar para seguir gravando.'
                : fase === 'enviando'
                  ? progresso && progresso.total > 1
                    ? `Enviando o áudio (${progresso.feitas}/${progresso.total})…`
                    : 'Enviando o áudio…'
                  : 'Grave a reunião e o portal monta a ata: resumo, decisões e tarefas.'}
          </Texto>
          {fase === 'enviando' && progresso ? (
            <View style={{ alignSelf: 'stretch', height: 8, borderRadius: 4, backgroundColor: cores.superficie3, overflow: 'hidden' }}>
              <View style={{ width: `${Math.max(4, Math.round((100 * progresso.feitas) / Math.max(1, progresso.total)))}%`, height: '100%', backgroundColor: marca[500] }} />
            </View>
          ) : null}

          {fase === 'parado' ? (
            <View style={{ alignSelf: 'stretch', gap: 10 }}>
              <Botao titulo="Começar a gravar" icone="mic" tamanho="lg" onPress={() => void comecar()} />
              <Botao titulo="Enviar um áudio do celular" icone="document-attach-outline" variante="secundario" onPress={() => void escolherArquivo()} />
            </View>
          ) : gravando ? (
            <View style={{ alignSelf: 'stretch', gap: 10 }}>
              <View className="flex-row gap-3">
                <Botao
                  titulo={fase === 'pausado' ? 'Continuar' : 'Pausar'}
                  icone={fase === 'pausado' ? 'play' : 'pause'}
                  variante="secundario"
                  larguraTotal={false}
                  style={{ flex: 1 }}
                  onPress={pausarOuContinuar}
                />
                <Botao titulo="Encerrar e enviar" icone="stop" larguraTotal={false} style={{ flex: 1 }} onPress={encerrar} />
              </View>
              <Botao titulo="Descartar gravação" icone="trash-outline" variante="fantasma" tamanho="sm" onPress={descartarGravacao} />
            </View>
          ) : null}
        </Cartao>

        {gravando && !GRAVAR_EM_SEGUNDO_PLANO ? (
          <Aviso icone="phone-portrait-outline" cor={estado.alerta}>
            Deixe o app aberto: a tela fica acesa enquanto grava. Se você sair do app, a gravação pausa e continua quando voltar.
          </Aviso>
        ) : null}

        {erroEnvio ? (
          <Aviso icone="cloud-offline-outline" cor={estado.perigo}>
            {`${erroEnvio} A gravação ficou guardada neste celular: envie de novo abaixo.`}
          </Aviso>
        ) : null}

        <Secao icone="create-outline" titulo="Sobre a reunião">
          <Campo rotulo="Título" value={titulo} onChangeText={setTitulo} placeholder="Ex.: Reunião de resultados da loja" maxLength={255} editable={fase !== 'enviando'} />
          {opcoes.data?.evento ? (
            <View className="flex-row items-center gap-2">
              <Icone nome="calendar-outline" tamanho={16} cor={marca[500]} />
              <Texto variante="legenda" tom="suave" className="flex-1" numberOfLines={2}>
                {`A ata fica ligada ao evento "${opcoes.data.evento.titulo}".`}
              </Texto>
            </View>
          ) : null}
          <Papeis papeis={papeis} opcoes={opcoes.data?.papeis ?? []} aoMudar={setPapeis} desativado={fase === 'enviando'} />
        </Secao>

        {locais.length ? (
          <Secao icone="phone-portrait-outline" titulo={`Neste celular, sem enviar (${locais.length})`} cor={estado.alerta}>
            {locais.map((g) => (
              <View key={g.upload_id} className="gap-2" style={{ paddingVertical: 4 }}>
                <Texto variante="corpoForte" numberOfLines={1}>
                  {g.titulo || 'Reunião sem título'}
                </Texto>
                <Texto variante="legenda" tom="fraco">
                  {[g.origem === 'arquivo' ? 'Áudio escolhido' : 'Gravado no app', tempoRelativo(g.criada_em), g.duracao_segundos ? duracao(g.duracao_segundos) : null].filter(Boolean).join(' · ')}
                </Texto>
                <View className="flex-row gap-2">
                  <Botao titulo="Enviar agora" icone="cloud-upload-outline" tamanho="sm" larguraTotal={false} style={{ flex: 1 }} desativado={ocupado} onPress={() => void enviar(g)} />
                  <Botao titulo="Apagar" icone="trash-outline" variante="secundario" tamanho="sm" larguraTotal={false} desativado={ocupado} onPress={() => apagarLocal(g)} />
                </View>
              </View>
            ))}
          </Secao>
        ) : null}

        {abertasNoPortal.length ? (
          <Secao icone="cloud-outline" titulo="Em andamento no portal" cor={estado.info}>
            {abertasNoPortal.map((x) => (
              <Pressionavel
                key={x.id}
                onPress={() => router.push({ pathname: '/modulo/agenda/transcricao/[id]', params: { id: String(x.id) } } as unknown as Href)}
                accessibilityLabel={`Abrir ${x.titulo}`}
                style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 4 }}>
                <View className="flex-1 gap-0.5">
                  <Texto numberOfLines={1}>{x.titulo}</Texto>
                  <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                    {x.status === 'recording'
                      ? `${x.partes_recebidas} parte${x.partes_recebidas === 1 ? '' : 's'} no portal${x.ultima_parte_em ? ` · última ${tempoRelativo(x.ultima_parte_em)}` : ''}`
                      : `${x.etapa_rotulo ?? 'Na fila'} · ${x.progresso_pct}%`}
                  </Texto>
                </View>
                <Selo texto={x.status === 'recording' ? 'Gravando' : 'Processando'} cor={COR_STATUS_TRANSCRICAO[x.status] ?? '#6B7280'} />
                <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
              </Pressionavel>
            ))}
          </Secao>
        ) : null}
      </ScrollView>
    </Tela>
  );
}

function Aviso({ icone, cor, children }: { icone: Parameters<typeof Icone>[0]['nome']; cor: string; children: string }) {
  return (
    <Cartao style={{ padding: 14, flexDirection: 'row', gap: 10, alignItems: 'flex-start', borderColor: comAlfa(cor, 0.45) }}>
      <Icone nome={icone} tamanho={18} cor={cor} />
      <Texto variante="legenda" tom="suave" className="flex-1">
        {children}
      </Texto>
    </Cartao>
  );
}

/** Quem está na reunião e o papel de cada um (até 12, como na web): ajuda a IA a separar as falas. */
function Papeis({ papeis, opcoes, aoMudar, desativado }: { papeis: PapelParticipante[]; opcoes: string[]; aoMudar: (p: PapelParticipante[]) => void; desativado?: boolean }) {
  const padrao = opcoes.includes('Participante') ? 'Participante' : (opcoes[0] ?? 'Participante');
  function trocar(i: number, parte: Partial<PapelParticipante>) {
    aoMudar(papeis.map((x, j) => (j === i ? { ...x, ...parte } : x)));
  }
  return (
    <View className="gap-3">
      <Texto variante="rotulo" tom="suave">
        Participantes e papéis (opcional)
      </Texto>
      {papeis.map((x, i) => (
        <View key={i} className="gap-2">
          <View className="flex-row items-center gap-2">
            <View className="flex-1">
              <Campo value={x.name} onChangeText={(v) => trocar(i, { name: v })} placeholder="Nome" maxLength={80} editable={!desativado} />
            </View>
            <Pressionavel onPress={() => aoMudar(papeis.filter((_, j) => j !== i))} accessibilityLabel="Tirar participante" style={{ padding: 8 }}>
              <Icone nome="close-circle-outline" tamanho={22} cor={estado.perigo} />
            </Pressionavel>
          </View>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 6 }}>
            {opcoes.map((papel) => (
              <Chip key={papel} rotulo={papel} ativo={x.role === papel} onPress={() => trocar(i, { role: papel })} />
            ))}
          </ScrollView>
        </View>
      ))}
      {papeis.length < 12 ? (
        <Botao titulo="Adicionar participante" icone="person-add-outline" variante="secundario" tamanho="sm" desativado={desativado} onPress={() => aoMudar([...papeis, { name: '', role: padrao }])} />
      ) : null}
    </View>
  );
}
