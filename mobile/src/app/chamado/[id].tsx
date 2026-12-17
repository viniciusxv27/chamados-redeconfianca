import * as Haptics from 'expo-haptics';
import { router, useLocalSearchParams } from 'expo-router';
import { type ComponentRef, useRef, useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, TextInput, View } from 'react-native';
import Animated, { FadeIn, FadeInDown, LinearTransition, ZoomIn } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { AvisoErro, Alternar, BotoesAnexo, escolherArquivos, Folha, ListaArquivos, type ArquivoEscolhido } from '@/components/chamados/folha';
import { EscolherPessoas } from '@/components/chamados/escolher-pessoas';
import { abrirColaborador, NomeColaborador } from '@/components/modulos/usuarios/nome-colaborador';
import { abrirArquivo } from '@/components/modulos/comum';
import {
  Avatar,
  BarraDetalhe,
  Botao,
  BotaoIcone,
  Campo,
  Cartao,
  Chip,
  Esqueleto,
  EstadoErro,
  Icone,
  type NomeIcone,
  Pressionavel,
  Segmentado,
  Selo,
  SeloPrioridade,
  SeloStatus,
  Tela,
  Texto,
} from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, fontes, marca, raios } from '@/constants/theme';
import {
  useAcaoChamado,
  useAnexarNoChamado,
  useApagarAnexo,
  useChamado,
  useComentar,
  useExcluirChamado,
  useExcluirComentarioChamado,
  useOpcoesChamados,
} from '@/hooks/consultas';
import { mensagemDoErro } from '@/services/api';
import type { Chamado, Comentario, Pessoa, Prioridade } from '@/services/tipos';
import { useCores } from '@/providers/tema';
import { comAlfa, dataHora, prazo, tamanhoArquivo, tempoRelativo } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

type FolhaAberta =
  | null
  | 'assumir'
  | 'resolver'
  | 'encerrar'
  | 'reabrir'
  | 'reprovar'
  | 'aprovar'
  | 'mudar'
  | 'prioridade'
  | 'atribuir'
  | 'etiquetas'
  | 'anexar'
  | 'editar'
  | 'mais'
  | 'historico';

function vibrar(tipo: 'ok' | 'erro') {
  if (Platform.OS === 'web') return;
  void Haptics.notificationAsync(tipo === 'ok' ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Error);
}

export default function DetalheChamado() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const { data, isPending, isError, error, refetch } = useChamado(numero);
  const rolagem = useRef<ComponentRef<typeof ScrollView>>(null);
  const [folha, setFolha] = useState<FolhaAberta>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const acoes = data?.acoes;

  function feito(mensagem?: string | null) {
    setFolha(null);
    vibrar('ok');
    if (mensagem) {
      setAviso(mensagem);
      setTimeout(() => setAviso(null), 4000);
    }
  }

  return (
    <Tela>
      <BarraDetalhe
        titulo={data ? `Chamado #${data.id}` : `Chamado #${id}`}
        direita={data ? <BotaoIcone icone="ellipsis-horizontal" rotulo="Mais opções" onPress={() => setFolha('mais')} /> : undefined}
      />
      {isPending ? (
        <Carregando />
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={refetch} />
      ) : (
        <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <ScrollView ref={rolagem} contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 24 }} keyboardDismissMode="interactive">
            {aviso ? (
              <Animated.View entering={FadeIn} className="flex-row items-center gap-2 rounded-md px-3 py-2.5" style={{ backgroundColor: `${estado.sucesso}18` }}>
                <Icone nome="checkmark-circle" tamanho={18} cor={estado.sucesso} />
                <Texto variante="legenda" tom="sucesso" className="flex-1">
                  {aviso}
                </Texto>
              </Animated.View>
            ) : null}
            <Resumo chamado={data} aoEtiquetar={acoes?.etiquetar ? () => setFolha('etiquetas') : undefined} aoPrioridade={acoes?.prioridade ? () => setFolha('prioridade') : undefined} />
            {acoes ? <PainelAcoes chamado={data} aoAbrir={setFolha} /> : null}
            <Secao icone="document-text-outline" titulo="Descrição">
              <Texto selectable>{data.descricao}</Texto>
            </Secao>
            {data.solucao ? (
              <Secao icone="checkmark-circle-outline" titulo="Solução" cor={estado.sucesso}>
                <Texto selectable>{data.solucao}</Texto>
              </Secao>
            ) : null}
            {data.motivo_encerramento ? (
              <Secao icone="close-circle-outline" titulo="Encerrado sem solução">
                <Texto variante="corpoForte">{data.motivo_encerramento}</Texto>
                {data.detalhe_encerramento ? <Texto selectable>{data.detalhe_encerramento}</Texto> : null}
              </Secao>
            ) : null}
            <Anexos chamado={data} aoAnexar={acoes?.anexar ? () => setFolha('anexar') : undefined} aoFeito={feito} />

            <View className="mt-2 gap-3">
              <Texto variante="titulo3">Conversa</Texto>
              {data.comentarios.length ? (
                data.comentarios.map((c, i) => <Mensagem key={c.id} comentario={c} indice={i} chamadoId={data.id} aoFeito={feito} />)
              ) : (
                <Texto tom="fraco">Ninguém comentou ainda.</Texto>
              )}
            </View>
          </ScrollView>
          {acoes ? (
            acoes.responder ? (
              <Compositor id={data.id} aoEnviar={() => setTimeout(() => rolagem.current?.scrollToEnd({ animated: true }), 120)} />
            ) : null
          ) : data.pode_comentar ? (
            <Compositor id={data.id} aoEnviar={() => setTimeout(() => rolagem.current?.scrollToEnd({ animated: true }), 120)} />
          ) : null}
        </KeyboardAvoidingView>
      )}

      {data ? (
        <>
          <FolhaMais chamado={data} aberta={folha === 'mais'} aoFechar={() => setFolha(null)} aoAbrir={setFolha} />
          <FolhaHistorico chamado={data} aberta={folha === 'historico'} aoFechar={() => setFolha(null)} />
          <FolhaSimples key={folha ?? 'nenhuma'} chamado={data} tipo={folha} aoFechar={() => setFolha(null)} aoFeito={feito} />
          <FolhaPrioridade chamado={data} aberta={folha === 'prioridade'} aoFechar={() => setFolha(null)} aoFeito={feito} />
          <FolhaAtribuir chamado={data} aberta={folha === 'atribuir'} aoFechar={() => setFolha(null)} aoFeito={feito} />
          <FolhaEtiquetas chamado={data} aberta={folha === 'etiquetas'} aoFechar={() => setFolha(null)} aoFeito={feito} />
          <FolhaAnexar chamado={data} aberta={folha === 'anexar'} aoFechar={() => setFolha(null)} aoFeito={feito} />
          {acoes?.editar ? <FolhaEditar chamado={data} aberta={folha === 'editar'} aoFechar={() => setFolha(null)} aoFeito={feito} /> : null}
        </>
      ) : null}
    </Tela>
  );
}

