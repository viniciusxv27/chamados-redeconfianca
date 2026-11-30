/**
 * Ações da tela da meta (as mesmas da página /impulso/metas/<id>/ do portal): editar, duplicar, pedir
 * duplicação, excluir, aprovar/recusar o pedido, cancelar o pedido, to-do (pôr, corrigir, tirar, ordem),
 * anexos (foto, arquivo, link; renomear e tirar), responsáveis, chamar parceiro e a origem da meta.
 * Cada botão só aparece com a régua do portal (vem pronta no detalhe) — e o servidor confere de novo.
 */
import * as Haptics from 'expo-haptics';
import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { ActionSheetIOS, Alert, Platform, View } from 'react-native';

import { ArquivosEscolhidos, Aviso, EscolhaDePessoas, Folha } from '@/components/modulos/impulso/form';
import { Botao, Campo, Icone, type NomeIcone, Pressionavel, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, fontes, marca } from '@/constants/theme';
import { useAcaoMeta, useDuplicarMeta, usePessoasDaMeta, useSumirMeta } from '@/hooks/modulos/impulso';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { type ArquivoLocal, type DetalheMeta, impulsoMetas } from '@/services/modulos/impulso';
import { abrirNoPortal } from '@/utils/links';

function vibrar(ok = true) {
  if (Platform.OS !== 'web') void Haptics.notificationAsync(ok ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Error);
}

/** Menu de opções: folha nativa no iOS, alerta com botões no Android. */
export function menu(titulo: string, opcoes: { rotulo: string; perigo?: boolean; acao: () => void }[]) {
  if (Platform.OS === 'ios') {
    ActionSheetIOS.showActionSheetWithOptions(
      { title: titulo, options: [...opcoes.map((o) => o.rotulo), 'Cancelar'], cancelButtonIndex: opcoes.length, destructiveButtonIndex: opcoes.findIndex((o) => o.perigo) },
      (i) => opcoes[i]?.acao(),
    );
    return;
  }
  Alert.alert(titulo, undefined, [...opcoes.map((o) => ({ text: o.rotulo, onPress: o.acao, style: o.perigo ? ('destructive' as const) : ('default' as const) })), { text: 'Cancelar', style: 'cancel' }]);
}

function confirmar(titulo: string, texto: string, botao: string, acao: () => void) {
  Alert.alert(titulo, texto, [
    { text: 'Cancelar', style: 'cancel' },
    { text: botao, style: 'destructive', onPress: acao },
  ]);
}

// ── Topo: editar, duplicar, excluir ───────────────────────────────────────────

export function AcoesDaMeta({ meta }: { meta: DetalheMeta }) {
  const excluir = useSumirMeta(meta.id, () => impulsoMetas.excluir(meta.id));
  const [duplicando, setDuplicando] = useState(false);
  const botoes: { icone: NomeIcone; rotulo: string; acao: () => void; perigo?: boolean }[] = [];
  if (meta.pode_editar) botoes.push({ icone: 'create-outline', rotulo: 'Editar', acao: () => router.push(`/modulo/impulso/editar/${meta.id}` as Href) });
  if (meta.pode_duplicar) botoes.push({ icone: 'copy-outline', rotulo: 'Duplicar', acao: () => setDuplicando(true) });
  else if (meta.pode_solicitar_duplicacao) botoes.push({ icone: 'copy-outline', rotulo: 'Pedir cópia', acao: () => router.push(`/modulo/impulso/duplicar/${meta.id}` as Href) });
  if (meta.pode_excluir)
    botoes.push({
      icone: 'trash-outline',
      rotulo: 'Excluir',
      perigo: true,
      acao: () =>
        confirmar('Excluir esta atividade?', meta.avaliacao ? 'Ela já foi avaliada: a pontuação do mês é recalculada.' : 'A outra ponta será avisada.', 'Excluir', () =>
          excluir.mutate(undefined, {
            onSuccess: (r) => {
              vibrar();
              router.back();
              setTimeout(() => Alert.alert('Excluída', r.mensagem), 300);
            },
            onError: (e) => Alert.alert('Não foi possível excluir', mensagemDoErro(e)),
          }),
        ),
    });
  if (!botoes.length) return null;
  return (
    <>
      <View className="flex-row flex-wrap gap-2">
        {botoes.map((b) => (
          <Botao key={b.rotulo} titulo={b.rotulo} icone={b.icone} tamanho="sm" variante={b.perigo ? 'perigo' : 'secundario'} larguraTotal={false} carregando={b.perigo && excluir.isPending} onPress={b.acao} />
        ))}
      </View>
      {meta.pode_duplicar ? <FolhaDuplicar meta={meta} aberta={duplicando} aoFechar={() => setDuplicando(false)} /> : null}
    </>
  );
}

