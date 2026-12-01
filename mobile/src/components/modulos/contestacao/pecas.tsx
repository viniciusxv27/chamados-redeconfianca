/**
 * Peças da Contestação no app: folha de ação, escolha de evidência (câmera, galeria ou arquivo),
 * selos de situação, cartões de venda e de contestação, avisos e o compartilhar do CSV.
 */
import * as DocumentPicker from 'expo-document-picker';
import { File, Paths } from 'expo-file-system';
import * as Haptics from 'expo-haptics';
import * as ImagePicker from 'expo-image-picker';
import { type Href, router } from 'expo-router';
import * as Sharing from 'expo-sharing';
import { type ReactNode, useState } from 'react';
import { Alert, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Botao, Campo, Cartao, Icone, type NomeIcone, Selo, Texto } from '@/components/ui';
import { estado, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { Arquivo, Contestacao, Nao, Trava, Venda } from '@/services/modulos/contestacao';
import { reais } from '@/utils/dinheiro';
import { comAlfa, dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

export const COR_CONTESTACAO = '#9A3412';

// ── Cores das situações ──────────────────────────────────────────────────────
export const COR_SITUACAO_VENDA: Record<string, string> = {
  contestada: estado.info,
  sim: estado.sucesso,
  nao: estado.secundaria,
  sim_incompleto: estado.alerta,
  pendente: '#9CA3AF',
};

export const COR_STATUS: Record<string, string> = {
  pending: estado.alerta,
  accepted: estado.info,
  rejected: estado.perigo,
  confirmed: estado.sucesso,
  denied: '#7C3AED',
};

export function corDaSituacaoCarrinho(situacao: string) {
  if (situacao === 'pronta') return estado.sucesso;
  if (situacao === 'ja_contestada') return estado.info;
  if (situacao === 'loja_com_pendencia') return estado.alerta;
  return estado.perigo;
}

export function corDoNao(n: Nao) {
  if (n.situacao_cn === 'aguardando') return estado.alerta;
  if (n.situacao_cn === 'discorda') return estado.perigo;
  return estado.secundaria;
}

// ── Folha de baixo (ações com texto) ─────────────────────────────────────────
export function Folha({ aberta, titulo, aoFechar, children }: { aberta: boolean; titulo: string; aoFechar: () => void; children: ReactNode }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={aberta} transparent animationType="slide" onRequestClose={aoFechar} statusBarTranslucent>
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <Pressable style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.4)' }} onPress={aoFechar} accessibilityLabel="Fechar" />
        <View
          style={{
            backgroundColor: cores.fundo,
            borderTopLeftRadius: raios['2xl'],
            borderTopRightRadius: raios['2xl'],
            paddingTop: 10,
            paddingBottom: Math.max(insets.bottom, 16) + 4,
            maxHeight: '88%',
          }}>
          <View style={{ alignSelf: 'center', width: 40, height: 5, borderRadius: 3, backgroundColor: cores.borda, marginBottom: 10 }} />
          <ScrollView contentContainerStyle={{ paddingHorizontal: 20, gap: 14, paddingBottom: 8 }} keyboardShouldPersistTaps="handled">
            <Texto variante="titulo3">{titulo}</Texto>
            {children}
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

function CorpoTexto({ rotulo, minimo, botao, perigo, carregando, inicial, aoConfirmar }: { rotulo: string; minimo: number; botao: string; perigo?: boolean; carregando?: boolean; inicial?: string; aoConfirmar: (texto: string) => void }) {
  const [texto, setTexto] = useState(inicial ?? '');
  const curto = texto.trim().length < minimo;
  return (
    <>
      <Campo rotulo={rotulo} value={texto} onChangeText={setTexto} multiline ajuda={minimo > 0 ? `Pelo menos ${minimo} letras.` : undefined} />
      <Botao titulo={botao} variante={perigo ? 'perigo' : 'primario'} carregando={carregando} desativado={curto} onPress={() => aoConfirmar(texto.trim())} />
    </>
  );
}

/** Folha com um texto (justificativa do Não, motivo da discordância, parecer…). */
export function FolhaTexto({
  aberta,
  titulo,
  rotulo,
  explicacao,
  minimo = 0,
  botao,
  perigo,
  carregando,
  inicial,
  aoFechar,
  aoConfirmar,
}: {
  aberta: boolean;
  titulo: string;
  rotulo: string;
  explicacao?: string;
  minimo?: number;
  botao: string;
  perigo?: boolean;
  carregando?: boolean;
  inicial?: string;
  aoFechar: () => void;
  aoConfirmar: (texto: string) => void;
}) {
  return (
    <Folha aberta={aberta} titulo={titulo} aoFechar={aoFechar}>
      {explicacao ? (
        <Texto variante="legenda" tom="suave">
          {explicacao}
        </Texto>
      ) : null}
      {/* Montado só com a folha aberta: cada abertura começa do zero. */}
      {aberta ? <CorpoTexto rotulo={rotulo} minimo={minimo} botao={botao} perigo={perigo} carregando={carregando} inicial={inicial} aoConfirmar={aoConfirmar} /> : null}
    </Folha>
  );
}

// ── Evidência (câmera, galeria ou arquivo) ───────────────────────────────────
const MAXIMO = 20 * 1024 * 1024;

export function EscolherEvidencia({ rotulo, arquivo, aoMudar }: { rotulo: string; arquivo: Arquivo | null; aoMudar: (a: Arquivo | null) => void }) {
  const cores = useCores();

  async function foto(camera: boolean) {
    const permissao = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permissao.granted) {
      Alert.alert('Sem permissão', camera ? 'Libere a câmera nas configurações para fotografar.' : 'Libere as fotos nas configurações para anexar.');
      return;
    }
    const opcoes: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.7 };
    const r = camera ? await ImagePicker.launchCameraAsync(opcoes) : await ImagePicker.launchImageLibraryAsync(opcoes);
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    if ((a.fileSize ?? 0) > MAXIMO) return void Alert.alert('Arquivo grande demais', 'A evidência pode ter até 20 MB.');
    const nome = a.fileName && /\.(jpe?g|png|webp|heic)$/i.test(a.fileName) ? a.fileName : `evidencia-${Date.now()}.jpg`;
    aoMudar({ uri: a.uri, nome, tipo: a.mimeType ?? 'image/jpeg' });
  }

  async function documento() {
    const r = await DocumentPicker.getDocumentAsync({ type: ['application/pdf', 'image/*'], copyToCacheDirectory: true });
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    if ((a.size ?? 0) > MAXIMO) return void Alert.alert('Arquivo grande demais', 'A evidência pode ter até 20 MB.');
    aoMudar({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/octet-stream' });
  }

  return (
    <View className="gap-2">
      <Texto variante="legenda" tom="suave">
        {rotulo}
      </Texto>
      {arquivo ? (
        <View className="flex-row items-center gap-3" style={{ padding: 12, borderRadius: raios.lg, backgroundColor: cores.superficie, borderWidth: 1, borderColor: cores.borda }}>
          <Icone nome={arquivo.tipo.startsWith('image/') ? 'image-outline' : 'document-attach-outline'} tamanho={20} cor={COR_CONTESTACAO} />
          <Texto variante="legenda" className="flex-1" numberOfLines={1}>
            {arquivo.nome}
          </Texto>
          <Pressable onPress={() => aoMudar(null)} accessibilityLabel="Tirar o anexo" hitSlop={10}>
            <Icone nome="close-circle" tamanho={20} cor={cores.texto3} />
          </Pressable>
        </View>
      ) : (
        <View className="flex-row flex-wrap gap-2">
          <Botao titulo="Câmera" icone="camera-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void foto(true)} />
          <Botao titulo="Galeria" icone="images-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void foto(false)} />
          <Botao titulo="Arquivo" icone="document-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void documento()} />
        </View>
      )}
    </View>
  );
}

// ── Avisos, seções e ações ───────────────────────────────────────────────────
export function Aviso({ texto, cor = estado.alerta, icone = 'information-circle-outline' }: { texto: string; cor?: string; icone?: NomeIcone }) {
  return (
    <View className="flex-row items-start gap-2" style={{ padding: 12, borderRadius: raios.lg, backgroundColor: comAlfa(cor, 0.1) }}>
      <Icone nome={icone} tamanho={18} cor={cor} />
      <Texto variante="legenda" className="flex-1" style={{ color: cor }}>
        {texto}
      </Texto>
    </View>
  );
}

export function Secao({ titulo, children, direita }: { titulo: string; children: ReactNode; direita?: ReactNode }) {
  return (
    <View className="gap-3">
      <View className="flex-row items-center justify-between">
        <Texto variante="rotulo" tom="fraco">
          {titulo}
        </Texto>
        {direita}
      </View>
      {children}
    </View>
  );
}

export function confirmar(titulo: string, mensagem: string, botao = 'Confirmar', perigo = false) {
  return new Promise<boolean>((ok) => {
    Alert.alert(titulo, mensagem, [
      { text: 'Voltar', style: 'cancel', onPress: () => ok(false) },
      { text: botao, style: perigo ? 'destructive' : 'default', onPress: () => ok(true) },
    ]);
  });
}

/** Resultado de uma ação: vibra e mostra a frase do portal (ou o erro). Devolve se deu certo. */
export async function avisar(promessa: Promise<unknown>, padrao = 'Feito.') {
  try {
    const r = (await promessa) as { mensagem?: string } | undefined;
    if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
    Alert.alert('Pronto', r?.mensagem || padrao);
    return true;
  } catch (erro) {
    if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
    Alert.alert('Não deu certo', mensagemDoErro(erro));
    return false;
  }
}

/** Grava o CSV no cache do app e abre o compartilhar do aparelho (salvar, WhatsApp, e-mail…). */
export async function compartilharCsv(conteudo: string, nome: string) {
  const arquivo = new File(Paths.cache, nome.replace(/[^\w.\- ]+/g, '_'));
  if (arquivo.exists) arquivo.delete();
  arquivo.create();
  arquivo.write(conteudo);
  if (!(await Sharing.isAvailableAsync())) throw new Error('Este aparelho não tem como compartilhar arquivos.');
  await Sharing.shareAsync(arquivo.uri, { mimeType: 'text/csv', dialogTitle: 'Exportação da contestação', UTI: 'public.comma-separated-values-text' });
}

/** Linha de atalho do índice: tela nativa (rota) ou página do portal dentro do app. */
export function Atalho({ icone, titulo, texto, rota, portal, numero }: { icone: NomeIcone; titulo: string; texto?: string; rota?: string; portal?: string; numero?: number }) {
  const cores = useCores();
  return (
    <Cartao
      onPress={() => (rota ? router.push(rota as Href) : portal ? void abrirNoPortal(portal, titulo) : undefined)}
      acessibilidade={titulo}
      style={{ padding: 16, flexDirection: 'row', alignItems: 'center', gap: 14 }}>
      <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: comAlfa(COR_CONTESTACAO, 0.12), alignItems: 'center', justifyContent: 'center' }}>
        <Icone nome={icone} tamanho={20} cor={COR_CONTESTACAO} />
      </View>
      <View className="flex-1 gap-0.5">
        <Texto variante="corpoForte">{titulo}</Texto>
        {texto ? (
          <Texto variante="legenda" tom="suave" numberOfLines={2}>
            {texto}
          </Texto>
        ) : null}
      </View>
      {numero ? <Selo texto={String(numero)} cor={COR_CONTESTACAO} ponto={false} /> : null}
      {portal ? <Selo texto="portal" cor={cores.texto3} ponto={false} /> : null}
      <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
    </Cartao>
  );
}