function Resumo({ chamado, aoEtiquetar, aoPrioridade }: { chamado: Chamado; aoEtiquetar?: () => void; aoPrioridade?: () => void }) {
  const cores = useCores();
  const textoPrazo = chamado.em_aberto ? prazo(chamado.prazo) : null;
  return (
    <Animated.View entering={FadeInDown.duration(350)}>
      <Cartao style={{ padding: 18, gap: 14 }}>
        <View className="flex-row flex-wrap items-center gap-2">
          <SeloStatus status={chamado.status} nome={chamado.status_nome} />
          {aoPrioridade ? (
            <Pressionavel onPress={aoPrioridade} accessibilityLabel="Mudar a prioridade" escala={0.95}>
              <View className="flex-row items-center gap-1">
                <SeloPrioridade prioridade={chamado.prioridade} nome={`Prioridade ${chamado.prioridade_nome.toLowerCase()}`} />
                <Icone nome="pencil" tamanho={13} cor={cores.texto3} />
              </View>
            </Pressionavel>
          ) : (
            <SeloPrioridade prioridade={chamado.prioridade} nome={`Prioridade ${chamado.prioridade_nome.toLowerCase()}`} />
          )}
          {chamado.tags.map((t) => (
            <Selo key={t.nome} texto={t.nome} cor={t.cor || cores.texto3} ponto={false} />
          ))}
          {aoEtiquetar ? (
            <Pressionavel onPress={aoEtiquetar} accessibilityLabel="Editar etiquetas" escala={0.95}>
              <View className="flex-row items-center gap-1 rounded-full px-2.5 py-1" style={{ borderWidth: 1, borderColor: cores.borda, borderStyle: 'dashed' }}>
                <Icone nome="pricetags-outline" tamanho={13} cor={cores.texto3} />
                <Texto variante="legenda" tom="fraco" style={{ fontSize: 12 }}>
                  Etiquetas
                </Texto>
              </View>
            </Pressionavel>
          ) : null}
        </View>
        <Texto variante="titulo2" selectable>
          {chamado.titulo}
        </Texto>
        <View className="gap-3">
          <Linha icone="business-outline" rotulo="Setor" valor={[chamado.setor, chamado.categoria].filter(Boolean).join(' · ') || '—'} />
          {chamado.local ? <Linha icone="location-outline" rotulo="Loja/local" valor={chamado.local} /> : null}
          {chamado.responsavel_local ? <Linha icone="person-circle-outline" rotulo="Contato no local" valor={chamado.responsavel_local} /> : null}
          {chamado.telefone ? <Linha icone="call-outline" rotulo="Telefone" valor={chamado.telefone} /> : null}
          <LinhaPessoa rotulo="Aberto por" id={chamado.solicitante?.id} nome={chamado.solicitante?.nome} foto={chamado.solicitante?.foto} />
          <LinhaPessoa rotulo="Responsável" id={chamado.responsavel?.id} nome={chamado.responsavel?.nome ?? 'Ainda sem responsável'} foto={chamado.responsavel?.foto} vazio={!chamado.responsavel} />
          {chamado.auxiliares.length ? <Linha icone="people-outline" rotulo="Também atendem" valor={chamado.auxiliares.map((p) => p.primeiro_nome).join(', ')} /> : null}
          <Linha icone="calendar-outline" rotulo="Aberto em" valor={dataHora(chamado.criado_em)} />
          {textoPrazo ? <Linha icone={chamado.atrasado ? 'alarm' : 'time-outline'} rotulo="Prazo" valor={`${dataHora(chamado.prazo)} (${textoPrazo})`} cor={chamado.atrasado ? estado.perigo : undefined} /> : null}
        </View>
      </Cartao>
    </Animated.View>
  );
}

/** As "Ações Rápidas" da web, conforme o papel da pessoa no chamado. */
function PainelAcoes({ chamado, aoAbrir }: { chamado: Chamado; aoAbrir: (f: FolhaAberta) => void }) {
  const a = chamado.acoes!;
  const botoes: { icone: NomeIcone; rotulo: string; folha: FolhaAberta; cor?: string }[] = [];
  if (a.assumir) botoes.push({ icone: 'hand-left-outline', rotulo: 'Assumir', folha: 'assumir', cor: '#3B82F6' });
  if (a.aprovar_solucao) {
    botoes.push({ icone: 'checkmark-done', rotulo: 'Aprovar solução', folha: 'aprovar', cor: estado.sucesso });
    botoes.push({ icone: 'close', rotulo: 'Reprovar', folha: 'reprovar', cor: estado.perigo });
  }
  if (a.resolver) botoes.push({ icone: 'checkmark-circle-outline', rotulo: 'Resolver', folha: 'resolver', cor: estado.sucesso });
  if (a.encerrar_sem_solucao) botoes.push({ icone: 'close-circle-outline', rotulo: 'Encerrar sem solução', folha: 'encerrar' });
  if (a.reabrir) botoes.push({ icone: 'refresh', rotulo: 'Reabrir', folha: 'reabrir', cor: '#3B82F6' });
  if (a.mudar_status.length) botoes.push({ icone: 'swap-horizontal', rotulo: 'Atualizar status', folha: 'mudar', cor: marca[500] });
  if (a.atribuir && chamado.status !== 'FECHADO') botoes.push({ icone: 'person-add-outline', rotulo: 'Atribuir pessoas', folha: 'atribuir', cor: '#8B5CF6' });
  if (!botoes.length) return null;
  return (
    <Animated.View entering={FadeInDown.delay(60).duration(350)}>
      <Cartao style={{ padding: 14, gap: 10 }}>
        <Texto variante="rotulo" tom="suave">
          Ações
        </Texto>
        <View className="flex-row flex-wrap gap-2">
          {botoes.map((b) => (
            <BotaoAcao key={b.rotulo} {...b} onPress={() => aoAbrir(b.folha)} />
          ))}
        </View>
      </Cartao>
    </Animated.View>
  );
}

