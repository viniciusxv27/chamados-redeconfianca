/**
 * Peças de formulário das telas de gestão (Mercadinho, Contracheque e Cursos): data com máscara,
 * interruptor, item marcável, folha de baixo para cima, escolher arquivo/foto e baixar planilha
 * (link assinado de 5 min) para o compartilhar do celular. Nada vai para o navegador.
 */
import * as DocumentPicker from 'expo-document-picker';
import { File, Paths } from 'expo-file-system';
import * as ImagePicker from 'expo-image-picker';
import * as Sharing from 'expo-sharing';
import type { ReactNode } from 'react';
import { Alert, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, Switch, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Campo, Cartao, Chip, Icone, type NomeIcone, Pressionavel, Texto } from '@/components/ui';
import { fontes, marca, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { comAlfa } from '@/utils/formatar';

/** Arquivo escolhido no celular, pronto para o FormData ({uri, name, type}). */
export type ArquivoLocal = { uri: string; nome: string; tipo: string; tamanho?: number };

export function anexar(corpo: FormData, campo: string, a: ArquivoLocal) {
  corpo.append(campo, { uri: a.uri, name: a.nome, type: a.tipo } as unknown as Blob);
}

function digitos(v: string, max: number) {
  return v.replace(/\D/g, '').slice(0, max);
}

export function mascaraData(v: string) {
  const d = digitos(v, 8);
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

export function dataDoIso(iso: string | null | undefined) {
  if (!iso) return '';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

export function hojeIso(dias = 0) {
  const data = new Date();
  data.setDate(data.getDate() + dias);
  return `${data.getFullYear()}-${String(data.getMonth() + 1).padStart(2, '0')}-${String(data.getDate()).padStart(2, '0')}`;
}

/** Data digitada DD/MM/AAAA com atalhos (hoje, +7, +30). */
export function CampoData({
  rotulo,
  valor,
  aoMudar,
  erro,
  atalhos = [0, 7, 30],
}: {
  rotulo: string;
  valor: string;
  aoMudar: (v: string) => void;
  erro?: string | null;
  atalhos?: number[];
}) {
  const nome = (d: number) => (d === 0 ? 'Hoje' : d === 1 ? 'Amanhã' : `Em ${d} dias`);
  const invalida = valor.length === 10 && !isoDaData(valor);
  return (
    <View className="gap-2">
      <Campo
        rotulo={rotulo}
        icone="calendar-outline"
        placeholder="DD/MM/AAAA"
        keyboardType="number-pad"
        maxLength={10}
        value={valor}
        onChangeText={(v) => aoMudar(mascaraData(v))}
        erro={erro ?? (invalida ? 'Data inválida' : null)}
      />
      {atalhos.length ? (
        <View className="flex-row flex-wrap gap-2">
          {atalhos.map((d) => (
            <Chip key={d} rotulo={nome(d)} ativo={isoDaData(valor) === hojeIso(d)} onPress={() => aoMudar(dataDoIso(hojeIso(d)))} />
          ))}
        </View>
      ) : null}
    </View>
  );
}

export function Interruptor({ rotulo, ajuda, valor, aoMudar }: { rotulo: string; ajuda?: string; valor: boolean; aoMudar: (v: boolean) => void }) {
  const cores = useCores();
  return (
    <View className="flex-row items-center gap-3">
      <View className="flex-1">
        <Texto variante="corpoForte">{rotulo}</Texto>
        {ajuda ? (
          <Texto variante="legenda" tom="fraco">
            {ajuda}
          </Texto>
        ) : null}
      </View>
      <Switch value={valor} onValueChange={aoMudar} trackColor={{ true: marca[500], false: cores.superficie3 }} thumbColor="#FFFFFF" accessibilityLabel={rotulo} />
    </View>
  );
}

/** Linha com caixa de marcar. */
export function Marcavel({ marcado, aoMudar, children, rotulo, desativado }: { marcado: boolean; aoMudar: (v: boolean) => void; children: ReactNode; rotulo: string; desativado?: boolean }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={() => (desativado ? undefined : aoMudar(!marcado))}
      accessibilityRole="checkbox"
      accessibilityState={{ checked: marcado, disabled: !!desativado }}
      accessibilityLabel={rotulo}
      escala={0.99}
      style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start', paddingVertical: 6, opacity: desativado ? 0.55 : 1 }}>
      <View
        style={{
          width: 22,
          height: 22,
          borderRadius: 6,
          marginTop: 1,
          borderWidth: 2,
          borderColor: marcado ? marca[500] : cores.borda,
          backgroundColor: marcado ? marca[500] : 'transparent',
          alignItems: 'center',
          justifyContent: 'center',
        }}>
        {marcado ? <Icone nome="checkmark" tamanho={15} cor="#FFFFFF" /> : null}
      </View>
      <View className="flex-1">{children}</View>
    </Pressionavel>
  );
}

/** Folha que sobe de baixo (observação, prazo, resposta). */
export function Folha({ aberta, titulo, aoFechar, children }: { aberta: boolean; titulo: string; aoFechar: () => void; children: ReactNode }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={aberta} transparent animationType="slide" onRequestClose={aoFechar} statusBarTranslucent>
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <Pressable style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.45)' }} onPress={aoFechar} accessibilityLabel="Fechar" />
        <View style={{ maxHeight: '88%', backgroundColor: cores.fundo, borderTopLeftRadius: raios['2xl'], borderTopRightRadius: raios['2xl'], paddingBottom: insets.bottom + 12 }}>
          <View style={{ alignSelf: 'center', width: 40, height: 5, borderRadius: 3, backgroundColor: cores.borda, marginTop: 10 }} />
          <Texto variante="titulo3" style={{ paddingHorizontal: 20, paddingTop: 14, paddingBottom: 6 }}>
            {titulo}
          </Texto>
          <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 12, gap: 14 }}>
            {children}
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** PDF(s) do celular (Arquivos/Drive). null = desistiu. */
export async function escolherPdfs(varios = false): Promise<ArquivoLocal[] | null> {
  const r = await DocumentPicker.getDocumentAsync({ type: 'application/pdf', multiple: varios, copyToCacheDirectory: true });
  if (r.canceled || !r.assets?.length) return null;
  return r.assets.map((a) => ({ uri: a.uri, nome: a.name || 'arquivo.pdf', tipo: a.mimeType || 'application/pdf', tamanho: a.size ?? undefined }));
}