function FolhaDuplicar({ meta, aberta, aoFechar }: { meta: DetalheMeta; aberta: boolean; aoFechar: () => void }) {
  const pessoas = usePessoasDaMeta(meta.id, 'duplicar', aberta);
  const duplicar = useDuplicarMeta(meta.id);
  const [para, setPara] = useState<number | null>(meta.colaborador?.id ?? null);
  return (
    <Folha aberta={aberta} titulo="Duplicar atividade" aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave">
        A cópia leva título, descrição, prazo, recorrência, responsáveis e o to-do inteiro — e abre na edição para você ajustar. Para alguém de outra área, vai para o gestor de lá aprovar.
      </Texto>
      <Seletor
        rotulo="Para quem vai a cópia"
        placeholder="Escolha"
        carregando={pessoas.isPending}
        itens={(pessoas.data?.pessoas ?? []).map((p) => ({ id: p.id, nome: p.nome, detalhe: p.setor ?? undefined }))}
        valor={para}
        aoEscolher={setPara}
      />
      {duplicar.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(duplicar.error)}
        </Texto>
      ) : null}
      <Botao
        titulo="Duplicar"
        icone="copy"
        carregando={duplicar.isPending}
        desativado={!para}
        onPress={() =>
          para &&
          duplicar.mutate(para, {
            onSuccess: (r) => {
              vibrar();
              aoFechar();
              router.push(`/modulo/impulso/editar/${r.meta_id}` as Href);
              setTimeout(() => Alert.alert('Cópia criada', r.mensagem), 400);
            },
          })
        }
      />
    </Folha>
  );
}

// ── Pedido pendente: aprovar/recusar ou desistir ──────────────────────────────

export function DecisaoDoPedido({ meta }: { meta: DetalheMeta }) {
  const decidir = useAcaoMeta(meta.id, ({ decisao, motivo }: { decisao: 'aprovar' | 'recusar'; motivo?: string }) => impulsoMetas.decidir(meta.id, decisao, motivo));
  const cancelar = useSumirMeta(meta.id, () => impulsoMetas.cancelarSolicitacao(meta.id));
  const [recusando, setRecusando] = useState(false);
  const [motivo, setMotivo] = useState('');
  if (meta.aprovacao !== 'PENDENTE' || !(meta.pode_decidir || meta.pode_cancelar_solicitacao)) return null;
  const quem = meta.solicitada_por && meta.solicitada_por.id !== meta.colaborador?.id ? `${meta.solicitada_por.nome} pediu para ${meta.colaborador?.nome ?? ''}` : null;
  return (
    <Aviso cor={estado.alerta} icone="hourglass-outline">
      <View className="gap-3">
        <Texto variante="corpoForte">{meta.pode_decidir ? 'Aguardando a sua decisão' : 'Seu pedido aguarda o gestor'}</Texto>
        {quem ? (
          <Texto variante="legenda" tom="suave">
            {quem}.
          </Texto>
        ) : null}
        {meta.duplicada_de ? (
          <Texto variante="legenda" tom="suave">
            {`É um pedido de duplicação de "${meta.duplicada_de.titulo}".`}
          </Texto>
        ) : null}
        {meta.pode_decidir ? (
          recusando ? (
            <View className="gap-2">
              <Campo placeholder="Motivo da recusa (opcional)" value={motivo} onChangeText={setMotivo} />
              <View className="flex-row gap-2">
                <Botao
                  titulo="Confirmar recusa"
                  variante="perigo"
                  tamanho="sm"
                  style={{ flex: 1 }}
                  carregando={decidir.isPending}
                  onPress={() => decidir.mutate({ decisao: 'recusar', motivo: motivo.trim() }, { onSuccess: () => vibrar() })}
                />
                <Botao titulo="Voltar" variante="secundario" tamanho="sm" style={{ flex: 1 }} onPress={() => setRecusando(false)} />
              </View>
            </View>
          ) : (
            <View className="flex-row gap-2">
              <Botao titulo="Aprovar" icone="checkmark" tamanho="sm" style={{ flex: 1 }} carregando={decidir.isPending} onPress={() => decidir.mutate({ decisao: 'aprovar' }, { onSuccess: () => vibrar() })} />
              <Botao titulo="Recusar" icone="close" variante="secundario" tamanho="sm" style={{ flex: 1 }} onPress={() => setRecusando(true)} />
            </View>
          )
        ) : null}
        {meta.pode_cancelar_solicitacao ? (
          <Botao
            titulo="Cancelar o pedido"
            icone="close-circle-outline"
            variante="secundario"
            tamanho="sm"
            carregando={cancelar.isPending}
            onPress={() =>
              confirmar('Cancelar o pedido?', 'A solicitação some e o gestor é avisado.', 'Cancelar pedido', () =>
                cancelar.mutate(undefined, {
                  onSuccess: (r) => {
                    vibrar();
                    router.back();
                    setTimeout(() => Alert.alert('Cancelado', r.mensagem), 300);
                  },
                }),
              )
            }
          />
        ) : null}
        {decidir.isError || cancelar.isError ? (
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(decidir.error ?? cancelar.error)}
          </Texto>
        ) : null}
      </View>
    </Aviso>
  );
}