function BotaoAcao({ icone, rotulo, cor, onPress }: { icone: NomeIcone; rotulo: string; cor?: string; onPress: () => void }) {
  const cores = useCores();
  const tinta = cor ?? cores.texto2;
  return (
    <Pressionavel
      onPress={onPress}
      vibrar
      escala={0.95}
      accessibilityLabel={rotulo}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 12, height: 40, borderRadius: raios.md, backgroundColor: comAlfa(tinta, 0.12) }}>
      <Icone nome={icone} tamanho={17} cor={tinta} />
      <Texto variante="legenda" style={{ color: tinta, fontFamily: fontes.negrito }}>
        {rotulo}
      </Texto>
    </Pressionavel>
  );
}

function Linha({ icone, rotulo, valor, cor }: { icone: NomeIcone; rotulo: string; valor: string; cor?: string }) {
  const cores = useCores();
  return (
    <View className="flex-row items-start gap-3">
      <Icone nome={icone} tamanho={18} cor={cor ?? cores.texto3} style={{ marginTop: 1 }} />
      <Texto variante="legenda" tom="fraco" style={{ width: 96 }}>
        {rotulo}
      </Texto>
      <Texto variante="legenda" className="flex-1" style={{ fontFamily: fontes.seminegrito, color: cor ?? cores.texto }} selectable>
        {valor}
      </Texto>
    </View>
  );
}

function LinhaPessoa({ id, rotulo, nome, foto, vazio }: { id?: number; rotulo: string; nome?: string; foto?: string | null; vazio?: boolean }) {
  const cores = useCores();
  return (
    <View className="flex-row items-center gap-3">
      <Icone nome="person-outline" tamanho={18} cor={cores.texto3} />
      <Texto variante="legenda" tom="fraco" style={{ width: 96 }}>
        {rotulo}
      </Texto>
      <View className="flex-1 flex-row items-center gap-2">
        {!vazio && nome ? <Avatar nome={nome} foto={foto} tamanho={22} /> : null}
        <NomeColaborador id={vazio ? null : id} nome={nome ?? '—'} variante="legenda" tom={vazio ? 'fraco' : 'padrao'} style={{ fontFamily: fontes.seminegrito }} numberOfLines={1} className="flex-1" />
      </View>
    </View>
  );
}

function Secao({ icone, titulo, cor, children, direita }: { icone: NomeIcone; titulo: string; cor?: string; children: React.ReactNode; direita?: React.ReactNode }) {
  const cores = useCores();
  return (
    <Animated.View entering={FadeInDown.delay(80).duration(350)}>
      <Cartao style={{ padding: 18, gap: 10, borderColor: cor ? comAlfa(cor, 0.35) : undefined }}>
        <View className="flex-row items-center gap-2">
          <Icone nome={icone} tamanho={18} cor={cor ?? cores.texto2} />
          <Texto variante="rotulo" tom="suave" className="flex-1">
            {titulo}
          </Texto>
          {direita}
        </View>
        {children}
      </Cartao>
    </Animated.View>
  );
}

function Anexos({ chamado, aoAnexar, aoFeito }: { chamado: Chamado; aoAnexar?: () => void; aoFeito: (m?: string | null) => void }) {
  const apagar = useApagarAnexo(chamado.id);
  if (!chamado.anexos.length && !aoAnexar) return null;
  function confirmar(anexo: number, nome: string) {
    Alert.alert('Remover anexo', `Remover "${nome}" do chamado? A conversa registra a remoção.`, [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: 'Remover',
        style: 'destructive',
        onPress: () =>
          apagar.mutate(anexo, {
            onSuccess: (r) => aoFeito(r.mensagem),
            onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)),
          }),
      },
    ]);
  }
  return (
    <Secao
      icone="attach"
      titulo={`Anexos (${chamado.anexos.length})`}
      direita={
        aoAnexar ? (
          <Pressionavel onPress={aoAnexar} accessibilityLabel="Anexar arquivos" hitSlop={8}>
            <View className="flex-row items-center gap-1">
              <Icone nome="add-circle" tamanho={18} cor={marca[500]} />
              <Texto variante="legenda" tom="marca" style={{ fontFamily: fontes.negrito }}>
                Anexar
              </Texto>
            </View>
          </Pressionavel>
        ) : undefined
      }>
      <View className="gap-2">
        {chamado.anexos.map((a) => (
          <View key={a.id} className="flex-row items-center gap-3">
            <Pressionavel
              onPress={() => a.url && abrirArquivo(a.url, a.nome)}
              disabled={!a.url}
              style={{ flex: 1, flexDirection: 'row', alignItems: 'center', gap: 12 }}
              accessibilityLabel={`Abrir anexo ${a.nome}`}>
              <IconeArquivo tipo={a.tipo} />
              <View className="flex-1">
                <Texto variante="corpoForte" numberOfLines={1}>
                  {a.nome}
                </Texto>
                <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                  {[tamanhoArquivo(a.tamanho), a.enviado_por, tempoRelativo(a.enviado_em)].filter(Boolean).join(' · ')}
                </Texto>
              </View>
            </Pressionavel>
            {a.pode_apagar ? (
              <Pressionavel onPress={() => confirmar(a.id, a.nome)} hitSlop={8} accessibilityLabel={`Remover ${a.nome}`}>
                <Icone nome="trash-outline" tamanho={18} cor={estado.perigo} />
              </Pressionavel>
            ) : null}
          </View>
        ))}
        {!chamado.anexos.length ? <Texto tom="fraco">Nenhum anexo ainda.</Texto> : null}
      </View>
    </Secao>
  );
}

function IconeArquivo({ tipo }: { tipo: string }) {
  const nome: NomeIcone = tipo.startsWith('image/') ? 'image-outline' : tipo.includes('pdf') ? 'document-text-outline' : tipo.startsWith('video/') ? 'videocam-outline' : 'document-outline';
  return (
    <View style={{ width: 40, height: 40, borderRadius: 10, backgroundColor: comAlfa(marca[500], 0.12), alignItems: 'center', justifyContent: 'center' }}>
      <Icone nome={nome} tamanho={20} cor={marca[500]} />
    </View>
  );
}

