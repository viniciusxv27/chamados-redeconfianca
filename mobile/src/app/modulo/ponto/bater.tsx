/**
 * Bater ponto no app — o mesmo fluxo do botão do portal (tangerino.views.api_bater_ponto):
 * confirma, tira a selfie (câmera frontal), pega a localização (se a pessoa liberar) e manda.
 * O servidor confere tudo de novo (interruptor do RH, vínculo, foto, volta mínima do almoço) e
 * a resposta da Sólides aparece na tela. Também mostra a trava de jornada (/ponto/bloqueado/),
 * a marcação retroativa e o pedido de ajuste na Sólides, quando ligados.
 */
import * as Haptics from 'expo-haptics';
import * as Location from 'expo-location';
import { useEffect, useState } from 'react';
import { Alert, View } from 'react-native';

import { CameraPonto } from '@/components/modulos/ponto/camera-ponto';
import { CampoData, CampoHora, EscolhaEmChips, dataDoIso, isoDaData } from '@/components/modulos/ponto/campos';
import { FolhaAjusteSolides } from '@/components/modulos/ponto/ajuste-solides';
import { Folha } from '@/components/modulos/ponto/folha';
import { AZUL_PONTO, Batidas, diaPorExtenso, Faixa, isoDoDia } from '@/components/modulos/ponto/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { Botao, BotaoGradiente, Campo, Cartao, Entrada, Icone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useBaterPonto, useEstadoBater, useJornada, useMarcacoes, useOpcoesAjuste, useReconferirJornada } from '@/hooks/modulos/ponto';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { CorpoBater, EstadoBater, RespostaBater } from '@/services/modulos/ponto';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const COR_SITUACAO: Record<NonNullable<EstadoBater['situacao']>, string> = {
  SEM_ENTRADA: '#6B7280',
  TRABALHANDO: estado.sucesso,
  EM_INTERVALO: estado.alerta,
  ENCERRADO: AZUL_PONTO,
};

/** Localização do momento (como o navegador): negar não impede o ponto — o servidor avisa que não foi junto. */
async function localizacao(): Promise<{ latitude: number; longitude: number } | null> {
  try {
    const permissao = await Location.requestForegroundPermissionsAsync();
    if (!permissao.granted) return null;
    const pos = await Promise.race([
      Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.High }),
      new Promise<null>((ok) => setTimeout(() => ok(null), 12000)),
    ]);
    return pos ? { latitude: pos.coords.latitude, longitude: pos.coords.longitude } : null;
  } catch {
    return null;
  }
}

