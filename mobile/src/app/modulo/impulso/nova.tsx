import * as Haptics from 'expo-haptics';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';
import Animated, { FadeIn, FadeInDown } from 'react-native-reanimated';

import {
  ArquivosEscolhidos,
  Aviso,
  CampoData,
  CampoFormatado,
  EscolhaDePessoas,
  EscolhaEmChips,
  Interruptor,
  OpcaoGrande,
  dataDoIso,
  isoDaData,
} from '@/components/modulos/impulso/form';
import { BarraDetalhe, Botao, BotaoIcone, Campo, Cartao, CabecalhoGrande, EsqueletoDetalhe, EstadoErro, Icone, Pressionavel, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import { useCriarMeta, useFormularioMeta } from '@/hooks/modulos/impulso';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { ArquivoLocal, FormularioMeta, NovaMeta } from '@/services/modulos/impulso';
import { abrirNoPortal } from '@/utils/links';

/**
 * Lançar meta (o "Nova meta" de /impulso/metas/nova/): gestor cria para a equipe (e outra área vai para
 * aprovação de lá), colaborador pede ao gestor do setor ou cria para ADM de loja, SUPERADMIN escolhe se
 * passa pelo gestor. Quem decide tudo é o portal — esta tela só mostra as mesmas escolhas e avisos.
 * Aceita ?tarefa=&colaborador= (tarefa de reunião da agenda: a meta guarda de onde veio).
 */
export default function NovaMetaImpulso() {
  const p = useLocalSearchParams<{ tarefa?: string; colaborador?: string }>();
  const tarefa = Number(p.tarefa) || null;
  const colaborador = Number(p.colaborador) || null;
  const { data, isPending, isError, error, refetch } = useFormularioMeta(tarefa, colaborador);

  return (
    <Tela>
      <BarraDetalhe
        titulo="Nova meta"
        direita={<BotaoIcone icone="open-outline" rotulo="Abrir o formulário no portal" onPress={() => abrirNoPortal(`/impulso/metas/nova/${tarefa ? `?tarefa=${tarefa}&colaborador=${colaborador ?? ''}` : ''}`)} />}
      />
      {isPending ? (
        <View className="p-5">
          <EsqueletoDetalhe />
        </View>
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
      ) : data.ja_no_impulso ? (
        <JaNoImpulso aviso={data.ja_no_impulso} />
      ) : data.bloqueado ? (
        <View className="p-5">
          <Aviso cor={estado.alerta} icone="person-outline">
            <Texto variante="corpoForte">Ainda não há gestor do Impulso no seu setor</Texto>
            <Texto variante="legenda" tom="suave">
              {data.mensagem_bloqueio ?? ''}
            </Texto>
          </Aviso>
        </View>
      ) : (
        <Formulario dados={data} tarefa={tarefa} />
      )}
    </Tela>
  );
}

function JaNoImpulso({ aviso }: { aviso: { meta_id: number | null; mensagem: string } }) {
  return (
    <View className="gap-4 p-5">
      <Aviso cor={estado.info} icone="information-circle-outline">
        <Texto>{aviso.mensagem}</Texto>
      </Aviso>
      {aviso.meta_id ? <Botao titulo="Abrir a meta" icone="arrow-forward" onPress={() => router.replace(`/modulo/impulso/${aviso.meta_id}` as Href)} /> : null}
    </View>
  );
}

function Formulario({ dados, tarefa }: { dados: FormularioMeta; tarefa: number | null }) {
  const cores = useCores();
  const criar = useCriarMeta();
  const gestor = dados.sou_gestor;
  const sa = dados.sou_superadmin;
  const temParaMim = dados.gestores_do_setor.length > 0;

  const [colab, setColab] = useState<number | null>(dados.preencher_colaborador ?? null);
  const [gestorDono, setGestorDono] = useState<number | null>(gestor ? dados.eu : temParaMim && dados.gestores_do_setor.length === 1 ? dados.gestores_do_setor[0].id : null);
  const [aprovador, setAprovador] = useState<number | null>(null);
  const [precisa, setPrecisa] = useState<'sim' | 'nao'>('sim');
  const [enviarAprov, setEnviarAprov] = useState(false);
  const [titulo, setTitulo] = useState(dados.preenchido.titulo);
  const [descricao, setDescricao] = useState(dados.preenchido.descricao);
  const [itens, setItens] = useState<string[]>(['']);
  const [prioridade, setPrioridade] = useState(dados.prioridade_padrao);
  const [recorrencia, setRecorrencia] = useState('UNICA');
  const [diasUteis, setDiasUteis] = useState(false);
  const [prazo, setPrazo] = useState(dataDoIso(dados.preenchido.prazo));
  const [participantes, setParticipantes] = useState<number[]>([]);
  const [parceiros, setParceiros] = useState<number[]>([]);
  const [foto, setFoto] = useState<ArquivoLocal[]>([]);
  const [audio, setAudio] = useState<ArquivoLocal[]>([]);
  const [erros, setErros] = useState<Record<string, string>>({});

  // ── O que a tela do portal calcula no navegador (meta_form.html, impChecarArea/impFluxoSuperadmin) ──
  const infoBruta = gestor && colab ? dados.fora_da_area[String(colab)] : undefined;
  const info = sa && !enviarAprov ? undefined : infoBruta; // SUPERADMIN criando direto: a aprovação é dele
  const admForaDaArea = !!info?.adm_loja;
  const outraArea = !!info && !admForaDaArea;
  const gestoresDeLa = info?.gestores ?? [];
  const souODono = gestorDono === dados.eu;
  const saPedeComigo = gestor && sa && enviarAprov && !!colab && !outraArea && !(admForaDaArea && !souODono) && souODono;
  const gestoresSA = saPedeComigo && colab ? (dados.gestores_da_area_sa[String(colab)] ?? []) : [];
  const paraAdm = !gestor && colab != null; // colaborador escolhendo alguém de ADM's LOJAS
  const paraMim = !gestor && colab == null && temParaMim;

  let resumo: string;
  if (gestor) {
    if (sa && !enviarAprov) resumo = 'A meta entra direto no Kanban do colaborador, já aprovada por você.';
    else if (outraArea) resumo = 'Como é de outra área, a meta vai para aprovação antes de entrar no Kanban.';
    else if (admForaDaArea && !souODono) resumo = 'É ADM de loja de outra área: a meta vai para aprovação do gestor escolhido antes de entrar no Kanban.';
    else if (sa && enviarAprov && !souODono) resumo = 'A meta vai para aprovação do gestor escolhido antes de entrar no Kanban.';
    else if (saPedeComigo) resumo = 'A meta vai para aprovação de um gestor da área do colaborador antes de entrar no Kanban.';
    else resumo = 'A meta entra direto no Kanban do colaborador.';
  } else if (paraAdm) {
    resumo = 'Para alguém de ADM’s LOJAS: o gestor escolhido aprova antes e avalia a entrega no fim.';
  } else if (sa) {
    resumo = enviarAprov ? 'Vai para o gestor aprovar antes de entrar no seu Kanban.' : 'Entra no seu Kanban já aprovada por você.';
  } else {
    resumo = precisa === 'sim' ? 'O gestor do seu setor precisa aprovar antes de a meta entrar no seu Kanban e valer pontos.' : 'Entra no seu Kanban agora mesmo, sem esperar ninguém.';
  }

  const ajudaRecorrencia = dados.recorrencias.find((r) => r.valor === recorrencia)?.ajuda;

  function limpar(campo: string) {
    if (erros[campo]) setErros(({ [campo]: _, ...resto }) => resto);
  }

  function validar() {
    const e: Record<string, string> = {};
    if (gestor && !colab) e.colaborador = 'Escolha o colaborador.';
    if (!gestor && !paraMim && !paraAdm) e.paraQuem = 'Escolha para quem é a atividade.';
    if (paraMim && !gestorDono) e.gestor = dados.sou_adm_loja ? 'Escolha o gestor.' : 'Escolha um gestor do seu setor.';
    if (paraAdm && !aprovador) e.aprovador = 'Escolha o gestor que vai aprovar e avaliar a atividade.';
    if (outraArea && !gestoresDeLa.length) e.colaborador = 'Essa área não tem gestor do Impulso cadastrado — fale com o RH antes de criar a demanda.';
    if (saPedeComigo && !gestoresSA.length) e.colaborador = 'A área deste colaborador não tem outro gestor do Impulso para aprovar.';
    if (!titulo.trim()) e.titulo = 'Dê um título à meta.';
    if (!descricao.trim()) e.descricao = 'Descreva a meta.';
    const iso = isoDaData(prazo);
    if (!iso) e.prazo = 'Informe o prazo (DD/MM/AAAA).';
    else if (iso < dados.hoje) e.prazo = 'O prazo não pode ser anterior a hoje.';
    setErros(e);
    return Object.keys(e).length === 0;
  }

  function enviar(criarOutra: boolean) {
    if (!validar()) {
      if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning);
      return;
    }
    const corpo: NovaMeta = {
      titulo: titulo.trim(),
      descricao: descricao.trim(),
      prazo: isoDaData(prazo),
      prioridade,
      recorrencia,
      apenas_dias_uteis: recorrencia !== 'UNICA' && diasUteis,
      colaborador: colab,
      gestor: gestor ? (outraArea ? null : (gestorAuto?.id ?? gestorDono)) : paraMim ? gestorDono : null,
      gestor_aprovador: gestor ? (outraArea ? (aprovador ?? gestoresDeLa[0]?.id ?? null) : saPedeComigo ? (aprovador ?? gestoresSA[0]?.id ?? null) : null) : paraAdm ? aprovador : null,
      precisa_aprovacao: precisa,
      enviar_aprovacao: sa && enviarAprov,
      participantes: gestor ? participantes : [],
      parceiros,
      itens: itens.map((i) => i.trim()).filter(Boolean),
      tarefa,
      criar_outra: criarOutra,
      foto: foto[0] ?? null,
      audio: audio[0] ?? null,
    };
    criar.mutate(corpo, {
      onSuccess: (r) => {
        if ('conflito' in r) {
          Alert.alert('Já está no Impulso', r.erro, [
            { text: 'Fechar', style: 'cancel' },
            ...(r.meta_id ? [{ text: 'Abrir a meta', onPress: () => router.replace(`/modulo/impulso/${r.meta_id}` as Href) }] : []),
          ]);
          return;
        }
        if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        const texto = [r.mensagem, ...r.avisos].filter(Boolean).join('\n\n');
        if (criarOutra) {
          // Volta em branco, com o mesmo colaborador (o "Criar e criar outra" do portal).
          setTitulo('');
          setDescricao('');
          setItens(['']);
          setPrazo('');
          setParticipantes([]);
          setParceiros([]);
          setFoto([]);
          setAudio([]);
          Alert.alert('Pronto', texto);
          return;
        }
        router.replace(`/modulo/impulso/${r.meta_id}` as Href);
        if (texto) setTimeout(() => Alert.alert(r.aprovacao === 'APROVADA' ? 'Meta criada' : 'Enviada', texto), 350);
      },
      onError: () => {
        if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
      },
    });
  }

  const gestorAuto = colab != null ? (dados.gestor_auto?.[String(colab)] ?? null) : null;
  const gestoresItens = dados.gestores.map((g) => ({ id: g.id, nome: g.eu ? `${g.nome} (você)` : g.nome }));

  return (
    <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={{ paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <CabecalhoGrande titulo={gestor ? 'Nova meta' : 'Solicitar uma meta'} subtitulo="Confiar" />
        <View className="gap-5 px-5">
          <Animated.View entering={FadeInDown.duration(300)}>
            <Aviso cor={marca[500]} icone="information-circle-outline">
              <Texto variante="legenda">{resumo}</Texto>
            </Aviso>
          </Animated.View>

          {dados.tarefa ? (
            <Aviso cor={estado.sucesso} icone="clipboard-outline">
              <Texto variante="legenda">
                {`Tarefa da reunião${dados.tarefa.reuniao ? ` "${dados.tarefa.reuniao}"` : ''}. Confira os campos: a meta fica ligada a esta tarefa.`}
              </Texto>
            </Aviso>
          ) : null}

          {sa ? (
            <Cartao style={{ padding: 14 }}>
              <Interruptor
                rotulo="Enviar para aprovação do Gestor"
                ajuda={enviarAprov ? 'A meta segue a aprovação do gestor, como sempre.' : 'Desligado, a meta já entra aprovada por você, sem passar pelo gestor.'}
                valor={enviarAprov}
                aoMudar={(v) => {
                  setEnviarAprov(v);
                  setPrecisa(v ? 'sim' : 'nao');
                }}
              />
            </Cartao>
          ) : null}

          {gestor ? (
            <>
              <Seletor
                rotulo="Colaborador *"
                placeholder="Selecione…"
                itens={(dados.colaboradores ?? []).map((c) => ({ id: c.id, nome: c.nome, detalhe: c.setor ?? undefined }))}
                valor={colab}
                erro={erros.colaborador}
                aoEscolher={(id) => {
                  setColab(id);
                  // Gestor travado (regras_por_usuario): a atividade fica com o gestor responsável do colaborador.
                  const auto = dados.gestor_auto?.[String(id)];
                  if (auto) setGestorDono(auto.id);
                  setAprovador(auto ? auto.id : null);
                  limpar('colaborador');
                }}
              />
              {!outraArea ? (
                <View className="gap-1.5">
                  <Seletor
                    rotulo={admForaDaArea ? 'Gestor que aprova e avalia *' : 'Gestor responsável *'}
                    placeholder="Selecione…"
                    itens={gestorAuto && !gestoresItens.some((g) => g.id === gestorAuto.id) ? [...gestoresItens, gestorAuto] : gestoresItens}
                    valor={gestorAuto ? gestorAuto.id : gestorDono}
                    desativado={!!gestorAuto}
                    aoEscolher={(id) => {
                      setGestorDono(id);
                      setAprovador(null);
                    }}
                  />
                  {gestorAuto ? (
                    <Texto variante="legenda" style={{ color: estado.info }}>
                      {`Vinculada automaticamente ao gestor responsável do colaborador: ${gestorAuto.nome}.`}
                    </Texto>
                  ) : null}
                  <Texto variante="legenda" tom="fraco">
                    {admForaDaArea
                      ? 'ADM de loja de outra área: pode ser qualquer gestor do Impulso. Sendo você, a meta entra direto no Kanban; sendo outra pessoa, ela aprova antes e avalia no fim.'
                      : 'É quem avalia a meta no fim e aparece como responsável no card. Escolhendo outra pessoa, ela é avisada.'}
                  </Texto>
                </View>
              ) : (
                <Animated.View entering={FadeIn}>
                  <Aviso cor={estado.alerta} icone="time-outline">
                    <Texto variante="corpoForte">{`Colaborador de outra área (${info?.area ?? ''})`}</Texto>
                    <Texto variante="legenda" tom="suave">
                      A demanda não entra no Kanban direto: quem responde pela área dele precisa aprovar antes. Você acompanha o pedido em Solicitações.
                    </Texto>
                  </Aviso>
                  {gestoresDeLa.length ? (
                    <View className="mt-3">
                      <Seletor rotulo="Enviar para aprovação de" placeholder="Selecione…" itens={gestoresDeLa} valor={aprovador ?? gestoresDeLa[0].id} aoEscolher={setAprovador} />
                    </View>
                  ) : null}
                </Animated.View>
              )}
              {saPedeComigo ? (
                gestoresSA.length ? (
                  <Seletor rotulo="Enviar para aprovação de" placeholder="Selecione…" itens={gestoresSA} valor={aprovador ?? gestoresSA[0].id} aoEscolher={setAprovador} />
                ) : (
                  <Texto variante="legenda" tom="perigo">
                    A área deste colaborador não tem outro gestor do Impulso para aprovar. Escolha outro gestor responsável ou desligue &quot;Enviar para aprovação do Gestor&quot;.
                  </Texto>
                )
              ) : null}
            </>
          ) : (
            <>
              {dados.adms_lojas?.length ? (
                <View className="gap-1.5">
                  <Seletor
                    rotulo="Para quem é a atividade? *"
                    placeholder="Escolha"
                    itens={[...(temParaMim ? [{ id: 0, nome: 'Para mim' }] : []), ...dados.adms_lojas.map((c) => ({ id: c.id, nome: c.nome, detalhe: c.setor ? `ADM's LOJAS — ${c.setor}` : "ADM's LOJAS" }))]}
                    valor={colab ?? (temParaMim ? 0 : null)}
                    erro={erros.paraQuem}
                    aoEscolher={(id) => {
                      setColab(id || null);
                      limpar('aprovador');
                      limpar('paraQuem');
                    }}
                  />
                  <Texto variante="legenda" tom="fraco">
                    Para alguém de ADM&apos;s LOJAS, você escolhe o gestor que aprova e avalia — qualquer gestor do Impulso.
                  </Texto>
                </View>
              ) : null}
              {paraMim ? (
                <>
                  {!sa ? (
                    <View className="gap-2">
                      <Texto variante="legenda" tom="suave">
                        Esta atividade precisa da autorização do gestor?
                      </Texto>
                      <View className="flex-row gap-2">
                        <OpcaoGrande icone="hand-left-outline" titulo="Sim, quero aprovação" texto="Vai para o gestor e entra no Kanban quando ele aprovar." ativo={precisa === 'sim'} onPress={() => setPrecisa('sim')} />
                        <OpcaoGrande icone="flash-outline" titulo="Não, é minha" texto="Entra no seu Kanban agora mesmo, sem esperar ninguém." ativo={precisa === 'nao'} onPress={() => setPrecisa('nao')} />
                      </View>
                    </View>
                  ) : null}
                  <View className="gap-1.5">
                    <Seletor
                      rotulo={precisa === 'sim' ? 'Enviar para o gestor *' : 'Gestor que avalia no fim *'}
                      placeholder="Selecione…"
                      itens={dados.gestores_do_setor}
                      valor={gestorDono}
                      erro={erros.gestor}
                      aoEscolher={(id) => {
                        setGestorDono(id);
                        limpar('gestor');
                      }}
                    />
                    <Texto variante="legenda" tom="fraco">
                      {dados.sou_adm_loja ? 'Pode ser qualquer gestor do Impulso.' : `Só aparecem gestores do seu setor${dados.setor ? ` (${dados.setor})` : ''}.`} A meta será registrada em seu nome.
                    </Texto>
                  </View>
                </>
              ) : paraAdm ? (
                <Seletor
                  rotulo="Gestor que vai aprovar e avaliar *"
                  placeholder="Selecione…"
                  itens={dados.gestores}
                  valor={aprovador}
                  erro={erros.aprovador}
                  aoEscolher={(id) => {
                    setAprovador(id);
                    limpar('aprovador');
                  }}
                />
              ) : null}
            </>
          )}

          <Campo
            rotulo="Título *"
            placeholder="Ex.: Reduzir tempo de resposta dos chamados"
            maxLength={200}
            value={titulo}
            onChangeText={(v) => {
              setTitulo(v);
              limpar('titulo');
            }}
            erro={erros.titulo}
          />
          <CampoFormatado
            rotulo="Descrição (clara, por textos) *"
            placeholder="Descreva a meta de forma clara e objetiva…"
            valor={descricao}
            aoMudar={(v) => {
              setDescricao(v);
              limpar('descricao');
            }}
            erro={erros.descricao}
          />
          <ArquivosEscolhidos rotulo="Foto da descrição (opcional)" arquivos={foto} aoMudar={setFoto} maximo={1} limiteMb={10} so="imagem" />
          <ArquivosEscolhidos rotulo="Áudio da descrição (opcional)" arquivos={audio} aoMudar={setAudio} maximo={1} limiteMb={25} so="audio" ajuda="MP3, M4A, AAC, OGG, OPUS, WEBM ou WAV, até 25 MB." />

          {gestor ? (
            <EscolhaDePessoas
              rotulo="Outros responsáveis"
              acao="Escolher responsáveis"
              pessoas={(dados.colaboradores ?? []).filter((c) => c.id !== colab)}
              escolhidos={participantes}
              aoMudar={setParticipantes}
              ajuda="Opcional. A meta continua no nome do colaborador principal — estes acompanham e podem marcar os itens do to-do."
            />
          ) : null}
          {dados.colegas_parceria.length ? (
            <EscolhaDePessoas
              rotulo="Chamar para fazer junto"
              acao="Convidar colegas"
              pessoas={dados.colegas_parceria.filter((c) => c.id !== colab)}
              escolhidos={parceiros}
              aoMudar={setParceiros}
              ajuda="Opcional. Qualquer pessoa do Impulso, de qualquer setor (o seu vem primeiro) — cada uma recebe o convite e precisa aceitar."
            />
          ) : null}

          <View className="gap-2">
            <Texto variante="legenda" tom="suave">
              To-do da meta
            </Texto>
            {itens.map((item, i) => (
              <View key={i} className="flex-row items-center gap-2">
                <View className="flex-1">
                  <Campo placeholder={`${i + 1}º passo (opcional)`} maxLength={300} value={item} onChangeText={(v) => setItens(itens.map((x, j) => (j === i ? v : x)))} />
                </View>
                {itens.length > 1 ? (
                  <Pressionavel onPress={() => setItens(itens.filter((_, j) => j !== i))} hitSlop={8} accessibilityLabel="Tirar o passo">
                    <Icone nome="close-circle" tamanho={22} cor={cores.texto3} />
                  </Pressionavel>
                ) : null}
              </View>
            ))}
            <Botao titulo="Adicionar outro passo" icone="add" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => setItens([...itens, ''])} />
            <Texto variante="legenda" tom="fraco">
              Quem executa vai marcando cada passo; o gestor acompanha o avanço pelo card.
            </Texto>
          </View>

          <EscolhaEmChips rotulo="Prioridade" opcoes={dados.prioridades} valor={prioridade} aoEscolher={setPrioridade} />
          <EscolhaEmChips rotulo="Recorrência *" opcoes={dados.recorrencias} valor={recorrencia} aoEscolher={setRecorrencia} ajuda={ajudaRecorrencia} />
          {recorrencia !== 'UNICA' ? (
            <Interruptor rotulo="Somente dias úteis" ajuda="Se uma ocorrência cair no sábado ou domingo, o prazo passa para a segunda-feira." valor={diasUteis} aoMudar={setDiasUteis} />
          ) : null}
          <CampoData
            rotulo="Prazo *"
            valor={prazo}
            hoje={dados.hoje}
            aoMudar={(v) => {
              setPrazo(v);
              limpar('prazo');
            }}
            erro={erros.prazo}
            ajuda={`A partir de hoje (${dataDoIso(dados.hoje)}).`}
          />

          {criar.isError ? (
            <Aviso cor={estado.perigo} icone="alert-circle-outline">
              <Texto variante="legenda">{mensagemDoErro(criar.error)}</Texto>
            </Aviso>
          ) : null}
          <View className="gap-3">
            <Botao titulo={gestor ? 'Criar meta' : 'Enviar solicitação'} icone="checkmark" carregando={criar.isPending && !criar.variables?.criar_outra} desativado={criar.isPending} onPress={() => enviar(false)} />
            <Botao
              titulo={gestor ? 'Criar e criar outra' : 'Enviar e criar outra'}
              icone="duplicate-outline"
              variante="secundario"
              carregando={criar.isPending && !!criar.variables?.criar_outra}
              desativado={criar.isPending}
              onPress={() => enviar(true)}
            />
          </View>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
