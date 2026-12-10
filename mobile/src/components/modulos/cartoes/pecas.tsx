/**
 * Peças dos Cartões no app: o cartão desenhado, datas no jeito brasileiro, folha de baixo para cima,
 * escolha de comprovantes (câmera, galeria ou PDF), baixar a planilha e os selos da conciliação.
 */
import * as DocumentPicker from 'expo-document-picker';
import { File, Paths } from 'expo-file-system';
import * as ImagePicker from 'expo-image-picker';
import * as Sharing from 'expo-sharing';
import type { ReactNode } from 'react';
import { Alert, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, Switch, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Botao, Campo, Cartao, Chip, Icone, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { ArquivoLocal, CartaoResumo, Link, Situacao } from '@/services/modulos/cartoes';
import { reais } from '@/utils/dinheiro';

export const ROXO_CARTOES = '#7C3AED';

const FUNDO_BANDEIRA: Record<string, [string, string]> = {
  VISA: ['#1E3A8A', '#2563EB'],
  MASTERCARD: ['#7C2D12', '#EA580C'],
  ELO: ['#111827', '#374151'],
  AMEX: ['#0F766E', '#14B8A6'],
};

// ── Datas ────────────────────────────────────────────────────────────────────
export function mascaraData(v: string) {
  const d = v.replace(/\D/g, '').slice(0, 8);
  if (d.length <= 2) return d;
  if (d.length <= 4) return `${d.slice(0, 2)}/${d.slice(2)}`;
  return `${d.slice(0, 2)}/${d.slice(2, 4)}/${d.slice(4)}`;
}

/** 'DD/MM/AAAA' → 'AAAA-MM-DD' ('' se a data não existe). */
export function isoDaData(texto: string) {
  const m = texto.match(/^(\d{2})\/(\d{2})\/(\d{4})$/);
  if (!m) return '';
  const [, d, mes, a] = m;
  const data = new Date(Number(a), Number(mes) - 1, Number(d));
  if (data.getDate() !== Number(d) || data.getMonth() !== Number(mes) - 1) return '';
  return `${a}-${mes}-${d}`;
}

/** 'AAAA-MM-DD' → 'DD/MM/AAAA'. */
export function dataBR(iso: string | null | undefined) {
  if (!iso) return '';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
/** 'AAAA-MM' (ou 'AAAA-MM-DD') → 'mar/26'. */
export function rotuloMes(iso: string) {
  const [a, m] = iso.split('-').map(Number);
  return `${MESES[(m ?? 1) - 1]}/${String(a).slice(-2)}`;
}

// ── O cartão desenhado ───────────────────────────────────────────────────────
export function CartaoDesenhado({ c, onPress, rodape }: { c: CartaoResumo; onPress?: () => void; rodape?: ReactNode }) {
  const [de, ate] = FUNDO_BANDEIRA[c.bandeira] ?? ['#4C1D95', ROXO_CARTOES];
  return (
    <Pressable onPress={onPress} disabled={!onPress} accessibilityRole={onPress ? 'button' : undefined} accessibilityLabel={`${c.titulo}, final ${c.last4}`}>
      <View style={{ borderRadius: raios.xl, padding: 18, gap: 14, backgroundColor: de, opacity: c.ativo ? 1 : 0.6, borderWidth: 1, borderColor: ate }}>
        <View className="flex-row items-center justify-between">
          <Texto variante="corpoForte" tom="branco" numberOfLines={1} className="flex-1">
            {c.apelido || c.bandeira_nome}
          </Texto>
          {c.ativo ? (
            <Texto variante="rotulo" tom="branco">
              {c.bandeira_nome.toUpperCase()}
            </Texto>
          ) : (
            <Selo texto="Inativo" cor="#F87171" />
          )}
        </View>
        <Texto variante="titulo3" tom="branco" style={{ letterSpacing: 2 }}>
          {c.numero}
        </Texto>
        <View className="flex-row items-end justify-between gap-3">
          <View className="flex-1">
            <Texto variante="rotulo" tom="branco" style={{ opacity: 0.7 }}>
              RESPONSÁVEL
            </Texto>
            <Texto variante="legenda" tom="branco" numberOfLines={1}>
              {c.responsavel?.nome ?? '—'}
            </Texto>
          </View>
          <View style={{ alignItems: 'flex-end' }}>
            <Texto variante="rotulo" tom="branco" style={{ opacity: 0.7 }}>
              VALIDADE
            </Texto>
            <Texto variante="legenda" tom="branco">
              {c.validade}
            </Texto>
          </View>
        </View>
        {rodape ?? null}
      </View>
    </Pressable>
  );
}

// ── Campos ───────────────────────────────────────────────────────────────────
export function CampoData({ rotulo, valor, aoMudar, hoje, erro }: { rotulo: string; valor: string; aoMudar: (v: string) => void; hoje?: string; erro?: string | null }) {
  return (
    <View className="gap-2">
      <Campo rotulo={rotulo} icone="calendar-outline" placeholder="DD/MM/AAAA" keyboardType="number-pad" maxLength={10} value={valor} onChangeText={(v) => aoMudar(mascaraData(v))} erro={erro} />
      {hoje ? (
        <View className="flex-row flex-wrap gap-2">
          <Chip rotulo="Hoje" ativo={isoDaData(valor) === hoje} onPress={() => aoMudar(dataBR(hoje))} />
        </View>
      ) : null}
    </View>
  );
}

/** Seletor de opções de texto (o Seletor do app trabalha com id numérico). */
export function SeletorOpcao({ rotulo, placeholder, opcoes, valor, aoEscolher, erro }: { rotulo: string; placeholder: string; opcoes: { valor: string; rotulo: string }[]; valor: string; aoEscolher: (v: string) => void; erro?: string | null }) {
  const indice = opcoes.findIndex((o) => o.valor === valor);
  return (
    <Seletor
      rotulo={rotulo}
      placeholder={placeholder}
      itens={opcoes.map((o, i) => ({ id: i + 1, nome: o.rotulo }))}
      valor={indice >= 0 ? indice + 1 : null}
      aoEscolher={(id) => aoEscolher(opcoes[id - 1]?.valor ?? '')}
      erro={erro}
    />
  );
}

export function Alternar({ rotulo, valor, aoMudar, ajuda }: { rotulo: string; valor: boolean; aoMudar: (v: boolean) => void; ajuda?: string }) {
  const cores = useCores();
  return (
    <View className="gap-1">
      <View className="flex-row items-center gap-3">
        <Texto variante="corpoForte" className="flex-1">
          {rotulo}
        </Texto>
        <Switch value={valor} onValueChange={aoMudar} trackColor={{ true: marca[500], false: cores.superficie3 }} thumbColor="#FFFFFF" accessibilityLabel={rotulo} />
      </View>
      {ajuda ? (
        <Texto variante="legenda" tom="fraco">
          {ajuda}
        </Texto>
      ) : null}
    </View>
  );
}

// ── Folha (de baixo para cima) ───────────────────────────────────────────────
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

// ── Comprovantes (câmera, galeria ou arquivo) ────────────────────────────────
const MAXIMO_BYTES = 20 * 1024 * 1024;
export const MAX_COMPROVANTES = 6; // a web aceita até 6 por gasto (cartoes/views.py:MAX_COMPROVANTES)

export function EscolherComprovantes({ arquivos, aoMudar, maximo = MAX_COMPROVANTES, soPdf = false, rotulo }: { arquivos: ArquivoLocal[]; aoMudar: (a: ArquivoLocal[]) => void; maximo?: number; soPdf?: boolean; rotulo: string }) {
  const cores = useCores();
  const cabe = maximo - arquivos.length;

  function juntar(novos: ArquivoLocal[]) {
    aoMudar([...arquivos, ...novos].slice(0, maximo));
  }

  async function foto(camera: boolean) {
    const permissao = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permissao.granted) {
      Alert.alert('Sem permissão', camera ? 'Libere a câmera nas configurações para fotografar.' : 'Libere as fotos nas configurações para anexar.');
      return;
    }
    const opcoes: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.7, allowsMultipleSelection: !camera, selectionLimit: cabe };
    const r = camera ? await ImagePicker.launchCameraAsync(opcoes) : await ImagePicker.launchImageLibraryAsync(opcoes);
    if (r.canceled) return;
    const grandes = r.assets.filter((a) => (a.fileSize ?? 0) > MAXIMO_BYTES);
    if (grandes.length) Alert.alert('Arquivo grande demais', 'Cada comprovante pode ter até 20 MB.');
    juntar(
      r.assets
        .filter((a) => !grandes.includes(a))
        .map((a, i) => ({ uri: a.uri, nome: a.fileName && /\.(jpe?g|png|webp|heic)$/i.test(a.fileName) ? a.fileName : `comprovante-${Date.now()}-${i}.jpg`, tipo: a.mimeType ?? 'image/jpeg' })),
    );
  }

  async function documento() {
    const r = await DocumentPicker.getDocumentAsync({ type: soPdf ? ['application/pdf'] : ['application/pdf', 'image/*'], multiple: !soPdf && cabe > 1, copyToCacheDirectory: true });
    if (r.canceled) return;
    const grandes = r.assets.filter((a) => (a.size ?? 0) > MAXIMO_BYTES * (soPdf ? 3 : 1));
    if (grandes.length) Alert.alert('Arquivo grande demais', soPdf ? 'A fatura pode ter até 60 MB.' : 'Cada comprovante pode ter até 20 MB.');
    juntar(r.assets.filter((a) => !grandes.includes(a)).map((a) => ({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? (a.name.toLowerCase().endsWith('.pdf') ? 'application/pdf' : 'application/octet-stream') })));
  }

  return (
    <View className="gap-2">
      <Texto variante="legenda" tom="suave">
        {rotulo}
      </Texto>
      {arquivos.map((a, i) => (
        <View key={`${a.uri}-${i}`} className="flex-row items-center gap-3" style={{ padding: 12, borderRadius: raios.lg, backgroundColor: cores.superficie, borderWidth: 1, borderColor: cores.borda }}>
          <Icone nome={a.tipo.startsWith('image/') ? 'image-outline' : 'document-attach-outline'} tamanho={20} cor={ROXO_CARTOES} />
          <Texto variante="legenda" className="flex-1" numberOfLines={1}>
            {a.nome}
          </Texto>
          <Pressable onPress={() => aoMudar(arquivos.filter((_x, j) => j !== i))} accessibilityLabel="Tirar o arquivo" hitSlop={10}>
            <Icone nome="close-circle" tamanho={20} cor={cores.texto3} />
          </Pressable>
        </View>
      ))}
      {cabe > 0 ? (
        <View className="flex-row flex-wrap gap-2">
          {soPdf ? null : <Botao titulo="Câmera" icone="camera-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void foto(true)} />}
          {soPdf ? null : <Botao titulo="Galeria" icone="images-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void foto(false)} />}
          <Botao titulo={soPdf ? 'Escolher o PDF' : 'Arquivo (PDF)'} icone="document-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void documento()} />
        </View>
      ) : null}
    </View>
  );
}

// ── Planilha ─────────────────────────────────────────────────────────────────
/** Baixa a planilha .xlsx (link assinado de 5 min) e abre o compartilhar do celular. Nada vai ao navegador. */
export async function baixarPlanilha(pegarLink: () => Promise<Link>, titulo: string) {
  if (Platform.OS === 'web') {
    Alert.alert('Exportar', 'Baixar a planilha funciona no app do celular.');
    return;
  }
  try {
    if (!(await Sharing.isAvailableAsync())) {
      Alert.alert('Não deu para exportar', 'Este aparelho não tem como compartilhar o arquivo.');
      return;
    }
    const { url, nome } = await pegarLink();
    const destino = new File(Paths.cache, nome.replace(/[^\w.\- ]+/g, '_') || 'cartoes.xlsx');
    if (destino.exists) destino.delete();
    const local = await File.downloadFileAsync(url, destino);
    await Sharing.shareAsync(local.uri, {
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      UTI: 'org.openxmlformats.spreadsheetml.sheet',
      dialogTitle: titulo,
    });
  } catch (e) {
    Alert.alert('Não deu para exportar', mensagemDoErro(e));
  }
}

// ── Conciliação ──────────────────────────────────────────────────────────────
export const SITUACOES: Record<Situacao, { rotulo: string; cor: string; icone: 'checkmark-circle' | 'alert-circle' | 'help-circle' | 'remove-circle' }> = {
  conferido: { rotulo: 'Conferido', cor: estado.sucesso, icone: 'checkmark-circle' },
  divergente: { rotulo: 'Divergente', cor: estado.alerta, icone: 'alert-circle' },
  nao_lancado: { rotulo: 'Só na fatura', cor: estado.perigo, icone: 'help-circle' },
  sem_cobranca: { rotulo: 'Só no portal', cor: '#6B7280', icone: 'remove-circle' },
};

export function Secao({ titulo, children, direita }: { titulo: string; children: ReactNode; direita?: ReactNode }) {
  return (
    <View className="gap-3">
      <View className="flex-row items-center justify-between gap-3">
        <Texto variante="rotulo" tom="suave">
          {titulo.toUpperCase()}
        </Texto>
        {direita ?? null}
      </View>
      {children}
    </View>
  );
}

/** Barra horizontal com rótulo e valor (categorias, cartões). */
export function Barra({ rotulo, valor, fatia, cor = ROXO_CARTOES, detalhe }: { rotulo: string; valor: number; fatia: number; cor?: string; detalhe?: string }) {
  const cores = useCores();
  return (
    <View className="gap-1.5">
      <View className="flex-row items-center justify-between gap-3">
        <Texto variante="legenda" className="flex-1" numberOfLines={1}>
          {rotulo}
        </Texto>
        <Texto variante="legenda" tom="suave">
          {reais(valor)}
          {detalhe ? ` · ${detalhe}` : ''}
        </Texto>
      </View>
      <View style={{ height: 6, borderRadius: 3, backgroundColor: cores.superficie3 }}>
        <View style={{ width: `${Math.max(2, Math.min(100, fatia))}%`, height: 6, borderRadius: 3, backgroundColor: cor }} />
      </View>
    </View>
  );
}

export function Aviso({ texto, cor = estado.alerta }: { texto: string; cor?: string }) {
  return (
    <Cartao style={{ padding: 14, gap: 8, borderLeftWidth: 4, borderLeftColor: cor }}>
      <View className="flex-row items-start gap-2">
        <Icone nome="information-circle-outline" tamanho={18} cor={cor} />
        <Texto variante="legenda" className="flex-1">
          {texto}
        </Texto>
      </View>
    </Cartao>
  );
}
