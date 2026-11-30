/**
 * Peças dos formulários do núcleo (chamados, comunicados, perfil, reconhecimento):
 * folha que sobe de baixo (Modal), linha liga/desliga, aviso de erro e botões de anexo.
 */
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import type { ReactNode } from 'react';
import { Alert, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, StyleSheet, Switch, View } from 'react-native';
import Animated, { FadeIn, FadeOut, SlideInDown, SlideOutDown } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Botao, Icone, type NomeIcone, Pressionavel, Texto } from '@/components/ui';
import { estado, marca, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { ArquivoLocal } from '@/services/portal';
import { abrirNoPortal } from '@/utils/links';

/** Folha de baixo para cima com título, conteúdo rolável e botão principal opcional. */
export function Folha({
  aberta,
  aoFechar,
  titulo,
  subtitulo,
  children,
  acao,
  rodape,
}: {
  aberta: boolean;
  aoFechar: () => void;
  titulo: string;
  subtitulo?: string;
  children: ReactNode;
  acao?: { titulo: string; onPress: () => void; carregando?: boolean; desativado?: boolean; variante?: 'primario' | 'perigo'; icone?: NomeIcone };
  rodape?: ReactNode;
}) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={aberta} transparent animationType="none" onRequestClose={aoFechar} statusBarTranslucent>
      {aberta ? (
        <KeyboardAvoidingView style={{ flex: 1, justifyContent: 'flex-end' }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <Animated.View entering={FadeIn.duration(200)} exiting={FadeOut.duration(150)} style={[StyleSheet.absoluteFill, { backgroundColor: 'rgba(0,0,0,0.45)' }]}>
            <Pressable style={{ flex: 1 }} onPress={aoFechar} accessibilityLabel="Fechar" />
          </Animated.View>
          <Animated.View
            entering={SlideInDown.springify().damping(22).stiffness(200)}
            exiting={SlideOutDown.duration(180)}
            style={{ maxHeight: '88%', backgroundColor: cores.fundo, borderTopLeftRadius: raios['2xl'], borderTopRightRadius: raios['2xl'], paddingBottom: insets.bottom + 10 }}>
            <View style={{ alignSelf: 'center', width: 40, height: 5, borderRadius: 3, backgroundColor: cores.borda, marginTop: 10 }} />
            <View className="flex-row items-start gap-3 px-5 pb-2 pt-4">
              <View className="flex-1">
                <Texto variante="titulo3">{titulo}</Texto>
                {subtitulo ? (
                  <Texto variante="legenda" tom="fraco" style={{ marginTop: 2 }}>
                    {subtitulo}
                  </Texto>
                ) : null}
              </View>
              <Pressionavel onPress={aoFechar} hitSlop={10} accessibilityLabel="Fechar">
                <Icone nome="close" tamanho={22} cor={cores.texto3} />
              </Pressionavel>
            </View>
            <ScrollView contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 8, paddingBottom: 16, gap: 14 }} keyboardShouldPersistTaps="handled">
              {children}
            </ScrollView>
            {acao ? (
              <View style={{ paddingHorizontal: 20, paddingTop: 6 }}>
                <Botao titulo={acao.titulo} onPress={acao.onPress} carregando={acao.carregando} desativado={acao.desativado} variante={acao.variante ?? 'primario'} icone={acao.icone} tamanho="lg" />
              </View>
            ) : null}
            {rodape}
          </Animated.View>
        </KeyboardAvoidingView>
      ) : null}
    </Modal>
  );
}

/** Linha com rótulo, explicação e chave liga/desliga. */
export function Alternar({ rotulo, ajuda, valor, aoMudar, desativado }: { rotulo: string; ajuda?: string; valor: boolean; aoMudar: (v: boolean) => void; desativado?: boolean }) {
  const cores = useCores();
  return (
    <View className="flex-row items-center gap-3" style={{ paddingVertical: 6, opacity: desativado ? 0.5 : 1 }}>
      <View className="flex-1">
        <Texto variante="corpoForte">{rotulo}</Texto>
        {ajuda ? (
          <Texto variante="legenda" tom="fraco">
            {ajuda}
          </Texto>
        ) : null}
      </View>
      <Switch value={valor} onValueChange={aoMudar} disabled={desativado} trackColor={{ true: marca[500], false: cores.superficie3 }} thumbColor="#fff" accessibilityLabel={rotulo} />
    </View>
  );
}

export function AvisoErro({ mensagem }: { mensagem: string | null | undefined }) {
  if (!mensagem) return null;
  return (
    <Animated.View entering={FadeIn} className="flex-row items-center gap-2 rounded-md px-3 py-2.5" style={{ backgroundColor: `${estado.perigo}18` }}>
      <Icone nome="alert-circle" tamanho={18} cor={estado.perigo} />
      <Texto variante="legenda" tom="perigo" className="flex-1">
        {mensagem}
      </Texto>
    </Animated.View>
  );
}

export function AvisoOk({ mensagem }: { mensagem: string | null | undefined }) {
  if (!mensagem) return null;
  return (
    <Animated.View entering={FadeIn} className="flex-row items-center gap-2 rounded-md px-3 py-2.5" style={{ backgroundColor: `${estado.sucesso}18` }}>
      <Icone nome="checkmark-circle" tamanho={18} cor={estado.sucesso} />
      <Texto variante="legenda" style={{ color: estado.sucesso }} className="flex-1">
        {mensagem}
      </Texto>
    </Animated.View>
  );
}

export type ArquivoEscolhido = ArquivoLocal & { tamanho?: number };