// ── De onde a meta veio ───────────────────────────────────────────────────────

export function OrigemDaMeta({ meta }: { meta: DetalheMeta }) {
  const itens: { icone: NomeIcone; texto: string; acao?: () => void }[] = [];
  if (meta.ideia_de_origem)
    itens.push({ icone: 'bulb-outline', texto: `Nasceu de uma ideia aprovada no Inovar (${meta.ideia_de_origem.tipo.toLowerCase()} · ${meta.ideia_de_origem.impacto})${meta.sou_ponto_focal ? '. Você é o ponto focal: monte o plano e os passos.' : '.'}` });
  if (meta.duplicada_de) itens.push({ icone: 'copy-outline', texto: `Cópia de "${meta.duplicada_de.titulo}"`, acao: () => router.push(`/modulo/impulso/${meta.duplicada_de!.id}` as Href) });
  if (meta.chamado_suporte) itens.push({ icone: 'headset-outline', texto: `Chamado de suporte #${meta.chamado_suporte}: fechar o chamado conclui a meta.` });
  if (meta.tarefa_origem) itens.push({ icone: 'clipboard-outline', texto: `Tarefa de reunião: ${meta.tarefa_origem.titulo}` });
  if (meta.numero_da_ocorrencia > 1) itens.push({ icone: 'repeat-outline', texto: `${meta.numero_da_ocorrencia}ª ocorrência desta tarefa recorrente.` });
  if (meta.proxima_ocorrencia) itens.push({ icone: 'arrow-forward-circle-outline', texto: 'Próxima ocorrência já criada', acao: () => router.push(`/modulo/impulso/${meta.proxima_ocorrencia!.id}` as Href) });
  if (!itens.length) return null;
  return (
    <View className="gap-2">
      {itens.map((i) => (
        <Pressionavel key={i.texto} onPress={i.acao} disabled={!i.acao} style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start' }} accessibilityLabel={i.texto}>
          <Icone nome={i.icone} tamanho={16} cor={marca[500]} style={{ marginTop: 1 }} />
          <Texto variante="legenda" tom={i.acao ? 'marca' : 'suave'} className="flex-1">
            {i.texto}
          </Texto>
        </Pressionavel>
      ))}
    </View>
  );
}

// ── Entregar com link ─────────────────────────────────────────────────────────

export function useEntregar(id: number) {
  return useAcaoMeta(id, (link: string) => impulsoMetas.entregar(id, link));
}

// ── To-do: pôr, corrigir, tirar e mudar a ordem ───────────────────────────────

