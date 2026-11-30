import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, ScrollView, Share, View } from 'react-native';

import { EsqueletoBloco } from '@/components/modulos/comum';
import { BarraDetalhe, BotaoIcone, Cartao, EstadoErro, EstadoVazio, Segmentado, Tela, Texto } from '@/components/ui';
import { useTextoTranscricao } from '@/hooks/modulos/agenda';
import { mensagemDoErro } from '@/services/api';

/** "Transcrição Completa" da ata (texto formatado e o texto bruto do Whisper), com Compartilhar. */
export default function TextoDaTranscricao() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data, isPending, isError, error, refetch } = useTextoTranscricao(Number(id));
  const [qual, setQual] = useState<'formatada' | 'bruto'>('formatada');
  const texto = data ? (qual === 'formatada' ? data.formatada || data.bruto : data.bruto) : '';

  return (
    <Tela>
      <BarraDetalhe
        titulo="Transcrição completa"
        direita={
          texto ? (
            <BotaoIcone
              icone="share-outline"
              rotulo="Compartilhar o texto"
              onPress={() => void Share.share({ message: texto }).catch((e: unknown) => Alert.alert('Não deu para compartilhar', mensagemDoErro(e)))}
            />
          ) : undefined
        }
      />
      {isPending ? (
        <View className="gap-4 p-5">
          <EsqueletoBloco linhas={8} />
        </View>
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
      ) : (
        <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 14, paddingBottom: 40 }}>
          <Segmentado
            opcoes={[
              { valor: 'formatada', rotulo: 'Formatada' },
              { valor: 'bruto', rotulo: 'Texto bruto' },
            ]}
            valor={qual}
            aoMudar={setQual}
          />
          {data.cortado ? (
            <Texto variante="legenda" tom="fraco">
              O texto é muito longo: o app mostra o começo. Use Compartilhar ou o portal para o texto inteiro.
            </Texto>
          ) : null}
          {texto ? (
            <Cartao style={{ padding: 16 }}>
              <Texto selectable style={{ lineHeight: 22 }}>
                {texto}
              </Texto>
            </Cartao>
          ) : (
            <EstadoVazio icone="document-outline" titulo="Ainda sem texto" texto="O texto aparece quando a transcrição do áudio terminar." />
          )}
        </ScrollView>
      )}
    </Tela>
  );
}