/** Câmera / fotos / arquivo do aparelho. `tipos` limita o que a galeria mostra. */
export async function escolherArquivos(origem: 'camera' | 'fotos' | 'arquivo', opcoes: { multiplos?: boolean; limite?: number; videos?: boolean } = {}): Promise<ArquivoEscolhido[]> {
  if (origem === 'arquivo') {
    const r = await DocumentPicker.getDocumentAsync({ multiple: opcoes.multiplos ?? true, copyToCacheDirectory: true });
    if (r.canceled) return [];
    return r.assets.map((a) => ({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/octet-stream', tamanho: a.size }));
  }
  const camera = origem === 'camera';
  const permissao = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
  if (!permissao.granted) {
    Alert.alert('Sem permissão', camera ? 'Libere a câmera nas configurações para fotografar.' : 'Libere as fotos nas configurações para anexar.');
    return [];
  }
  const config: ImagePicker.ImagePickerOptions = {
    mediaTypes: opcoes.videos ? ['images', 'videos'] : ['images'],
    quality: 0.7,
    allowsMultipleSelection: !camera && (opcoes.multiplos ?? true),
    selectionLimit: opcoes.limite ?? 10,
  };
  const r = camera ? await ImagePicker.launchCameraAsync(config) : await ImagePicker.launchImageLibraryAsync(config);
  if (r.canceled) return [];
  return r.assets.map((a, i) => ({
    uri: a.uri,
    nome: a.fileName ?? `${a.type === 'video' ? 'video' : 'foto'}-${Date.now()}-${i}.${a.type === 'video' ? 'mp4' : 'jpg'}`,
    tipo: a.mimeType ?? (a.type === 'video' ? 'video/mp4' : 'image/jpeg'),
    tamanho: a.fileSize,
  }));
}

/** Os três botões tracejados de anexar (câmera, fotos, arquivo). */
export function BotoesAnexo({ aoEscolher, videos }: { aoEscolher: (origem: 'camera' | 'fotos' | 'arquivo') => void; videos?: boolean }) {
  return (
    <View className="flex-row gap-2">
      {Platform.OS !== 'web' ? <BotaoAnexo icone="camera-outline" rotulo="Câmera" onPress={() => aoEscolher('camera')} /> : null}
      <BotaoAnexo icone="images-outline" rotulo={videos ? 'Fotos e vídeos' : 'Fotos'} onPress={() => aoEscolher('fotos')} />
      <BotaoAnexo icone="document-attach-outline" rotulo="Arquivo" onPress={() => aoEscolher('arquivo')} />
    </View>
  );
}

function BotaoAnexo({ icone, rotulo, onPress }: { icone: NomeIcone; rotulo: string; onPress: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={onPress}
      vibrar
      escala={0.95}
      accessibilityLabel={rotulo}
      style={{ flex: 1, height: 64, borderRadius: raios.md, borderWidth: 1.5, borderStyle: 'dashed', borderColor: cores.borda, alignItems: 'center', justifyContent: 'center', gap: 4, backgroundColor: cores.superficie }}>
      <Icone nome={icone} tamanho={20} cor={marca[500]} />
      <Texto variante="legenda" tom="suave">
        {rotulo}
      </Texto>
    </Pressionavel>
  );
}

/** Lista de arquivos escolhidos (com remover). */
export function ListaArquivos({ arquivos, aoRemover }: { arquivos: ArquivoEscolhido[]; aoRemover: (i: number) => void }) {
  const cores = useCores();
  return (
    <>
      {arquivos.map((a, i) => (
        <View key={`${a.uri}-${i}`} className="flex-row items-center gap-3 rounded-md px-3 py-2.5" style={{ backgroundColor: cores.superficie }}>
          <Icone nome={a.tipo.startsWith('image/') ? 'image-outline' : a.tipo.startsWith('video/') ? 'videocam-outline' : 'document-outline'} tamanho={20} cor={marca[500]} />
          <Texto variante="legenda" numberOfLines={1} className="flex-1">
            {a.nome}
          </Texto>
          <Pressionavel onPress={() => aoRemover(i)} hitSlop={10} accessibilityLabel={`Remover ${a.nome}`}>
            <Icone nome="close-circle" tamanho={20} cor={cores.texto3} />
          </Pressionavel>
        </View>
      ))}
    </>
  );
}

/** "Mais no portal": telas da web sem versão nativa, abertas DENTRO do app (WebView logada). */
export function MaisNoPortal({ itens, titulo = 'Mais no portal' }: { itens: ({ rotulo: string; caminho: string; icone?: NomeIcone } | false | null | undefined)[]; titulo?: string }) {
  const cores = useCores();
  const lista = itens.filter((i): i is { rotulo: string; caminho: string; icone?: NomeIcone } => !!i);
  if (!lista.length) return null;
  return (
    <View style={{ gap: 8 }}>
      <Texto variante="rotulo" tom="fraco" className="px-1">
        {titulo}
      </Texto>
      <View style={{ borderRadius: raios.lg, backgroundColor: cores.superficie, overflow: 'hidden' }}>
        {lista.map((i) => (
          <Pressionavel
            key={i.caminho}
            onPress={() => void abrirNoPortal(i.caminho, i.rotulo)}
            escala={0.985}
            accessibilityLabel={i.rotulo}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 16, paddingVertical: 13, borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
            <Icone nome={i.icone ?? 'globe-outline'} tamanho={19} cor={marca[500]} />
            <Texto variante="corpoForte" className="flex-1">
              {i.rotulo}
            </Texto>
            <Icone nome="chevron-forward" tamanho={17} cor={cores.texto3} />
          </Pressionavel>
        ))}
      </View>
    </View>
  );
}