export function EdicaoDoToDo({ meta }: { meta: DetalheMeta }) {
  const novo = useAcaoMeta(meta.id, (texto: string) => impulsoMetas.novoItem(meta.id, texto));
  const [texto, setTexto] = useState('');
  if (!meta.pode_adicionar_item) return null;
  return (
    <View className="gap-2">
      <View className="flex-row items-center gap-2">
        <View className="flex-1">
          <Campo placeholder="Adicionar passo…" maxLength={300} value={texto} onChangeText={setTexto} returnKeyType="done" />
        </View>
        <Botao
          titulo="Pôr"
          icone="add"
          tamanho="sm"
          larguraTotal={false}
          carregando={novo.isPending}
          desativado={!texto.trim()}
          onPress={() => novo.mutate(texto.trim(), { onSuccess: () => setTexto('') })}
        />
      </View>
      {novo.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(novo.error)}
        </Texto>
      ) : null}
    </View>
  );
}

/** Opções de um passo (pressionar e segurar): corrigir, subir, descer, tirar. */
export function useOpcoesDoPasso(meta: DetalheMeta) {
  const editar = useAcaoMeta(meta.id, ({ id, texto }: { id: number; texto: string }) => impulsoMetas.editarItem(id, texto));
  const excluir = useAcaoMeta(meta.id, (id: number) => impulsoMetas.excluirItem(id));
  const ordem = useAcaoMeta(meta.id, (ids: number[]) => impulsoMetas.reordenar(meta.id, ids));
  const [corrigindo, setCorrigindo] = useState<{ id: number; texto: string } | null>(null);
  const erro = editar.error ?? excluir.error ?? ordem.error;

  function abrir(itemId: number) {
    if (!meta.pode_mexer_itens) return;
    const i = meta.itens.findIndex((x) => x.id === itemId);
    const item = meta.itens[i];
    const ids = meta.itens.map((x) => x.id);
    const mover = (para: number) => {
      const nova = [...ids];
      nova.splice(i, 1);
      nova.splice(para, 0, itemId);
      ordem.mutate(nova);
    };
    menu(item.texto, [
      { rotulo: 'Corrigir o texto', acao: () => setCorrigindo({ id: item.id, texto: item.texto }) },
      ...(i > 0 ? [{ rotulo: 'Subir', acao: () => mover(i - 1) }] : []),
      ...(i < ids.length - 1 ? [{ rotulo: 'Descer', acao: () => mover(i + 1) }] : []),
      { rotulo: 'Tirar o passo', perigo: true, acao: () => confirmar('Tirar este passo?', `"${item.texto}" sai do to-do (e quem marcou também).`, 'Tirar', () => excluir.mutate(item.id)) },
    ]);
  }

  const folha = (
    <Folha aberta={!!corrigindo} titulo="Corrigir o passo" aoFechar={() => setCorrigindo(null)}>
      <Campo value={corrigindo?.texto ?? ''} onChangeText={(v) => setCorrigindo((c) => (c ? { ...c, texto: v } : c))} maxLength={300} autoFocus />
      {editar.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(editar.error)}
        </Texto>
      ) : null}
      <Botao
        titulo="Salvar"
        icone="checkmark"
        carregando={editar.isPending}
        desativado={!corrigindo?.texto.trim()}
        onPress={() => corrigindo && editar.mutate({ id: corrigindo.id, texto: corrigindo.texto.trim() }, { onSuccess: () => setCorrigindo(null) })}
      />
    </Folha>
  );
  return { abrir, folha, erro: excluir.isError || ordem.isError ? erro : null, ocupado: ordem.isPending || excluir.isPending };
}

// ── Anexos ────────────────────────────────────────────────────────────────────

