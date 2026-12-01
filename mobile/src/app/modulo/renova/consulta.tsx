import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, View } from 'react-native';

import { BarraDetalhe, Tela, Texto } from '@/components/ui';
import { Web } from '@/components/ui/web';
import { marca } from '@/constants/theme';

const CONSULTA_PADRAO = 'https://www.consultaaparelhoimpedido.com.br/public-web/welcome';

/**
 * Consulta oficial do IMEI (aparelho impedido) DENTRO do app — o botão da etapa 1 da web.
 * Só abre o site oficial que a web usa (renova/conteudo.py CONSULTA_IMEI_URL); o print do
 * resultado volta para a avaliação pela galeria.
 */
export default function ConsultaImei() {
  const { url } = useLocalSearchParams<{ url?: string }>();
  const alvo = url && url.startsWith('https://www.consultaaparelhoimpedido.com.br/') ? url : CONSULTA_PADRAO;
  const [carregando, setCarregando] = useState(true);
  return (
    <Tela>
      <BarraDetalhe titulo="Consulta do IMEI" />
      <View style={{ paddingHorizontal: 20, paddingBottom: 8 }}>
        <Texto variante="legenda" tom="suave">
          Consulte o IMEI e tire um print mostrando que o aparelho NÃO tem restrição. Depois anexe o print na avaliação (Galeria).
        </Texto>
      </View>
      <View style={{ flex: 1 }}>
        <Web source={{ uri: alvo }} style={{ flex: 1 }} onLoadEnd={() => setCarregando(false)} />
        {carregando ? (
          <View style={{ position: 'absolute', top: 40, left: 0, right: 0, alignItems: 'center' }}>
            <ActivityIndicator color={marca[500]} />
          </View>
        ) : null}
      </View>
    </Tela>
  );
}