/** Comentários como conversa: os seus à direita em laranja; eventos (status, atribuição) no meio. */
function Mensagem({ comentario, indice, chamadoId, aoFeito }: { comentario: Comentario; indice: number; chamadoId: number; aoFeito: (m?: string | null) => void }) {
  const cores = useCores();
  const excluir = useExcluirComentarioChamado(chamadoId);
  const evento = comentario.tipo !== 'COMMENT' && comentario.tipo !== 'FOLLOW_UP';
  const atraso = Math.min(indice, 6) * 40;

  function confirmarExclusao() {
    Alert.alert('Excluir comentário', 'O registro continua no histórico (quem escreveu, quando e quem apagou).', [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: 'Excluir',
        style: 'destructive',
        onPress: () => excluir.mutate({ comentario: comentario.id, motivo: '' }, { onSuccess: (r) => aoFeito(r.mensagem), onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)) }),
      },
    ]);
  }

  if (evento) {
    return (
      <Animated.View entering={FadeIn.delay(atraso)} className="items-center py-1">
        <View className="flex-row items-center gap-2 rounded-full px-3 py-1.5" style={{ backgroundColor: cores.superficie2 }}>
          <Icone nome="git-commit-outline" tamanho={14} cor={cores.texto3} />
          <Texto variante="legenda" tom="suave" style={{ maxWidth: 280 }}>
            {comentario.autor?.primeiro_nome ? `${comentario.autor.primeiro_nome}: ` : ''}
            {comentario.texto}
          </Texto>
        </View>
        <Texto variante="legenda" tom="fraco" style={{ fontSize: 11, marginTop: 2 }}>
          {comentario.tipo_nome} · {tempoRelativo(comentario.criado_em)}
        </Texto>
      </Animated.View>
    );
  }

  const meu = comentario.sou_eu;
  const apagado = !!comentario.excluido;
  return (
    <Animated.View entering={FadeInDown.delay(atraso).springify().damping(20)} layout={LinearTransition} className={`flex-row items-end gap-2 ${meu ? 'flex-row-reverse' : ''}`}>
      {!meu ? (
        <Pressionavel onPress={comentario.autor ? () => abrirColaborador(comentario.autor!.id) : undefined} accessibilityLabel={`Ficha de ${comentario.autor?.nome ?? 'quem escreveu'}`}>
          <Avatar nome={comentario.autor?.nome ?? '?'} foto={comentario.autor?.foto} tamanho={28} />
        </Pressionavel>
      ) : null}
      <View style={{ maxWidth: '80%', gap: 4 }}>
        <Pressionavel
          onLongPress={comentario.pode_excluir && !apagado ? confirmarExclusao : undefined}
          escala={comentario.pode_excluir && !apagado ? 0.99 : 1}
          accessibilityHint={comentario.pode_excluir && !apagado ? 'Toque e segure para excluir' : undefined}
          style={{
            backgroundColor: apagado ? cores.superficie2 : meu ? marca[500] : cores.superficie,
            borderRadius: raios.lg,
            borderBottomRightRadius: meu ? 6 : raios.lg,
            borderBottomLeftRadius: meu ? raios.lg : 6,
            paddingHorizontal: 14,
            paddingVertical: 10,
            borderWidth: meu && !apagado ? 0 : 1,
            borderColor: cores.bordaSuave,
          }}>
          {!meu ? (
            <NomeColaborador id={comentario.autor?.id} nome={comentario.autor?.nome ?? 'Alguém'} variante="legenda" tom="marca" style={{ fontFamily: fontes.negrito, marginBottom: 2 }}>
              {comentario.tipo === 'FOLLOW_UP' ? ' · Acompanhamento' : ''}
            </NomeColaborador>
          ) : comentario.tipo === 'FOLLOW_UP' && !apagado ? (
            <Texto variante="legenda" style={{ color: '#fff', fontFamily: fontes.negrito, marginBottom: 2, opacity: 0.85 }}>
              Acompanhamento
            </Texto>
          ) : null}
          {apagado ? (
            <View style={{ gap: 4 }}>
              <View className="flex-row items-center gap-1.5">
                <Icone nome="trash-outline" tamanho={13} cor={cores.texto3} />
                <Texto variante="legenda" tom="fraco" style={{ fontStyle: 'italic' }}>
                  {comentario.excluido_info ?? 'Comentário excluído'}
                </Texto>
              </View>
              {comentario.texto ? (
                <Texto tom="fraco" style={{ textDecorationLine: 'line-through' }}>
                  {comentario.texto}
                </Texto>
              ) : null}
            </View>
          ) : (
            <Texto selectable style={meu ? { color: '#fff' } : undefined}>
              {comentario.texto}
            </Texto>
          )}
        </Pressionavel>
        <View className={`flex-row items-center gap-2 ${meu ? 'justify-end' : ''}`}>
          <Texto variante="legenda" tom="fraco" style={{ fontSize: 11 }}>
            {tempoRelativo(comentario.criado_em)}
          </Texto>
          {comentario.pode_excluir && !apagado ? (
            <Pressionavel onPress={confirmarExclusao} hitSlop={8} accessibilityLabel="Excluir comentário">
              <Icone nome="trash-outline" tamanho={13} cor={cores.texto3} />
            </Pressionavel>
          ) : null}
        </View>
      </View>
    </Animated.View>
  );
}