export function NovoAnexo({ meta }: { meta: DetalheMeta }) {
  const cores = useCores();
  const anexar = useAcaoMeta(meta.id, (a: { titulo?: string; url?: string; arquivo?: ArquivoLocal | null }) => impulsoMetas.anexar(meta.id, a));
  const [modo, setModo] = useState<'arquivo' | 'link' | null>(null);
  const [arquivos, setArquivos] = useState<ArquivoLocal[]>([]);
  const [url, setUrl] = useState('');
  const [titulo, setTitulo] = useState('');
  if (!meta.pode_anexar) return null;
  function fechar() {
    setModo(null);
    setArquivos([]);
    setUrl('');
    setTitulo('');
  }
  return (
    <>
      <View className="flex-row flex-wrap gap-2">
        <Botao titulo="Foto ou arquivo" icone="attach" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setModo('arquivo')} />
        <Botao titulo="Link" icone="link" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setModo('link')} />
      </View>
      <Folha aberta={modo != null} titulo={modo === 'link' ? 'Anexar link' : 'Anexar arquivo'} aoFechar={fechar}>
        {modo === 'link' ? (
          <Campo rotulo="Endereço" placeholder="https://…" autoCapitalize="none" keyboardType="url" value={url} onChangeText={setUrl} />
        ) : (
          <ArquivosEscolhidos rotulo="Arquivo" arquivos={arquivos} aoMudar={setArquivos} maximo={1} />
        )}
        <Campo rotulo="Nome (opcional)" placeholder="Como aparece na lista" value={titulo} onChangeText={setTitulo} maxLength={200} />
        {anexar.isError ? (
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(anexar.error)}
          </Texto>
        ) : null}
        <Botao
          titulo="Anexar"
          icone="cloud-upload-outline"
          carregando={anexar.isPending}
          desativado={modo === 'link' ? !url.trim() : !arquivos.length}
          onPress={() =>
            anexar.mutate(modo === 'link' ? { url: url.trim(), titulo: titulo.trim() } : { arquivo: arquivos[0], titulo: titulo.trim() }, {
              onSuccess: () => {
                vibrar();
                fechar();
              },
            })
          }
        />
        <Texto variante="legenda" tom="fraco" style={{ color: cores.texto3 }}>
          Quem anexou (ou o gestor da meta) renomeia e tira depois.
        </Texto>
      </Folha>
    </>
  );
}

export function useOpcoesDoAnexo(meta: DetalheMeta) {
  const editar = useAcaoMeta(meta.id, ({ id, titulo, url }: { id: number; titulo: string; url?: string }) => impulsoMetas.editarAnexo(meta.id, id, { titulo, url }));
  const excluir = useAcaoMeta(meta.id, (id: number) => impulsoMetas.excluirAnexo(meta.id, id));
  const [editando, setEditando] = useState<{ id: number; titulo: string; url: string; link: boolean } | null>(null);

  function abrir(anexoId: number) {
    const a = meta.anexos.find((x) => x.id === anexoId);
    if (!a?.pode_mexer) return;
    menu(a.nome, [
      { rotulo: a.tipo === 'LINK' ? 'Renomear ou corrigir o link' : 'Renomear', acao: () => setEditando({ id: a.id, titulo: a.nome, url: a.tipo === 'LINK' ? (a.url ?? '') : '', link: a.tipo === 'LINK' }) },
      {
        rotulo: 'Excluir',
        perigo: true,
        acao: () => confirmar('Excluir o anexo?', `"${a.nome}" sai da meta e não volta.`, 'Excluir', () => excluir.mutate(a.id, { onError: (e) => Alert.alert('Não foi possível', mensagemDoErro(e)) })),
      },
    ]);
  }

  const folha = (
    <Folha aberta={!!editando} titulo="Editar anexo" aoFechar={() => setEditando(null)}>
      <Campo rotulo="Nome" value={editando?.titulo ?? ''} onChangeText={(v) => setEditando((e) => (e ? { ...e, titulo: v } : e))} maxLength={200} />
      {editando?.link ? <Campo rotulo="Link" autoCapitalize="none" keyboardType="url" value={editando.url} onChangeText={(v) => setEditando((e) => (e ? { ...e, url: v } : e))} /> : null}
      {editar.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(editar.error)}
        </Texto>
      ) : null}
      <Botao
        titulo="Salvar"
        icone="checkmark"
        carregando={editar.isPending}
        onPress={() => editando && editar.mutate({ id: editando.id, titulo: editando.titulo.trim(), url: editando.link ? editando.url.trim() : undefined }, { onSuccess: () => setEditando(null) })}
      />
    </Folha>
  );
  return { abrir, folha };
}

