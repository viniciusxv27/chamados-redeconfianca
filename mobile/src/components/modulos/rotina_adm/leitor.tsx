/**
 * Leitor de código de barras pela câmera (expo-camera) + digitar à mão.
 *
 * A câmera lê serial/IMEI/ICCID e o código do produto (Code 128, EAN, DataMatrix, QR…). Cada leitura
 * vai para ``aoLer`` uma vez: o mesmo código fica ignorado por alguns segundos (a câmera parada em cima
 * da etiqueta leria dezenas de vezes — e produto sem serial conta uma unidade por bip). Para contar outra
 * unidade do mesmo produto, tire a câmera e aponte de novo.
 */
import { type BarcodeType, CameraView, useCameraPermissions } from 'expo-camera';
import { useRef, useState } from 'react';
import { View } from 'react-native';

import { Botao, Campo, Icone, Pressionavel, Texto } from '@/components/ui';
import { raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';

const TIPOS: BarcodeType[] = ['code128', 'code39', 'code93', 'ean13', 'ean8', 'upc_a', 'upc_e', 'itf14', 'codabar', 'datamatrix', 'qr', 'pdf417'];
const MESMO_CODIGO_MS = 2500;
const ENTRE_LEITURAS_MS = 700;

export function Leitor({
  aoLer,
  desativado = false,
  placeholder = 'Serial / IMEI / código do produto',
  rotuloBotao = 'Contar',
  alturaCamera = 220,
  cameraAberta = true,
}: {
  aoLer: (codigo: string) => void;
  desativado?: boolean;
  placeholder?: string;
  rotuloBotao?: string;
  alturaCamera?: number;
  /** Começa com a câmera aberta (contagem) ou fechada (Centro de Recuperação). */
  cameraAberta?: boolean;
}) {
  const cores = useCores();
  const [permissao, pedirPermissao] = useCameraPermissions();
  const [camera, setCamera] = useState(cameraAberta);
  const [lanterna, setLanterna] = useState(false);
  const [digitado, setDigitado] = useState('');
  const ultimo = useRef<{ codigo: string; em: number }>({ codigo: '', em: 0 });

  function lido(dado: string) {
    const codigo = dado.replace(/\s+/g, '').toUpperCase();
    if (!codigo || desativado) return;
    const agora = Date.now();
    const antes = ultimo.current;
    if (agora - antes.em < ENTRE_LEITURAS_MS) return;
    if (codigo === antes.codigo && agora - antes.em < MESMO_CODIGO_MS) return;
    ultimo.current = { codigo, em: agora };
    aoLer(codigo);
  }

  function enviarDigitado() {
    const codigo = digitado.trim();
    if (!codigo || desativado) return;
    setDigitado('');
    aoLer(codigo);
  }

  const semPermissao = permissao && !permissao.granted;

  return (
    <View style={{ gap: 12 }}>
      {camera ? (
        <View style={{ height: alturaCamera, borderRadius: raios.lg, overflow: 'hidden', backgroundColor: '#000' }}>
          {permissao?.granted ? (
            <>
              <CameraView
                style={{ flex: 1 }}
                facing="back"
                enableTorch={lanterna}
                active={!desativado}
                barcodeScannerSettings={{ barcodeTypes: TIPOS }}
                onBarcodeScanned={desativado ? undefined : (r) => lido(r.data)}
              />
              {/* Mira no meio da imagem. */}
              <View pointerEvents="none" style={{ position: 'absolute', left: '10%', right: '10%', top: '38%', bottom: '38%', borderWidth: 2, borderColor: 'rgba(255,255,255,0.85)', borderRadius: 10 }} />
              <View style={{ position: 'absolute', right: 10, top: 10, flexDirection: 'row', gap: 8 }}>
                <Pressionavel
                  onPress={() => setLanterna((v) => !v)}
                  accessibilityRole="button"
                  accessibilityLabel={lanterna ? 'Desligar a lanterna' : 'Ligar a lanterna'}
                  style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: 'rgba(0,0,0,0.5)', alignItems: 'center', justifyContent: 'center' }}>
                  <Icone nome={lanterna ? 'flash' : 'flash-outline'} tamanho={20} cor="#FFFFFF" />
                </Pressionavel>
                <Pressionavel
                  onPress={() => setCamera(false)}
                  accessibilityRole="button"
                  accessibilityLabel="Fechar a câmera"
                  style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: 'rgba(0,0,0,0.5)', alignItems: 'center', justifyContent: 'center' }}>
                  <Icone nome="close" tamanho={20} cor="#FFFFFF" />
                </Pressionavel>
              </View>
            </>
          ) : (
            <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: 12, padding: 20 }}>
              <Icone nome="camera-outline" tamanho={32} cor="#FFFFFF" />
              <Texto variante="legenda" tom="branco" className="text-center">
                {semPermissao && !permissao?.canAskAgain
                  ? 'A câmera está bloqueada para o app. Libere nos ajustes do celular ou digite o código abaixo.'
                  : 'Use a câmera para bipar o serial/IMEI ou o código do produto.'}
              </Texto>
              {!permissao || permissao.canAskAgain ? <Botao titulo="Liberar a câmera" icone="camera-outline" tamanho="sm" onPress={() => void pedirPermissao()} /> : null}
            </View>
          )}
        </View>
      ) : (
        <Botao titulo="Abrir a câmera para bipar" icone="barcode-outline" variante="secundario" onPress={() => setCamera(true)} />
      )}
      <View className="flex-row items-end gap-2">
        <View className="flex-1">
          <Campo
            value={digitado}
            onChangeText={setDigitado}
            placeholder={placeholder}
            icone="keypad-outline"
            autoCapitalize="characters"
            autoCorrect={false}
            maxLength={64}
            returnKeyType="send"
            onSubmitEditing={enviarDigitado}
            submitBehavior="submit"
            editable={!desativado}
            accessibilityLabel="Código digitado"
          />
        </View>
        <Botao titulo={rotuloBotao} icone="add" onPress={enviarDigitado} desativado={desativado || !digitado.trim()} />
      </View>
      <Texto variante="legenda" style={{ color: cores.texto3 }}>
        Mesmo produto sem serial: tire a câmera da etiqueta e aponte de novo para contar outra unidade.
      </Texto>
    </View>
  );
}