function Compositor({ id, aoEnviar }: { id: number; aoEnviar: () => void }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const comentar = useComentar(id);
  const [texto, setTexto] = useState('');
  const [acompanhamento, setAcompanhamento] = useState(false);
  const pronto = texto.trim().length > 0 && !comentar.isPending;

  function enviar() {
    if (!pronto) return;
    comentar.mutate(
      { texto: texto.trim(), tipo: acompanhamento ? 'FOLLOW_UP' : 'COMMENT' },
      {
        onSuccess: () => {
          setTexto('');
          setAcompanhamento(false);
          vibrar('ok');
          aoEnviar();
        },
      },
    );
  }

  return (
    <View style={{ borderTopWidth: 1, borderTopColor: cores.borda, backgroundColor: cores.superficie, paddingHorizontal: 12, paddingTop: 8, paddingBottom: Math.max(insets.bottom, 10), gap: 6 }}>
      {comentar.isError ? (
        <Animated.View entering={FadeIn} className="flex-row items-center gap-2 px-2">
          <Icone nome="alert-circle" tamanho={16} cor={estado.perigo} />
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(comentar.error)}
          </Texto>
        </Animated.View>
      ) : null}
      <View className="flex-row gap-2 px-1">
        <Chip rotulo="Comentário" ativo={!acompanhamento} onPress={() => setAcompanhamento(false)} />
        <Chip rotulo="Acompanhamento" ativo={acompanhamento} onPress={() => setAcompanhamento(true)} />
      </View>
      <View className="flex-row items-end gap-2">
        <TextInput
          value={texto}
          onChangeText={setTexto}
          placeholder={acompanhamento ? 'Registre o andamento…' : 'Escreva um comentário…'}
          placeholderTextColor={cores.texto3}
          multiline
          selectionColor={marca[500]}
          accessibilityLabel="Comentário"
          style={{ flex: 1, maxHeight: 120, minHeight: 44, borderRadius: 22, paddingHorizontal: 16, paddingTop: 12, paddingBottom: 12, backgroundColor: cores.superficie2, color: cores.texto, fontFamily: fontes.media, fontSize: 15, ...(Platform.OS === 'web' ? { outlineWidth: 0 } : null) }}
        />
        <Animated.View entering={ZoomIn}>
          <Pressionavel
            onPress={enviar}
            disabled={!pronto}
            escala={0.88}
            accessibilityLabel="Enviar comentário"
            style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: pronto ? marca[500] : cores.superficie3, alignItems: 'center', justifyContent: 'center' }}>
            <Icone nome={comentar.isPending ? 'hourglass-outline' : 'send'} tamanho={19} cor={pronto ? '#fff' : cores.texto3} />
          </Pressionavel>
        </Animated.View>
      </View>
    </View>
  );
}

// ── Folhas das ações ─────────────────────────────────────────────────────────

type PropsFolha = { chamado: Chamado; aberta: boolean; aoFechar: () => void; aoFeito: (m?: string | null) => void };

function FolhaMais({ chamado, aberta, aoFechar, aoAbrir }: { chamado: Chamado; aberta: boolean; aoFechar: () => void; aoAbrir: (f: FolhaAberta) => void }) {
  const excluir = useExcluirChamado(chamado.id);
  const a = chamado.acoes;
  function confirmarExclusao() {
    Alert.alert('Excluir chamado', `Excluir o chamado #${chamado.id} e tudo dele (comentários, anexos)? Não dá para desfazer.`, [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: 'Excluir',
        style: 'destructive',
        onPress: () =>
          excluir.mutate(undefined, {
            onSuccess: () => {
              aoFechar();
              vibrar('ok');
              router.back();
            },
            onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)),
          }),
      },
    ]);
  }
  return (
    <Folha aberta={aberta} aoFechar={aoFechar} titulo={`Chamado #${chamado.id}`}>
      <ItemMenu icone="time-outline" rotulo="Histórico do chamado" onPress={() => aoAbrir('historico')} />
      {a?.anexar ? <ItemMenu icone="attach" rotulo="Anexar arquivos" onPress={() => aoAbrir('anexar')} /> : null}
      {a?.etiquetar ? <ItemMenu icone="pricetags-outline" rotulo="Etiquetas" onPress={() => aoAbrir('etiquetas')} /> : null}
      {a?.editar ? <ItemMenu icone="create-outline" rotulo="Editar / transferir (SUPERADMIN)" onPress={() => aoAbrir('editar')} /> : null}
      {a?.despesa?.pode ? (
        <ItemMenu
          icone="cash-outline"
          rotulo={a.despesa.ja ? `Despesa já lançada · ${a.despesa.ja.rotulo}` : 'Inserir despesa através deste chamado'}
          onPress={() => {
            aoFechar();
            // O pop-up da despesa (campos lidos do chamado, plano de contas, parcelas) é o da tela do chamado na web.
            const ja = a.despesa?.ja;
            void abrirNoPortal(ja ? ja.url_web : chamado.url_web, ja ? `Despesa ${ja.rotulo}` : `Despesa do chamado #${chamado.id}`);
          }}
        />
      ) : null}
      {a?.gasto_cartao?.pode ? (
        <ItemMenu
          icone="card-outline"
          rotulo={a.gasto_cartao.ja ? `Gasto no cartão final ${a.gasto_cartao.ja.final}` : 'Importar gasto no cartão'}
          onPress={() => {
            aoFechar();
            // O pop-up (campos lidos do chamado, cartões ativos de /cartoes/, anexos) é o da tela do chamado na web;
            // o gasto já lançado abre em Financeiro › Cartões de crédito da empresa, onde também se concilia.
            const ja = a.gasto_cartao?.ja;
            void abrirNoPortal(ja ? ja.url_web : chamado.url_web, ja ? `Gasto #${ja.id}` : `Gasto do chamado #${chamado.id}`);
          }}
        />
      ) : null}
      <ItemMenu
        icone="globe-outline"
        rotulo="Abrir no portal"
        onPress={() => {
          aoFechar();
          void abrirNoPortal(chamado.url_web, `Chamado #${chamado.id}`);
        }}
      />
      {a?.excluir ? <ItemMenu icone="trash-outline" rotulo="Excluir chamado" perigo onPress={confirmarExclusao} /> : null}
    </Folha>
  );
}

function ItemMenu({ icone, rotulo, onPress, perigo }: { icone: NomeIcone; rotulo: string; onPress: () => void; perigo?: boolean }) {
  const cores = useCores();
  return (
    <Pressionavel onPress={onPress} vibrar escala={0.98} accessibilityLabel={rotulo} style={{ flexDirection: 'row', alignItems: 'center', gap: 14, paddingVertical: 12 }}>
      <Icone nome={icone} tamanho={21} cor={perigo ? estado.perigo : cores.texto2} />
      <Texto variante="corpoForte" style={perigo ? { color: estado.perigo } : undefined} className="flex-1">
        {rotulo}
      </Texto>
      <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} />
    </Pressionavel>
  );
}