// ── Responsáveis e parceiros ──────────────────────────────────────────────────

export function PessoasDaMeta({ meta }: { meta: DetalheMeta }) {
  const [quem, setQuem] = useState<'participantes' | 'parceiros' | null>(null);
  if (!meta.pode_editar_participantes && !meta.pode_chamar_parceiro) return null;
  return (
    <>
      <View className="flex-row flex-wrap gap-2">
        {meta.pode_editar_participantes ? <Botao titulo="Mudar responsáveis" icone="people-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setQuem('participantes')} /> : null}
        {meta.pode_chamar_parceiro ? <Botao titulo="Chamar para fazer junto" icone="person-add-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setQuem('parceiros')} /> : null}
      </View>
      {quem ? <FolhaPessoas meta={meta} para={quem} aoFechar={() => setQuem(null)} /> : null}
    </>
  );
}

function FolhaPessoas({ meta, para, aoFechar }: { meta: DetalheMeta; para: 'participantes' | 'parceiros'; aoFechar: () => void }) {
  const lista = usePessoasDaMeta(meta.id, para, true);
  const salvar = useAcaoMeta(meta.id, (ids: number[]) => (para === 'participantes' ? impulsoMetas.responsaveis(meta.id, ids) : impulsoMetas.chamarParceiros(meta.id, ids)));
  const [escolhidos, setEscolhidos] = useState<number[] | null>(null);
  const atuais = escolhidos ?? lista.data?.escolhidos ?? [];
  return (
    <Folha aberta titulo={para === 'participantes' ? 'Outros responsáveis' : 'Chamar para fazer junto'} aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave">
        {para === 'participantes'
          ? 'A meta continua no nome do colaborador principal — estes acompanham e podem marcar os itens do to-do. A troca vira comentário na meta.'
          : 'Qualquer pessoa do Impulso, de qualquer setor (o seu vem primeiro). Cada uma recebe o convite e precisa aceitar.'}
      </Texto>
      {lista.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(lista.error)}
        </Texto>
      ) : (
        <EscolhaDePessoas
          rotulo={para === 'participantes' ? 'Responsáveis' : 'Convidar'}
          acao={para === 'participantes' ? 'Escolher responsáveis' : 'Escolher colegas'}
          pessoas={lista.data?.pessoas ?? []}
          carregando={lista.isPending}
          escolhidos={atuais}
          aoMudar={setEscolhidos}
        />
      )}
      {salvar.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(salvar.error)}
        </Texto>
      ) : null}
      <Botao
        titulo={para === 'participantes' ? 'Salvar responsáveis' : 'Enviar convites'}
        icone="checkmark"
        carregando={salvar.isPending}
        desativado={lista.isPending || (para === 'parceiros' && !atuais.length)}
        onPress={() =>
          salvar.mutate(atuais, {
            onSuccess: (r) => {
              vibrar();
              aoFechar();
              if (r.mensagem) Alert.alert('Pronto', r.mensagem);
            },
          })
        }
      />
    </Folha>
  );
}

// ── Comentário: excluir (autor, gestor da meta ou superusuário) ──────────────

export function useExcluirComentario(meta: DetalheMeta) {
  const excluir = useAcaoMeta(meta.id, (id: number) => impulsoMetas.excluirComentario(id));
  return (id: number) =>
    confirmar('Excluir o comentário?', 'Ele some do histórico da meta.', 'Excluir', () => excluir.mutate(id, { onError: (e) => Alert.alert('Não foi possível', mensagemDoErro(e)) }));
}

/** Link para a página da meta no portal (o que ainda faltar aqui). */
export function NoPortal({ meta }: { meta: DetalheMeta }) {
  return (
    <Pressionavel onPress={() => abrirNoPortal(meta.url_web, 'Meta')} style={{ flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'center', padding: 8 }} accessibilityLabel="Abrir a meta no portal">
      <Icone nome="open-outline" tamanho={15} cor={marca[500]} />
      <Texto variante="legenda" tom="marca" style={{ fontFamily: fontes.seminegrito }}>
        Abrir esta meta no portal
      </Texto>
    </Pressionavel>
  );
}
