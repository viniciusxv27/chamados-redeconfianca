/** Fotos da avaliação: tirar na hora (câmera) ou escolher da galeria — como "tirar ou enviar arquivo" da web. */
import { Image } from 'expo-image';
import * as ImagePicker from 'expo-image-picker';
import { Alert, View } from 'react-native';

import { Botao, Cartao, Icone, Pressionavel, Texto } from '@/components/ui';
import { estado, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { ArquivoLocal } from '@/services/modulos/renova';

/** Abre a câmera ou a galeria e devolve as fotos escolhidas (já reduzidas pelo seletor). */
export async function escolherFotos(camera: boolean, quantas = 1): Promise<ArquivoLocal[]> {
  const permissao = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
  if (!permissao.granted) {
    Alert.alert('Sem permissão', camera ? 'Libere a câmera nas configurações para fotografar.' : 'Libere as fotos nas configurações para anexar.');
    return [];
  }
  const opcoes: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.7, allowsMultipleSelection: !camera && quantas > 1, selectionLimit: quantas };
  const r = camera ? await ImagePicker.launchCameraAsync(opcoes) : await ImagePicker.launchImageLibraryAsync(opcoes);
  if (r.canceled) return [];
  return r.assets.slice(0, quantas).map((a, i) => ({ uri: a.uri, nome: a.fileName ?? `foto-${Date.now()}-${i}.jpg`, tipo: a.mimeType ?? 'image/jpeg' }));
}

/** Uma foto pedida (frente, traseira…): a miniatura e os botões de câmera e galeria. */
export function FotoPedida({
  titulo,
  descricao,
  obrigatoria,
  arquivo,
  aoMudar,
  erro,
}: {
  titulo: string;
  descricao: string;
  obrigatoria: boolean;
  arquivo: ArquivoLocal | null;
  aoMudar: (a: ArquivoLocal | null) => void;
  erro?: boolean;
}) {
  const cores = useCores();
  const pegar = async (camera: boolean) => {
    const [a] = await escolherFotos(camera);
    if (a) aoMudar(a);
  };
  return (
    <Cartao style={{ padding: 14, gap: 10, borderWidth: erro && !arquivo ? 1.5 : 0, borderColor: estado.perigo }}>
      <View className="flex-row items-center gap-3">
        {arquivo ? (
          <Image source={{ uri: arquivo.uri }} style={{ width: 64, height: 64, borderRadius: raios.md }} contentFit="cover" />
        ) : (
          <View style={{ width: 64, height: 64, borderRadius: raios.md, backgroundColor: cores.superficie2, alignItems: 'center', justifyContent: 'center' }}>
            <Icone nome="camera-outline" tamanho={24} cor={cores.texto3} />
          </View>
        )}
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte">{obrigatoria ? `${titulo} *` : `${titulo} (opcional)`}</Texto>
          <Texto variante="legenda" tom="suave">
            {descricao}
          </Texto>
        </View>
        {arquivo ? (
          <Pressionavel onPress={() => aoMudar(null)} accessibilityRole="button" accessibilityLabel={`Tirar a foto ${titulo}`} style={{ padding: 6 }}>
            <Icone nome="trash-outline" tamanho={20} cor={estado.perigo} />
          </Pressionavel>
        ) : null}
      </View>
      <View className="flex-row gap-2">
        <Botao titulo={arquivo ? 'Tirar de novo' : 'Câmera'} icone="camera-outline" tamanho="sm" variante="secundario" onPress={() => void pegar(true)} style={{ flex: 1 }} />
        <Botao titulo="Galeria" icone="images-outline" tamanho="sm" variante="fantasma" onPress={() => void pegar(false)} style={{ flex: 1 }} />
      </View>
    </Cartao>
  );
}

/** As fotos das avarias (até ``maximo``). */
export function FotosAvaria({ fotos, maximo, aoMudar }: { fotos: ArquivoLocal[]; maximo: number; aoMudar: (f: ArquivoLocal[]) => void }) {
  const cabem = maximo - fotos.length;
  const pegar = async (camera: boolean) => {
    const novas = await escolherFotos(camera, cabem);
    if (novas.length) aoMudar([...fotos, ...novas].slice(0, maximo));
  };
  return (
    <Cartao style={{ padding: 14, gap: 10 }}>
      <Texto variante="corpoForte">{`Avarias (opcional, até ${maximo})`}</Texto>
      <Texto variante="legenda" tom="suave">
        Fotografe de perto cada risco, trinco ou amassado sinalizado no checklist.
      </Texto>
      {fotos.length ? (
        <View className="flex-row flex-wrap gap-2">
          {fotos.map((f, i) => (
            <Pressionavel key={`${f.uri}-${i}`} onPress={() => aoMudar(fotos.filter((_, j) => j !== i))} accessibilityRole="button" accessibilityLabel={`Tirar a avaria ${i + 1}`}>
              <Image source={{ uri: f.uri }} style={{ width: 70, height: 70, borderRadius: raios.md }} contentFit="cover" />
              <View style={{ position: 'absolute', right: 4, top: 4, backgroundColor: 'rgba(0,0,0,0.55)', borderRadius: 10, padding: 2 }}>
                <Icone nome="close" tamanho={14} cor="#FFFFFF" />
              </View>
            </Pressionavel>
          ))}
        </View>
      ) : null}
      {cabem > 0 ? (
        <View className="flex-row gap-2">
          <Botao titulo="Câmera" icone="camera-outline" tamanho="sm" variante="secundario" onPress={() => void pegar(true)} style={{ flex: 1 }} />
          <Botao titulo="Galeria" icone="images-outline" tamanho="sm" variante="fantasma" onPress={() => void pegar(false)} style={{ flex: 1 }} />
        </View>
      ) : null}
    </Cartao>
  );
}