function FolhaHistorico({ chamado, aberta, aoFechar }: { chamado: Chamado; aberta: boolean; aoFechar: () => void }) {
  const cores = useCores();
  return (
    <Folha aberta={aberta} aoFechar={aoFechar} titulo="Histórico do chamado" subtitulo="Mudanças de status, do mais novo ao mais antigo.">
      {(chamado.historico ?? []).map((h) => (
        <View key={h.id} className="flex-row gap-3">
          <View style={{ width: 28, height: 28, borderRadius: 14, backgroundColor: comAlfa('#3B82F6', 0.12), alignItems: 'center', justifyContent: 'center' }}>
            <Icone nome="time-outline" tamanho={15} cor="#3B82F6" />
          </View>
          <View className="flex-1" style={{ gap: 2 }}>
            <Texto variante="corpoForte">{h.de ? `${h.de} → ${h.para}` : h.para}</Texto>
            {h.observacao ? <Texto variante="legenda" tom="suave">{h.observacao}</Texto> : null}
            <Texto variante="legenda" tom="fraco" style={{ fontSize: 11 }}>
              {[h.quem, dataHora(h.em)].filter(Boolean).join(' · ')}
            </Texto>
          </View>
        </View>
      ))}
      {!(chamado.historico ?? []).length ? <Texto tom="fraco">Sem registros.</Texto> : null}
      <View style={{ height: 1, backgroundColor: cores.borda }} />
    </Folha>
  );
}

/** Assumir, resolver, encerrar, reabrir, reprovar, aprovar e mudar status: todas passam pela view de status da web. */
function FolhaSimples({ chamado, tipo, aoFechar, aoFeito }: { chamado: Chamado; tipo: FolhaAberta; aoFechar: () => void; aoFeito: (m?: string | null) => void }) {
  const acao = useAcaoChamado(chamado.id);
  const opcoes = useOpcoesChamados();
  const [texto, setTexto] = useState('');
  const [solucao, setSolucao] = useState('');
  const [motivo, setMotivo] = useState<string | null>(null);
  const [novoStatus, setNovoStatus] = useState<string | null>(null);
  const aberta = tipo !== null && ['assumir', 'resolver', 'encerrar', 'reabrir', 'reprovar', 'aprovar', 'mudar'].includes(tipo);
  if (!aberta) return <Folha aberta={false} aoFechar={aoFechar} titulo=""><View /></Folha>;

  const configs: Record<string, { titulo: string; sub?: string; botao: string; enviar: () => void; pronto: boolean }> = {
    assumir: { titulo: 'Assumir chamado', sub: 'Você passa a ser o responsável pela resolução.', botao: 'Assumir', pronto: true, enviar: () => mandar('assumir', { comentario: texto.trim() }) },
    resolver: {
      titulo: 'Marcar como resolvido',
      sub: 'A solução é obrigatória. Se a categoria pede aprovação, quem abriu aprova antes de fechar.',
      botao: 'Resolver',
      pronto: solucao.trim().length > 0,
      enviar: () => mandar('status', { status: 'RESOLVIDO', solucao: solucao.trim(), observacao: texto.trim() }),
    },
    encerrar: {
      titulo: 'Encerrar sem solução',
      sub: 'Sai da fila sem contar como resolvido. Escolha o motivo.',
      botao: 'Encerrar',
      pronto: !!motivo && (motivo !== 'OUTRO' || texto.trim().length > 0),
      enviar: () => mandar('status', { status: 'ENCERRADO_SEM_SOLUCAO', motivo, detalhe: texto.trim() }),
    },
    reabrir: { titulo: 'Reabrir chamado', sub: 'Volta para "Em andamento". Conte o motivo.', botao: 'Reabrir', pronto: texto.trim().length > 0, enviar: () => mandar('status', { status: 'EM_ANDAMENTO', reabrir: true, observacao: texto.trim() }) },
    reprovar: { titulo: 'Reprovar a solução', sub: 'O chamado volta para quem atende. Conte o que ainda falta.', botao: 'Reprovar', pronto: texto.trim().length > 0, enviar: () => mandar('status', { status: 'EM_ANDAMENTO', reabrir: true, observacao: texto.trim() }) },
    aprovar: { titulo: 'Aprovar a solução', sub: chamado.solucao ? `Solução: ${chamado.solucao}` : 'O chamado será fechado.', botao: 'Aprovar e fechar', pronto: true, enviar: () => mandar('status', { status: 'FECHADO', observacao: texto.trim() || 'Aprovado pelo usuário' }) },
    mudar: { titulo: 'Atualizar status', botao: 'Salvar', pronto: !!novoStatus, enviar: () => mandar('status', { status: novoStatus, observacao: texto.trim() }) },
  };
  const c = configs[tipo!];

  function mandar(nome: 'assumir' | 'status', corpo: Record<string, unknown>) {
    acao.mutate({ acao: nome, corpo }, { onSuccess: (r) => aoFeito(r.mensagem), onError: () => vibrar('erro') });
  }

  return (
    <Folha aberta={aberta} aoFechar={aoFechar} titulo={c.titulo} subtitulo={c.sub} acao={{ titulo: c.botao, onPress: c.enviar, carregando: acao.isPending, desativado: !c.pronto, variante: tipo === 'encerrar' || tipo === 'reprovar' ? 'perigo' : 'primario' }}>
      {tipo === 'resolver' ? <Campo rotulo="Solução" placeholder="O que foi feito para resolver" value={solucao} onChangeText={setSolucao} multiline /> : null}
      {tipo === 'encerrar' ? (
        <View style={{ gap: 6 }}>
          {(opcoes.data?.motivos_encerramento ?? []).map((m) => (
            <Opcao key={m.valor} rotulo={m.rotulo} ativa={motivo === m.valor} onPress={() => setMotivo(m.valor)} />
          ))}
        </View>
      ) : null}
      {tipo === 'mudar' ? (
        <View style={{ gap: 6 }}>
          {(chamado.acoes?.mudar_status ?? []).map((s) => (
            <Opcao key={s.valor} rotulo={s.rotulo} ativa={novoStatus === s.valor} onPress={() => setNovoStatus(s.valor)} />
          ))}
        </View>
      ) : null}
      <Campo
        rotulo={tipo === 'encerrar' ? (motivo === 'OUTRO' ? 'Detalhe (obrigatório)' : 'Detalhe (opcional)') : tipo === 'reabrir' || tipo === 'reprovar' ? 'Motivo' : 'Observação (opcional)'}
        placeholder={tipo === 'assumir' ? 'Comentário opcional…' : 'Escreva aqui…'}
        value={texto}
        onChangeText={setTexto}
        multiline
      />
      <AvisoErro mensagem={acao.isError ? mensagemDoErro(acao.error) : null} />
    </Folha>
  );
}

