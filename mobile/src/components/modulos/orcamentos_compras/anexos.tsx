/**
 * Escolha de vários anexos: câmera, galeria ou documento. Cada escolha soma à anterior e cada arquivo pode ser
 * tirado. Usada nos Orçamentos de Compras e nas Rescisões; os limites (quantos, tipos e tamanho) vêm da API.
 */
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { Alert, Pressable, View } from 'react-native';

import { Botao, Icone, Texto } from '@/components/ui';
import { raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { ArquivoLocal } from '@/services/modulos/orcamentos_compras';
import { tamanhoArquivo } from '@/utils/formatar';

const MIME: Record<string, string> = {
  '.pdf': 'application/pdf',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.heic': 'image/heic',
  '.doc': 'application/msword',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.xls': 'application/vnd.ms-excel',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  '.xml': 'text/xml',
  '.txt': 'text/plain',
};

const extensao = (nome: string) => nome.match(/\.[^.]+$/)?.[0].toLowerCase() ?? '';

/** Nome da foto com a extensão do que ela é (o iPhone devolve JPEG com o nome original ".HEIC"). */
function nomeDaFoto(a: ImagePicker.ImagePickerAsset, i: number) {
  const tipo = a.mimeType ?? 'image/jpeg';
  const certa = Object.keys(MIME).find((e) => MIME[e] === tipo) ?? '.jpg';
  const base = a.fileName?.replace(/\.[^.]+$/, '') || `foto-${Date.now()}-${i + 1}`;
  return `${base}${certa}`;
}

export function Anexos({
  arquivos,
  aoMudar,
  maximo,
  extensoes,
  maxMb,
  rotulo,
  cor,
}: {
  arquivos: ArquivoLocal[];
  aoMudar: (a: ArquivoLocal[]) => void;
  maximo: number;
  extensoes: string[];
  maxMb: number;
  rotulo: string;
  cor: string;
}) {
  const cores = useCores();
  const cabe = maximo - arquivos.length;

  function juntar(novos: ArquivoLocal[]) {
    const avisos: string[] = [];
    const bons = novos.filter((a) => {
      if (!extensoes.includes(extensao(a.nome))) avisos.push(`"${a.nome}": tipo não aceito.`);
      else if ((a.tamanho ?? 0) > maxMb * 1024 * 1024) avisos.push(`"${a.nome}" passa de ${maxMb} MB.`);
      else return !arquivos.some((x) => x.nome === a.nome && x.tamanho === a.tamanho);
      return false;
    });
    if (bons.length > cabe) avisos.push(`Cabem até ${maximo} ${maximo === 1 ? 'arquivo' : 'arquivos'}.`);
    if (avisos.length) Alert.alert('Nem tudo entrou', avisos.join('\n'));
    if (bons.length) aoMudar([...arquivos, ...bons].slice(0, maximo));
  }

  async function foto(camera: boolean) {
    const permissao = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permissao.granted) {
      Alert.alert('Sem permissão', camera ? 'Libere a câmera nas configurações para fotografar.' : 'Libere as fotos nas configurações para anexar.');
      return;
    }
    const opcoes: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.7, allowsMultipleSelection: !camera && cabe > 1, selectionLimit: cabe };
    const r = camera ? await ImagePicker.launchCameraAsync(opcoes) : await ImagePicker.launchImageLibraryAsync(opcoes);
    if (!r.canceled) juntar(r.assets.map((a, i) => ({ uri: a.uri, nome: nomeDaFoto(a, i), tipo: a.mimeType ?? 'image/jpeg', tamanho: a.fileSize ?? undefined })));
  }

  async function documento() {
    const r = await DocumentPicker.getDocumentAsync({ type: [...new Set(extensoes.map((e) => MIME[e]).filter(Boolean))], multiple: cabe > 1, copyToCacheDirectory: true });
    if (!r.canceled) juntar(r.assets.map((a) => ({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? MIME[extensao(a.name)] ?? 'application/octet-stream', tamanho: a.size ?? undefined })));
  }

  return (
    <View className="gap-2">
      <Texto variante="legenda" tom="suave">
        {rotulo}
        {arquivos.length && maximo > 1 ? ` (${arquivos.length}/${maximo})` : ''}
      </Texto>
      {arquivos.map((a, i) => (
        <View key={`${a.uri}-${i}`} className="flex-row items-center gap-3" style={{ padding: 12, borderRadius: raios.lg, backgroundColor: cores.superficie2, borderWidth: 1, borderColor: cores.borda }}>
          <Icone nome={a.tipo.startsWith('image/') ? 'image-outline' : 'document-attach-outline'} tamanho={20} cor={cor} />
          <Texto variante="legenda" className="flex-1" numberOfLines={1}>
            {a.nome}
          </Texto>
          {a.tamanho ? (
            <Texto variante="legenda" tom="fraco">
              {tamanhoArquivo(a.tamanho)}
            </Texto>
          ) : null}
          <Pressable onPress={() => aoMudar(arquivos.filter((_x, j) => j !== i))} accessibilityRole="button" accessibilityLabel={`Tirar ${a.nome}`} hitSlop={10}>
            <Icone nome="close-circle" tamanho={20} cor={cores.texto3} />
          </Pressable>
        </View>
      ))}
      {cabe > 0 ? (
        <View className="flex-row flex-wrap gap-2">
          <Botao titulo="Câmera" icone="camera-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void foto(true)} />
          <Botao titulo="Galeria" icone="images-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void foto(false)} />
          <Botao titulo="Documento" icone="document-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void documento()} />
        </View>
      ) : null}
    </View>
  );
}
