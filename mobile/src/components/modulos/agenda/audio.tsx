import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import { useState } from 'react';
import { ActivityIndicator, Alert, Platform, View } from 'react-native';

import { Botao, BotaoIcone, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { agenda } from '@/services/modulos/agenda';

import { tipoDoAudio } from './envio';

function tempo(segundos: number) {
  const s = Math.max(0, Math.floor(segundos || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`;
}

/**
 * "Áudio original" da ata: baixa pelo link assinado (vale poucos minutos) para o cache do app e toca aqui.
 * Áudio gravado no navegador do computador (webm) pode não tocar no iPhone: aí o Compartilhar abre em outro app.
 */
export function AudioOriginal({ transcricao }: { transcricao: number }) {
  const [arquivo, setArquivo] = useState<{ uri: string; nome: string } | null>(null);
  const [baixando, setBaixando] = useState(false);

  async function baixar() {
    setBaixando(true);
    try {
      const { url, nome } = await agenda.audio(transcricao);
      const destino = new File(Paths.cache, nome.replace(/[^\w.-]+/g, '_'));
      if (destino.exists) destino.delete();
      const local = await File.downloadFileAsync(url, destino);
      await setAudioModeAsync({ playsInSilentMode: true, allowsRecording: false }).catch(() => undefined);
      setArquivo({ uri: local.uri, nome });
    } catch (e) {
      Alert.alert('Não deu para abrir o áudio', mensagemDoErro(e));
    } finally {
      setBaixando(false);
    }
  }

  if (!arquivo) {
    return <Botao titulo={baixando ? 'Baixando o áudio…' : 'Ouvir o áudio da reunião'} icone="headset-outline" variante="secundario" carregando={baixando} onPress={() => void baixar()} />;
  }
  return <Reprodutor uri={arquivo.uri} nome={arquivo.nome} />;
}

function Reprodutor({ uri, nome }: { uri: string; nome: string }) {
  const cores = useCores();
  const player = useAudioPlayer(uri);
  const st = useAudioPlayerStatus(player);
  const pct = st.duration ? Math.min(100, (100 * st.currentTime) / st.duration) : 0;

  async function compartilhar() {
    try {
      if (!(await Sharing.isAvailableAsync())) throw new Error('Este aparelho não compartilha arquivos.');
      await Sharing.shareAsync(uri, { mimeType: tipoDoAudio(nome), dialogTitle: 'Compartilhar o áudio' });
    } catch (e) {
      Alert.alert('Não deu para compartilhar', mensagemDoErro(e));
    }
  }

  return (
    <View className="gap-2">
      <View className="flex-row items-center gap-2">
        <BotaoIcone icone="play-back" rotulo="Voltar 15 segundos" onPress={() => player.seekTo(Math.max(0, st.currentTime - 15))} />
        {st.isLoaded ? (
          <BotaoIcone
            icone={st.playing ? 'pause' : 'play'}
            rotulo={st.playing ? 'Pausar' : 'Tocar'}
            cor="#FFFFFF"
            fundo={marca[500]}
            onPress={() => {
              if (st.playing) return player.pause();
              if (st.duration && st.currentTime >= st.duration - 0.5) void player.seekTo(0);
              player.play();
            }}
          />
        ) : (
          <View style={{ width: 40, alignItems: 'center' }}>
            <ActivityIndicator color={marca[500]} />
          </View>
        )}
        <BotaoIcone icone="play-forward" rotulo="Avançar 15 segundos" onPress={() => player.seekTo(Math.min(st.duration || 0, st.currentTime + 15))} />
        <Texto variante="legenda" tom="fraco" className="flex-1" style={{ textAlign: 'right', fontVariant: ['tabular-nums'] }}>
          {`${tempo(st.currentTime)} / ${tempo(st.duration)}`}
        </Texto>
        {Platform.OS !== 'web' ? <BotaoIcone icone="share-outline" rotulo="Compartilhar o áudio" onPress={() => void compartilhar()} /> : null}
      </View>
      <View style={{ height: 6, borderRadius: 3, backgroundColor: cores.superficie3, overflow: 'hidden' }}>
        <View style={{ width: `${pct}%`, height: '100%', backgroundColor: marca[500] }} />
      </View>
      {!st.isLoaded ? (
        <Texto variante="legenda" tom="fraco">
          Se o áudio não tocar aqui (gravação feita no navegador do computador), use Compartilhar para abrir em outro app.
        </Texto>
      ) : null}
    </View>
  );
}