function Opcao({ rotulo, ativa, onPress }: { rotulo: string; ativa: boolean; onPress: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={onPress}
      vibrar
      escala={0.98}
      accessibilityState={{ selected: ativa }}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 12, paddingVertical: 12, borderRadius: raios.md, borderWidth: 1, borderColor: ativa ? marca[500] : cores.borda, backgroundColor: ativa ? comAlfa(marca[500], 0.08) : cores.superficie }}>
      <Icone nome={ativa ? 'radio-button-on' : 'radio-button-off'} tamanho={20} cor={ativa ? marca[500] : cores.texto3} />
      <Texto variante={ativa ? 'corpoForte' : 'corpo'} className="flex-1">
        {rotulo}
      </Texto>
    </Pressionavel>
  );
}

function FolhaPrioridade({ chamado, aberta, aoFechar, aoFeito }: PropsFolha) {
  const acao = useAcaoChamado(chamado.id);
  const [valor, setValor] = useState<Prioridade>(chamado.prioridade);
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Prioridade"
      subtitulo="Quem está envolvido é avisado da mudança."
      acao={{ titulo: 'Salvar', onPress: () => acao.mutate({ acao: 'prioridade', corpo: { prioridade: valor } }, { onSuccess: (r) => aoFeito(r.mensagem) }), carregando: acao.isPending, desativado: valor === chamado.prioridade }}>
      <Segmentado
        opcoes={[
          { valor: 'BAIXA', rotulo: 'Baixa' },
          { valor: 'MEDIA', rotulo: 'Média' },
          { valor: 'ALTA', rotulo: 'Alta' },
          { valor: 'CRITICA', rotulo: 'Crítica' },
        ]}
        valor={valor}
        aoMudar={setValor}
      />
      <AvisoErro mensagem={acao.isError ? mensagemDoErro(acao.error) : null} />
    </Folha>
  );
}

function FolhaAtribuir({ chamado, aberta, aoFechar, aoFeito }: PropsFolha) {
  const acao = useAcaoChamado(chamado.id);
  const [pessoas, setPessoas] = useState<Pessoa[]>([]);
  const [texto, setTexto] = useState('');
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Atribuir pessoas"
      subtitulo="Quem você escolher passa a ajudar no chamado (auxiliar)."
      acao={{
        titulo: pessoas.length > 1 ? `Atribuir ${pessoas.length} pessoas` : 'Atribuir',
        onPress: () =>
          acao.mutate(
            { acao: 'atribuir', corpo: { pessoas: pessoas.map((p) => p.id), comentario: texto.trim() } },
            {
              onSuccess: (r) => {
                setPessoas([]);
                setTexto('');
                aoFeito(r.mensagem);
              },
            },
          ),
        carregando: acao.isPending,
        desativado: !pessoas.length || !texto.trim(),
      }}>
      <EscolherPessoas escolhidas={pessoas} aoMudar={setPessoas} />
      <Campo rotulo="Mensagem" placeholder="O que a pessoa precisa fazer" value={texto} onChangeText={setTexto} multiline />
      <AvisoErro mensagem={acao.isError ? mensagemDoErro(acao.error) : null} />
    </Folha>
  );
}

function FolhaEtiquetas({ chamado, aberta, aoFechar, aoFeito }: PropsFolha) {
  const acao = useAcaoChamado(chamado.id);
  const opcoes = useOpcoesChamados();
  const atuais = chamado.tags.map((t) => t.id).filter((x): x is number => typeof x === 'number');
  const [marcadas, setMarcadas] = useState<number[]>(atuais);
  const [nova, setNova] = useState('');
  const [abertaAnterior, setAbertaAnterior] = useState(aberta);
  if (aberta !== abertaAnterior) {
    setAbertaAnterior(aberta);
    if (aberta) {
      setMarcadas(atuais);
      setNova('');
    }
  }
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Etiquetas"
      subtitulo="O que este chamado tem dentro (nota fiscal, reembolso…). Pode marcar várias."
      acao={{ titulo: 'Salvar etiquetas', onPress: () => acao.mutate({ acao: 'etiquetas', corpo: { etiquetas: marcadas, nova: nova.trim() } }, { onSuccess: (r) => aoFeito(r.mensagem) }), carregando: acao.isPending }}>
      <View className="flex-row flex-wrap gap-2">
        {(opcoes.data?.etiquetas ?? []).map((t) => {
          const ativa = marcadas.includes(t.id);
          return <Chip key={t.id} rotulo={t.nome} ativo={ativa} onPress={() => setMarcadas((m) => (ativa ? m.filter((x) => x !== t.id) : [...m, t.id]))} />;
        })}
      </View>
      <Campo rotulo="Nova etiqueta" placeholder="Cria e já marca (até 40 letras)" value={nova} onChangeText={setNova} maxLength={40} />
      <AvisoErro mensagem={acao.isError ? mensagemDoErro(acao.error) : null} />
    </Folha>
  );
}

function FolhaAnexar({ chamado, aberta, aoFechar, aoFeito }: PropsFolha) {
  const anexar = useAnexarNoChamado(chamado.id);
  const [arquivos, setArquivos] = useState<ArquivoEscolhido[]>([]);
  async function escolher(origem: 'camera' | 'fotos' | 'arquivo') {
    const novos = await escolherArquivos(origem, { videos: true });
    const grandes = novos.filter((a) => (a.tamanho ?? 0) > (a.tipo.startsWith('video/') ? 100 : 50) * 1024 * 1024);
    if (grandes.length) Alert.alert('Arquivo grande demais', 'Até 50 MB por arquivo (vídeo até 100 MB).');
    setArquivos((a) => [...a, ...novos.filter((x) => !grandes.includes(x))]);
  }
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Anexar arquivos"
      subtitulo="A conversa do chamado registra o que foi anexado."
      acao={{
        titulo: arquivos.length ? `Enviar ${arquivos.length} arquivo${arquivos.length > 1 ? 's' : ''}` : 'Enviar',
        onPress: () =>
          anexar.mutate(arquivos, {
            onSuccess: (r) => {
              setArquivos([]);
              if (r.avisos?.length) Alert.alert('Alguns arquivos ficaram de fora', r.avisos.join('\n'));
              aoFeito(r.mensagem);
            },
          }),
        carregando: anexar.isPending,
        desativado: !arquivos.length,
      }}>
      <ListaArquivos arquivos={arquivos} aoRemover={(i) => setArquivos((a) => a.filter((_, j) => j !== i))} />
      <BotoesAnexo aoEscolher={(o) => void escolher(o)} videos />
      <AvisoErro mensagem={anexar.isError ? mensagemDoErro(anexar.error) : null} />
    </Folha>
  );
}