// ── Cartões ──────────────────────────────────────────────────────────────────
export function CartaoVenda({ v, onPress }: { v: Venda; onPress: () => void }) {
  const cor = COR_SITUACAO_VENDA[v.situacao] ?? estado.secundaria;
  return (
    <Cartao onPress={onPress} acessibilidade={`Venda de ${v.cliente || v.vendedor}`} style={{ padding: 16, gap: 8 }}>
      <View className="flex-row items-start justify-between gap-3">
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={1}>
            {v.cliente || 'Cliente sem nome'}
          </Texto>
          <Texto variante="legenda" tom="suave" numberOfLines={1}>
            {[v.vendedor, v.pilar, v.data_venda].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        <Texto variante="corpoForte">{reais(v.receita)}</Texto>
      </View>
      <View className="flex-row flex-wrap items-center gap-2">
        <Selo texto={v.situacao_rotulo} cor={cor} />
        {v.contestacao ? <Selo texto={v.contestacao.status_rotulo} cor={COR_STATUS[v.contestacao.status] ?? estado.info} ponto={false} /> : null}
        {v.nao ? <Selo texto={v.nao.situacao_cn_rotulo} cor={corDoNao(v.nao)} ponto={false} /> : null}
        {v.sim_de_outro && !v.meu_rascunho ? <Selo texto={`Sim de ${v.sim_de_outro.nome}`} cor={estado.sucesso} ponto={false} /> : null}
      </View>
      {v.plano ? (
        <Texto variante="legenda" tom="fraco" numberOfLines={1}>
          {v.plano}
        </Texto>
      ) : null}
    </Cartao>
  );
}

export function CartaoContestacao({ c, onPress, direita }: { c: Contestacao; onPress: () => void; direita?: ReactNode }) {
  const cor = COR_STATUS[c.status] ?? estado.secundaria;
  return (
    <Cartao onPress={onPress} acessibilidade={`Contestação ${c.id}`} style={{ padding: 16, gap: 8 }}>
      <View className="flex-row items-start justify-between gap-3">
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={1}>
            #{c.id} · {c.venda.cliente || c.venda.vendedor}
          </Texto>
          <Texto variante="legenda" tom="suave" numberOfLines={1}>
            {[c.venda.filial, c.venda.vendedor, c.venda.pilar].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        <Texto variante="corpoForte">{reais(c.venda.receita)}</Texto>
      </View>
      <View className="flex-row flex-wrap items-center gap-2">
        <Selo texto={c.status_rotulo} cor={cor} />
        {c.pagamento !== 'not_applicable' ? <Selo texto={c.pagamento_rotulo} cor={c.pagamento === 'paid' ? estado.sucesso : estado.alerta} ponto={false} /> : null}
        {c.de_acordo_meu ? <Selo texto="Seu de acordo" cor={COR_CONTESTACAO} ponto={false} /> : null}
        {c.anexo_errado ? <Selo texto="Anexo errado" cor={estado.perigo} ponto={false} /> : null}
        {direita}
      </View>
      <Texto variante="legenda" tom="fraco" numberOfLines={2}>
        {c.motivo}
      </Texto>
      <Texto variante="legenda" tom="fraco">
        {dataHora(c.criada_em)}
      </Texto>
    </Cartao>
  );
}

/** As vendas que travam o envio da loja (equipe.trava_do_envio), com atalho para cada uma. */
export function QuadroTrava({ trava }: { trava: Trava }) {
  if (!trava.travado) return null;
  return (
    <View className="gap-3">
      <Aviso texto={`Envio travado: ${trava.faltam} venda(s) sem Sim nem Não. Responda todas para liberar.`} cor={estado.alerta} icone="lock-closed-outline" />
      {trava.lojas.map((loja) => (
        <Cartao key={loja.filial} style={{ padding: 14, gap: 8 }}>
          <Texto variante="corpoForte">
            {loja.filial} · faltam {loja.faltam}
          </Texto>
          {loja.itens.map((i) => (
            <Pressable key={i.id} onPress={() => router.push(`/modulo/contestacao/venda/${i.id}` as Href)} className="flex-row items-center gap-2" style={{ paddingVertical: 4 }}>
              <Texto variante="legenda" className="flex-1" numberOfLines={1}>
                {i.cliente || i.vendedor} · {i.valor}
              </Texto>
              <Selo texto={i.rotulo} cor={i.situacao === 'pendente' ? '#9CA3AF' : estado.alerta} ponto={false} />
            </Pressable>
          ))}
          {loja.mais ? (
            <Texto variante="legenda" tom="fraco">
              e mais {loja.mais}…
            </Texto>
          ) : null}
        </Cartao>
      ))}
    </View>
  );
}

/** "Faltam X" → abre a base filtrada nas vendas sem resposta. */
export function irParaVendas(params: Record<string, string> = {}) {
  router.push({ pathname: '/modulo/contestacao/vendas' as never, params });
}