function horaAgora() {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

type Retroativa = { dia: string; hora: string; justificativa: string; observacao: string };

export default function BaterPonto() {
  const cores = useCores();
  const consulta = useEstadoBater();
  const jornada = useJornada();
  const reconferir = useReconferirJornada();
  const registrar = useBaterPonto();
  const e = consulta.data;
  const ajustes = useOpcoesAjuste(!!e?.vinculado && jornada.isSuccess && !jornada.data.bloqueado);
  // As batidas de cada dia (para escolher qual ajustar) vêm do "Meu ponto", só quando o ajuste está ligado.
  const painel = useMarcacoes(!!ajustes.data?.ligado);

  const [camera, setCamera] = useState<null | { titulo: string; corpo: (foto: string) => Promise<CorpoBater> }>(null);
  const [retro, setRetro] = useState<Retroativa | null>(null);
  // iOS não abre um Modal enquanto outro fecha: a folha da retroativa sai antes de a câmera entrar.
  const [retroOculta, setRetroOculta] = useState(false);
  const [erroRetro, setErroRetro] = useState<string | null>(null);
  const [ajusteDia, setAjusteDia] = useState<string | null>(null);
  const [agora, setAgora] = useState(() => Date.now());

  // O cronômetro corre enquanto a pessoa está DENTRO (par aberto), como o da web.
  useEffect(() => {
    if (!e?.dentro) return;
    const id = setInterval(() => setAgora(Date.now()), 1000);
    return () => clearInterval(id);
  }, [e?.dentro]);

  function trabalhado() {
    if (!e) return '—';
    if (!e.dentro) return e.trabalhado ?? '00:00';
    const base = e.trabalhado_segundos + Math.max(0, Math.floor((agora - Date.parse(e.agora)) / 1000));
    const h = Math.floor(base / 3600);
    const m = Math.floor((base % 3600) / 60);
    const s = base % 60;
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  function mostrarResultado(r: RespostaBater, retroativa = false) {
    if (r.sucesso) {
      void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
      const avisos = r.avisos?.length ? `\n\nAtenção: ${r.avisos.join(' e ')}.` : '';
      Alert.alert(retroativa ? 'Marcação retroativa registrada' : 'Ponto registrado', `${retroativa ? 'Enviada à Sólides' : `Registrado às ${r.hora ?? horaAgora()}`}${r.nsr ? ` (NSR ${r.nsr})` : ''}.${avisos}`);
      return;
    }
    void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
    const botoes: { text: string; onPress?: () => void }[] = [{ text: 'Entendi' }];
    if (r.url_relogio_web) botoes.push({ text: 'Abrir relógio da Sólides', onPress: () => void abrirNoPortal(r.url_relogio_web as string, 'Relógio da Sólides') });
    Alert.alert('O ponto NÃO foi registrado', r.erro ?? 'Não foi possível registrar.', botoes);
  }

  function enviar(corpo: CorpoBater, retroativa = false) {
    registrar.mutate(corpo, {
      onSuccess: (r) => {
        setCamera(null);
        if (retroativa && r.sucesso) {
          setRetro(null);
          setRetroOculta(false);
        } else if (retroativa) setTimeout(() => setRetroOculta(false), 450);
        mostrarResultado(r, retroativa);
      },
      onError: (err) => {
        void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
        Alert.alert('O ponto NÃO foi registrado', mensagemDoErro(err));
      },
    });
  }

  function baterAgora() {
    if (!e) return;
    const acao = e.proxima_acao === 'ENTRADA' ? 'entrada' : 'saída';
    Alert.alert(`Bater ${acao} agora?`, `Vai para a Sólides com o horário do servidor (${horaAgora()}), a sua foto e a localização, se você liberar.`, [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: 'Continuar',
        onPress: () =>
          setCamera({
            titulo: `Foto para bater ${acao}`,
            corpo: async (foto) => {
              const pos = await localizacao();
              return { foto, ...(pos ?? {}) };
            },
          }),
      },
    ]);
  }

  function enviarRetroativa() {
    if (!retro || !e) return;
    setErroRetro(null);
    const iso = isoDaData(retro.dia);
    if (!iso || !/^\d{2}:\d{2}$/.test(retro.hora)) {
      setErroRetro('Informe a data e a hora.');
      return;
    }
    const just = e.justificativas.find((j) => String(j.id) === retro.justificativa);
    if (!just) {
      setErroRetro('Escolha a justificativa.');
      return;
    }
    const corpo = (foto?: string): CorpoBater => ({
      atrasado: true,
      quando: `${iso}T${retro.hora}`,
      justificativa_id: just.id,
      justificativa_texto: just.nome,
      observacao: retro.observacao,
      ...(foto ? { foto } : {}),
    });
    Alert.alert('Registrar a marcação esquecida?', `${dataDoIso(iso)} às ${retro.hora}: vai para a Sólides como retroativa e fica sujeita à aprovação do gestor.`, [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Registrar',
        onPress: () => {
          // A view confere a foto antes de tudo quando a empresa exige: a retroativa vai com selfie também.
          if (e.exige_foto) {
            setRetroOculta(true);
            setTimeout(() => setCamera({ titulo: 'Foto da marcação retroativa', corpo: async (foto) => corpo(foto) }), 450);
          } else enviar(corpo(), true);
        },
      },
    ]);
  }

  const bloqueio = jornada.data?.bloqueado ? jornada.data.motivo : null;
  const st = e?.situacao ? COR_SITUACAO[e.situacao] : cores.texto3;
  const ajustesLigado = !!ajustes.data?.ligado;

  return (
    <TelaModulo
      esqueleto="painel"
      titulo="Bater ponto"
      subtitulo={diaPorExtenso(isoDoDia(new Date()))}
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => {
        void consulta.refetch();
        void jornada.refetch();
      }}
      atualizando={consulta.isRefetching}>
      {e ? (
        <>
          {bloqueio ? (
            <Entrada indice={0}>
              <Cartao style={{ padding: 16, gap: 10, borderColor: comAlfa(estado.alerta, 0.5) }}>
                <View className="flex-row items-center gap-2">
                  <Icone nome={bloqueio.motivo === 'EM_ALMOCO' ? 'restaurant-outline' : 'lock-closed-outline'} tamanho={20} cor={estado.alerta} />
                  <Texto variante="corpoForte" className="flex-1">
                    {bloqueio.titulo}
                  </Texto>
                </View>
                <Texto variante="legenda" tom="suave">
                  {bloqueio.texto}
                </Texto>
                {bloqueio.motivo === 'EM_ALMOCO' && bloqueio.falta_para_o_minimo ? (
                  <Texto variante="legenda" style={{ color: estado.alerta }}>
                    A volta libera em {bloqueio.falta_para_o_minimo} minuto(s).
                  </Texto>
                ) : null}
                <Botao
                  titulo="Já bati, conferir de novo"
                  variante="secundario"
                  icone="refresh"
                  tamanho="sm"
                  carregando={reconferir.isPending}
                  onPress={() =>
                    reconferir.mutate(undefined, {
                      onSuccess: (j) => !j.bloqueado && Alert.alert('Ponto em dia', 'Bom trabalho! O portal já está liberado.'),
                      onError: (err) => Alert.alert('Não deu para conferir', mensagemDoErro(err)),
                    })
                  }
                />
              </Cartao>
            </Entrada>
          ) : null}

          {!e.integracao_ativa ? <Faixa icone="power-outline" texto="A integração com o ponto está desligada." cor={cores.texto3} /> : null}
          {!e.vinculado ? <Faixa icone="link-outline" texto="Seu usuário ainda não está ligado ao ponto da Sólides. Fale com o RH." cor={estado.alerta} /> : null}
          {e.isento ? <Faixa icone="checkmark-circle-outline" texto="Você está dispensado de bater ponto." cor={estado.sucesso} /> : null}
          {e.vinculado && e.integracao_ativa && !e.disponivel ? (
            <Faixa icone="cloud-offline-outline" texto="A Sólides não respondeu agora: o status do dia não veio. Puxe para atualizar." cor={estado.perigo} />
          ) : null}

          {e.disponivel ? (
            <Entrada indice={1}>
              <Cartao style={{ padding: 18, gap: 14 }}>
                <View className="flex-row items-center gap-3">
                  <View style={{ width: 46, height: 46, borderRadius: 15, backgroundColor: comAlfa(st, 0.14), alignItems: 'center', justifyContent: 'center' }}>
                    <Icone nome={e.dentro ? 'play-circle' : e.situacao === 'EM_INTERVALO' ? 'cafe-outline' : 'time-outline'} tamanho={24} cor={st} />
                  </View>
                  <View className="flex-1">
                    <Texto variante="rotulo" tom="fraco">
                      Agora
                    </Texto>
                    <Texto variante="corpoForte" numberOfLines={2}>
                      {e.rotulo}
                    </Texto>
                  </View>
                  <View className="items-end">
                    <Texto variante="titulo2" style={{ fontVariant: ['tabular-nums'] }}>
                      {trabalhado()}
                    </Texto>
                    <Texto variante="legenda" tom="fraco">
                      trabalhado hoje
                    </Texto>
                  </View>
                </View>
                <Batidas eventos={e.eventos} vazio="Nenhuma marcação hoje ainda." />
                <View className="flex-row flex-wrap gap-x-4 gap-y-2">
                  {e.marcos.map((m) => (
                    <View key={m.rotulo} className="flex-row items-center gap-1.5">
                      <Icone nome={m.feito ? 'checkmark-circle' : 'ellipse-outline'} tamanho={16} cor={m.feito ? estado.sucesso : cores.texto3} />
                      <Texto variante="legenda" tom={m.feito ? 'padrao' : 'fraco'}>
                        {m.rotulo}
                      </Texto>
                    </View>
                  ))}
                </View>
              </Cartao>
            </Entrada>
          ) : null}

          {e.avisos.map((a) => (
            <Faixa key={a.chave} icone="alarm-outline" texto={`${a.titulo}. ${a.texto}`} cor={estado.alerta} />
          ))}

          {e.pode_bater ? (
            <Entrada indice={2}>
              <View className="gap-2">
                <BotaoGradiente
                  titulo={`Bater ${e.proxima_acao === 'ENTRADA' ? 'entrada' : 'saída'}`}
                  icone="camera"
                  carregando={registrar.isPending && !retro}
                  desativado={!e.vinculado || (!e.volta_liberada && e.situacao === 'EM_INTERVALO')}
                  onPress={baterAgora}
                />
                {!e.volta_liberada && e.situacao === 'EM_INTERVALO' ? (
                  <Texto variante="legenda" style={{ color: estado.alerta }} className="text-center">
                    O intervalo precisa ter pelo menos {e.almoco_minimo_minutos} minutos. Faltam {e.falta_para_volta} minuto(s) para registrar a volta.
                  </Texto>
                ) : (
                  <Texto variante="legenda" tom="fraco" className="text-center">
                    Abre a câmera: a Sólides exige foto na marcação. A localização vai junto se você liberar.
                  </Texto>
                )}
              </View>
            </Entrada>
          ) : e.registro_indisponivel ? (
            <Cartao style={{ padding: 16, gap: 10, borderColor: comAlfa(estado.alerta, 0.45) }}>
              <Texto variante="corpoForte" style={{ color: estado.alerta }}>
                Registro pelo portal fora do ar
              </Texto>
              <Texto variante="legenda" tom="suave">
                A Sólides desativou o serviço que recebia a batida pelo portal. Bata pelo app Sólides Ponto ou pelo relógio web (código do empregador e o seu PIN).
              </Texto>
              <Botao titulo="Abrir relógio da Sólides" icone="open-outline" tamanho="sm" onPress={() => void abrirNoPortal(e.url_relogio_web, 'Relógio da Sólides')} />
            </Cartao>
          ) : (
            <Faixa icone="information-circle-outline" texto="O registro de ponto pelo portal está desligado. Para bater o ponto, use o aplicativo do Tangerino (Sólides)." cor={cores.texto3} />
          )}

          {e.pendencias.length ? (
            <Cartao style={{ padding: 16, gap: 12, borderColor: comAlfa(estado.alerta, 0.45) }}>
              <Texto variante="corpoForte" style={{ color: estado.alerta }}>
                {e.pendencias.length} dia{e.pendencias.length > 1 ? 's' : ''} com ponto em aberto
              </Texto>
              <Texto variante="legenda" tom="suave">
                Você bateu a entrada e não bateu a saída nesses dias.
              </Texto>
              {e.pendencias.map((p) => (
                <View key={p.entrada} className="gap-2">
                  <Texto variante="corpoForte" style={{ textTransform: 'capitalize' }}>
                    {diaPorExtenso(p.dia)}
                  </Texto>
                  <Texto variante="legenda" tom="fraco">
                    Entrada às {p.hora}, sem saída
                  </Texto>
                  <View className="flex-row flex-wrap gap-2">
                    {e.pode_atrasado ? (
                      <Botao titulo="Registrar marcação" icone="time-outline" tamanho="sm" larguraTotal={false} onPress={() => setRetro({ dia: dataDoIso(p.dia), hora: '18:00', justificativa: '', observacao: '' })} />
                    ) : null}
                    {ajustesLigado ? (
                      <Botao titulo="Pedir ajuste" icone="create-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setAjusteDia(p.dia)} />
                    ) : null}
                  </View>
                </View>
              ))}
            </Cartao>
          ) : null}

          {e.pode_atrasado ? (
            <Botao titulo="Registrar marcação esquecida" icone="time-outline" variante="secundario" onPress={() => setRetro({ dia: dataDoIso(isoDoDia(new Date())), hora: '', justificativa: '', observacao: '' })} />
          ) : null}
          {ajustesLigado ? (
            <Botao titulo="Ajustar uma batida de hoje" icone="create-outline" variante="fantasma" onPress={() => setAjusteDia(isoDoDia(new Date()))} />
          ) : null}
        </>
      ) : null}

      <CameraPonto
        aberta={!!camera}
        titulo={camera?.titulo ?? ''}
        rotuloConfirmar="Registrar ponto"
        enviando={registrar.isPending}
        aoFechar={() => {
          setCamera(null);
          if (retro) setTimeout(() => setRetroOculta(false), 450);
        }}
        aoConfirmar={(foto) => {
          if (!camera) return;
          const retroativa = !!retro;
          void camera.corpo(foto).then((corpo) => enviar(corpo, retroativa));
        }}
      />

      <Folha aberta={!!retro && !retroOculta} titulo="Marcação esquecida" aoFechar={() => setRetro(null)}>
        {retro && e ? (
          <>
            <View className="flex-row gap-3">
              <View style={{ flex: 1.4 }}>
                <CampoData rotulo="Data" valor={retro.dia} aoMudar={(v) => setRetro({ ...retro, dia: v })} atalhos={false} />
              </View>
              <View className="flex-1">
                <CampoHora rotulo="Hora" valor={retro.hora} aoMudar={(v) => setRetro({ ...retro, hora: v })} />
              </View>
            </View>
            {e.justificativas.length ? (
              <EscolhaEmChips
                rotulo="Justificativa"
                opcoes={e.justificativas.map((j) => ({ valor: String(j.id), rotulo: j.nome }))}
                valor={retro.justificativa}
                aoEscolher={(v) => setRetro({ ...retro, justificativa: v })}
              />
            ) : (
              <Faixa icone="alert-circle-outline" texto="A Sólides não devolveu as justificativas agora. Tente mais tarde." cor={estado.alerta} />
            )}
            <Campo rotulo="Observação (opcional)" placeholder="Ex.: esqueci de bater a saída" value={retro.observacao} onChangeText={(v) => setRetro({ ...retro, observacao: v })} multiline />
            <Texto variante="legenda" tom="fraco">
              A marcação vai para o Tangerino como retroativa e fica sujeita à aprovação do gestor.
            </Texto>
            {erroRetro ? (
              <Texto variante="legenda" tom="perigo">
                {erroRetro}
              </Texto>
            ) : null}
            <Botao titulo="Registrar" icone="checkmark" carregando={registrar.isPending} onPress={enviarRetroativa} />
          </>
        ) : null}
      </Folha>

      {ajusteDia && ajustes.data ? (
        <FolhaAjusteSolides
          aberta
          dia={ajusteDia}
          eventos={painel.data?.dias.find((d) => d.dia === ajusteDia)?.eventos ?? (ajusteDia === isoDoDia(new Date()) ? (e?.eventos ?? []) : [])}
          justificativas={ajustes.data.justificativas}
          tipos={ajustes.data.tipos}
          aoFechar={() => setAjusteDia(null)}
          aoConcluir={(msg) => Alert.alert('Ajuste de ponto', msg)}
        />
      ) : null}
    </TelaModulo>
  );
}