/** Edição completa do SUPERADMIN (é também o "transferir": setor, categoria, responsável). */
function FolhaEditar({ chamado, aberta, aoFechar, aoFeito }: PropsFolha) {
  const acao = useAcaoChamado(chamado.id);
  const opcoes = useOpcoesChamados();
  const [titulo, setTitulo] = useState(chamado.titulo);
  const [descricao, setDescricao] = useState(chamado.descricao);
  const [setor, setSetor] = useState<number | null>(chamado.setor_id ?? null);
  const [categoria, setCategoria] = useState<number | null>(chamado.categoria_id ?? null);
  const [responsavel, setResponsavel] = useState<Pessoa[]>(chamado.responsavel ? [chamado.responsavel] : []);
  const [status, setStatus] = useState(chamado.status);
  const [prioridade, setPrioridade] = useState<Prioridade>(chamado.prioridade);
  const [local, setLocal] = useState(chamado.local ?? '');
  const [contato, setContato] = useState(chamado.responsavel_local ?? '');
  const [telefone, setTelefone] = useState(chamado.telefone ?? '');
  const [solucao, setSolucao] = useState(chamado.solucao ?? '');
  const [semResponsavel, setSemResponsavel] = useState(!chamado.responsavel);
  const categorias = (opcoes.data?.categorias ?? []).filter((c) => c.setor_id === setor);
  const statusOpcoes = (opcoes.data?.status ?? []).map((s, i) => ({ id: i + 1, nome: s.rotulo, valor: s.valor }));
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Editar chamado"
      subtitulo="Só o SUPERADMIN. A alteração fica no histórico."
      acao={{
        titulo: 'Salvar alterações',
        onPress: () =>
          acao.mutate(
            {
              acao: 'editar',
              corpo: {
                titulo: titulo.trim(),
                descricao,
                setor,
                categoria: categoria ?? '',
                responsavel: semResponsavel ? '' : (responsavel[0]?.id ?? ''),
                status,
                prioridade,
                local,
                responsavel_local: contato,
                telefone,
                solucao,
              },
            },
            { onSuccess: (r) => aoFeito(r.mensagem) },
          ),
        carregando: acao.isPending,
        desativado: !titulo.trim() || !setor,
      }}>
      <Campo rotulo="Título" value={titulo} onChangeText={setTitulo} maxLength={200} />
      <Campo rotulo="Descrição" value={descricao} onChangeText={setDescricao} multiline />
      <Seletor
        rotulo="Setor"
        placeholder="Escolha o setor"
        itens={opcoes.data?.setores ?? []}
        valor={setor}
        carregando={opcoes.isPending}
        aoEscolher={(id) => {
          setSetor(id);
          setCategoria(null);
        }}
      />
      <Seletor rotulo="Categoria" placeholder="Sem categoria" itens={[{ id: -1, nome: 'Sem categoria' }, ...categorias]} valor={categoria ?? -1} aoEscolher={(id) => setCategoria(id === -1 ? null : id)} />
      <Seletor rotulo="Status" placeholder="Status" itens={statusOpcoes} valor={statusOpcoes.find((s) => s.valor === status)?.id ?? null} aoEscolher={(id) => setStatus(statusOpcoes.find((s) => s.id === id)?.valor ?? status)} />
      <View className="gap-1.5">
        <Texto variante="legenda" tom="suave">
          Prioridade
        </Texto>
        <Segmentado
          opcoes={[
            { valor: 'BAIXA', rotulo: 'Baixa' },
            { valor: 'MEDIA', rotulo: 'Média' },
            { valor: 'ALTA', rotulo: 'Alta' },
            { valor: 'CRITICA', rotulo: 'Crítica' },
          ]}
          valor={prioridade}
          aoMudar={setPrioridade}
        />
      </View>
      <Alternar rotulo="Sem responsável" valor={semResponsavel} aoMudar={setSemResponsavel} />
      {!semResponsavel ? <EscolherPessoas rotulo="Responsável" escolhidas={responsavel} aoMudar={setResponsavel} multiplas={false} /> : null}
      <Campo rotulo="Loja / local" value={local} onChangeText={setLocal} />
      <Campo rotulo="Contato no local" value={contato} onChangeText={setContato} />
      <Campo rotulo="Telefone" value={telefone} onChangeText={setTelefone} keyboardType="phone-pad" />
      <Campo rotulo="Solução" value={solucao} onChangeText={setSolucao} multiline />
      <AvisoErro mensagem={acao.isError ? mensagemDoErro(acao.error) : null} />
      <Botao titulo="Cancelar" variante="secundario" onPress={aoFechar} />
    </Folha>
  );
}

function Carregando() {
  return (
    <View className="gap-4 p-5 pt-2">
      <Cartao style={{ padding: 18, gap: 14 }}>
        <View className="flex-row gap-2">
          <Esqueleto largura={96} altura={24} raio={12} />
          <Esqueleto largura={120} altura={24} raio={12} />
        </View>
        <Esqueleto largura="85%" altura={22} />
        {[0, 1, 2, 3].map((i) => (
          <Esqueleto key={i} largura={`${70 - i * 8}%`} altura={13} />
        ))}
      </Cartao>
      <Cartao style={{ padding: 18, gap: 10 }}>
        <Esqueleto largura={100} altura={12} />
        <Esqueleto />
        <Esqueleto largura="90%" />
        <Esqueleto largura="60%" />
      </Cartao>
    </View>
  );
}
