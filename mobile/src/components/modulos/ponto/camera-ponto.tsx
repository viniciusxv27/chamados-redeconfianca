/**
 * Selfie da batida (câmera frontal), como o modal da web (templates/tangerino/meu_ponto.html):
 * enquadra, tira, confere e só então confirma o registro. A foto vai em data URL JPEG — o mesmo
 * formato que o navegador manda para a view do portal. Tamanho pequeno de propósito (a web manda
 * 480 px a 70%): o app pede a resolução 640x480 quando a câmera oferece e comprime a 50%.
 */
import { CameraView, useCameraPermissions } from 'expo-camera';
import { Image } from 'expo-image';
import { useRef, useState } from 'react';
import { ActivityIndicator, Linking, Modal, Platform, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Botao, BotaoIcone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';

function escolherTamanho(tamanhos: string[]) {
  if (tamanhos.includes('640x480')) return '640x480';
  if (tamanhos.includes('Medium')) return 'Medium';
  const medidas = tamanhos
    .map((t) => {
      const [l, a] = t.split('x').map(Number);
      return { t, l, a };
    })
    .filter((m) => m.l && m.a && Math.max(m.l, m.a) >= 480)
    .sort((x, y) => x.l * x.a - y.l * y.a);
  return medidas[0]?.t;
}

export function CameraPonto({
  aberta,
  titulo,
  rotuloConfirmar,
  enviando,
  aoFechar,
  aoConfirmar,
}: {
  aberta: boolean;
  titulo: string;
  rotuloConfirmar: string;
  enviando: boolean;
  aoFechar: () => void;
  aoConfirmar: (fotoDataUrl: string) => void;
}) {
  const insets = useSafeAreaInsets();
  const [permissao, pedirPermissao] = useCameraPermissions();
  const camera = useRef<CameraView>(null);
  const [pronta, setPronta] = useState(false);
  const [tamanho, setTamanho] = useState<string | undefined>(undefined);
  const [foto, setFoto] = useState<string | null>(null);
  const [tirando, setTirando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  function fechar() {
    setFoto(null);
    setErro(null);
    setPronta(false);
    aoFechar();
  }

  async function aoFicarPronta() {
    setPronta(true);
    if (Platform.OS === 'web' || tamanho) return;
    try {
      const lista = (await camera.current?.getAvailablePictureSizesAsync()) ?? [];
      setTamanho(escolherTamanho(lista));
    } catch {
      // sem a lista: usa o padrão da câmera
    }
  }

  async function tirar() {
    if (!camera.current || tirando) return;
    setTirando(true);
    setErro(null);
    try {
      const f = await camera.current.takePictureAsync({ base64: true, quality: 0.5, shutterSound: false });
      if (!f?.base64) throw new Error('sem foto');
      setFoto(f.base64.startsWith('data:') ? f.base64 : `data:image/jpeg;base64,${f.base64}`);
    } catch {
      setErro('Não deu para tirar a foto. Tente de novo.');
    } finally {
      setTirando(false);
    }
  }

  const negada = permissao && !permissao.granted;

  return (
    <Modal visible={aberta} animationType="slide" onRequestClose={fechar} statusBarTranslucent>
      <View style={{ flex: 1, backgroundColor: '#000' }}>
        <View style={{ paddingTop: insets.top + 8, paddingHorizontal: 12, flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <BotaoIcone icone="close" rotulo="Fechar" onPress={fechar} cor="#FFFFFF" fundo="rgba(255,255,255,0.16)" />
          <Texto variante="titulo3" tom="branco" className="flex-1" numberOfLines={1}>
            {titulo}
          </Texto>
        </View>

        <View style={{ flex: 1, margin: 16, borderRadius: 24, overflow: 'hidden', backgroundColor: '#111', alignItems: 'center', justifyContent: 'center' }}>
          {!permissao ? (
            <ActivityIndicator color="#fff" />
          ) : negada ? (
            <View style={{ padding: 24, gap: 14, alignItems: 'center' }}>
              <Texto tom="branco" className="text-center">
                A foto da batida é exigida pela Sólides. Libere a câmera para continuar.
              </Texto>
              {permissao.canAskAgain ? (
                <Botao titulo="Liberar a câmera" icone="camera-outline" larguraTotal={false} onPress={() => void pedirPermissao()} />
              ) : (
                <Botao titulo="Abrir os ajustes do celular" icone="settings-outline" larguraTotal={false} onPress={() => void Linking.openSettings()} />
              )}
            </View>
          ) : foto ? (
            <Image source={{ uri: foto }} style={{ width: '100%', height: '100%' }} contentFit="cover" accessibilityLabel="Prévia da foto" />
          ) : (
            <CameraView
              ref={camera}
              style={{ width: '100%', height: '100%' }}
              facing="front"
              pictureSize={tamanho}
              onCameraReady={() => void aoFicarPronta()}
              onMountError={() => setErro('Não foi possível abrir a câmera. Bata pelo aplicativo da Sólides.')}
            />
          )}
        </View>

        <View style={{ paddingHorizontal: 20, paddingBottom: insets.bottom + 16, gap: 10 }}>
          {erro ? (
            <Texto variante="legenda" style={{ color: estado.perigo }} className="text-center">
              {erro}
            </Texto>
          ) : (
            <Texto variante="legenda" tom="branco" className="text-center" style={{ opacity: 0.8 }}>
              {foto ? 'Confira a foto e confirme o registro.' : 'Enquadre o rosto e toque em tirar foto.'}
            </Texto>
          )}
          {foto ? (
            <View className="flex-row gap-3">
              <View className="flex-1">
                <Botao titulo="Refazer" variante="secundario" icone="refresh" desativado={enviando} onPress={() => setFoto(null)} />
              </View>
              <View className="flex-1">
                <Botao titulo={rotuloConfirmar} icone="checkmark" carregando={enviando} onPress={() => aoConfirmar(foto)} />
              </View>
            </View>
          ) : (
            <Botao titulo="Tirar foto" icone="camera" carregando={tirando} desativado={!pronta || !!negada} onPress={() => void tirar()} />
          )}
        </View>
      </View>
    </Modal>
  );
}