/** Foto da galeria ou da câmera (quadrada, para a vitrine). null = desistiu. */
export async function escolherFoto(origem: 'galeria' | 'camera'): Promise<ArquivoLocal | null> {
  const opcoes: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], allowsEditing: true, aspect: [1, 1], quality: 0.8 };
  if (origem === 'camera') {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    if (!perm.granted) {
      Alert.alert('Câmera', 'Libere a câmera para o app nas configurações do celular.');
      return null;
    }
  }
  const r = origem === 'camera' ? await ImagePicker.launchCameraAsync(opcoes) : await ImagePicker.launchImageLibraryAsync(opcoes);
  if (r.canceled || !r.assets?.length) return null;
  const a = r.assets[0]!;
  const nome = a.fileName || `foto-${Date.now()}.jpg`;
  return { uri: a.uri, nome, tipo: a.mimeType || 'image/jpeg', tamanho: a.fileSize ?? undefined };
}

const TIPOS: Record<string, { mime: string; uti: string }> = {
  xlsx: { mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', uti: 'org.openxmlformats.spreadsheetml.sheet' },
  csv: { mime: 'text/csv', uti: 'public.comma-separated-values-text' },
};

/** Baixa a planilha (link assinado) e abre o compartilhar do celular (salvar em Arquivos, WhatsApp, e-mail…). */
export async function compartilharPlanilha(url: string, nome: string) {
  if (Platform.OS === 'web') {
    Alert.alert('Planilha', 'Baixar a planilha funciona no app do celular.');
    return;
  }
  try {
    if (!(await Sharing.isAvailableAsync())) {
      Alert.alert('Não deu para baixar', 'Este aparelho não tem como compartilhar o arquivo.');
      return;
    }
    const limpo = nome.replace(/[^\w.\- ]+/g, '_') || 'planilha.xlsx';
    const destino = new File(Paths.cache, limpo);
    if (destino.exists) destino.delete();
    const local = await File.downloadFileAsync(url, destino);
    const tipo = TIPOS[limpo.split('.').pop() ?? ''] ?? TIPOS.xlsx!;
    await Sharing.shareAsync(local.uri, { mimeType: tipo.mime, UTI: tipo.uti, dialogTitle: limpo });
  } catch (e) {
    Alert.alert('Não deu para baixar', mensagemDoErro(e));
  }
}

/** Pergunta antes de uma ação que não volta atrás. */
export function confirmar(titulo: string, texto: string, botao: string, acao: () => void, destrutivo = true) {
  Alert.alert(titulo, texto, [
    { text: 'Voltar', style: 'cancel' },
    { text: botao, style: destrutivo ? 'destructive' : 'default', onPress: acao },
  ]);
}

/** Cartão de menu (ícone, título, explicação, número e seta) que leva a outra tela. */
export function LinhaMenu({ icone, titulo, texto, numero, cor = marca[500], onPress }: { icone: NomeIcone; titulo: string; texto?: string; numero?: number | null; cor?: string; onPress: () => void }) {
  const cores = useCores();
  return (
    <Cartao onPress={onPress} acessibilidade={titulo} style={{ padding: 16, flexDirection: 'row', alignItems: 'center', gap: 14 }}>
      <View style={{ width: 42, height: 42, borderRadius: 14, backgroundColor: comAlfa(cor, 0.13), alignItems: 'center', justifyContent: 'center' }}>
        <Icone nome={icone} tamanho={21} cor={cor} />
      </View>
      <View className="flex-1 gap-0.5">
        <Texto variante="corpoForte">{titulo}</Texto>
        {texto ? (
          <Texto variante="legenda" tom="suave">
            {texto}
          </Texto>
        ) : null}
      </View>
      {numero ? (
        <View style={{ minWidth: 26, height: 26, borderRadius: 13, paddingHorizontal: 8, backgroundColor: cor, alignItems: 'center', justifyContent: 'center' }}>
          <Texto variante="legenda" tom="branco" style={{ fontFamily: fontes.negrito }}>
            {String(numero)}
          </Texto>
        </View>
      ) : null}
      <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} />
    </Cartao>
  );
}

/** Rolagem horizontal de chips (filtros). */
export function Pilulas<T extends string | number | undefined>({ opcoes, valor, aoMudar }: { opcoes: { valor: T; rotulo: string }[]; valor: T; aoMudar: (v: T) => void }) {
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20, flexGrow: 0 }}>
      {opcoes.map((o) => (
        <Chip key={String(o.valor ?? 'todos')} rotulo={o.rotulo} ativo={valor === o.valor} onPress={() => aoMudar(o.valor)} />
      ))}
    </ScrollView>
  );
}
