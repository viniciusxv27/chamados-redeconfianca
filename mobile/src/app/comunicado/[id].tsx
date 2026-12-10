import * as Haptics from 'expo-haptics';
import { Image } from 'expo-image';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, FlatList, Platform, ScrollView, TextInput, useWindowDimensions, View } from 'react-native';
import Animated, { FadeIn, FadeInDown, ZoomIn } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { BotaoCurtir } from '@/components/comunicados/botao-curtir';
import { abrirArquivo } from '@/components/modulos/comum';
import { Avatar, BarraDetalhe, Botao, BotaoIcone, Esqueleto, EstadoErro, Icone, Pressionavel, Selo, Tela, Texto } from '@/components/ui';
import { estado, fontes, marca, raios } from '@/constants/theme';
import {
  useApagarComentarioComunicado,
  useComentarComunicado,
  useComentariosComunicado,
  useComunicado,
  useExcluirComunicado,
  useSituacaoComunicado,
} from '@/hooks/consultas';
import { mensagemDoErro } from '@/services/api';
import { useCores } from '@/providers/tema';
import { dataHora, tamanhoArquivo, tempoRelativo } from '@/utils/formatar';

export default function DetalheComunicado() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  // Em telas de 360 de largura (muito Android) ícone + texto não cabem nos dois botões lado a lado.
  const estreito = width < 400;
  const { data, isPending, isError, error, refetch } = useComunicado(numero);
  const situacao = useSituacaoComunicado(numero);
  const excluir = useExcluirComunicado(numero);
  const [pagina, setPagina] = useState(0);

  // Editar e excluir: quem enviou e o SUPERADMIN (edit/delete_communication_view).
  function menu() {
    Alert.alert('Comunicado', undefined, [
      { text: 'Editar', onPress: () => router.push({ pathname: '/comunicado/editar/[id]', params: { id: String(numero) } } as unknown as Href) },
      {
        text: 'Excluir',
        style: 'destructive',
        onPress: () =>
          Alert.alert('Excluir comunicado', 'Some para todos que receberam. Não dá para desfazer.', [
            { text: 'Cancelar', style: 'cancel' },
            { text: 'Excluir', style: 'destructive', onPress: () => excluir.mutate(undefined, { onSuccess: () => router.back(), onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)) }) },
          ]),
      },
      { text: 'Cancelar', style: 'cancel' },
    ]);
  }

  function marcar(s: 'ESTOU_CIENTE' | 'ESTOU_COM_DUVIDA') {
    situacao.mutate(s, {
      onSuccess: () => Platform.OS !== 'web' && void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success),
    });
  }

  return (
    <Tela>
      <BarraDetalhe
        titulo="Comunicado"
        direita={
          data ? (
            <View className="flex-row items-center gap-2">
              <BotaoCurtir id={data.id} curti={data.curti} curtidas={data.curtidas} />
              {data.pode_editar ? <BotaoIcone icone="ellipsis-horizontal" rotulo="Editar ou excluir" onPress={menu} /> : null}
            </View>
          ) : undefined
        }
      />
      {isPending ? (
        <View className="gap-4 p-5">
          <Esqueleto altura={200} raio={raios.lg} />
          <Esqueleto largura="80%" altura={24} />
          <Esqueleto />
          <Esqueleto largura="90%" />
          <Esqueleto largura="70%" />
        </View>
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={refetch} />
      ) : (
        <>
          <ScrollView contentContainerStyle={{ paddingBottom: 32 }}>
            {data.imagens.length ? (
              <Animated.View entering={FadeIn.duration(400)}>
                <FlatList
                  data={data.imagens}
                  horizontal
                  pagingEnabled
                  showsHorizontalScrollIndicator={false}
                  keyExtractor={(u, i) => `${i}-${u}`}
                  onMomentumScrollEnd={(e) => setPagina(Math.round(e.nativeEvent.contentOffset.x / width))}
                  renderItem={({ item }) => (
                    <Image source={{ uri: item }} style={{ width, aspectRatio: 4 / 3, backgroundColor: cores.superficie3 }} contentFit="contain" transition={250} />
                  )}
                />
                {data.imagens.length > 1 ? (
                  <View className="flex-row justify-center gap-1.5 py-3">
                    {data.imagens.map((_, i) => (
                      <View key={i} style={{ width: i === pagina ? 18 : 6, height: 6, borderRadius: 3, backgroundColor: i === pagina ? marca[500] : cores.borda }} />
                    ))}
                  </View>
                ) : null}
              </Animated.View>
            ) : null}

            <Animated.View entering={FadeInDown.delay(80).duration(400)} className="gap-4 px-5 pt-4">
              <View className="flex-row flex-wrap gap-2">
                {data.fixado ? <Selo texto="Fixado" cor={marca[500]} ponto={false} /> : null}
                {data.obrigatorio ? <Selo texto="Leitura obrigatória" cor={estado.perigo} /> : null}
              </View>
              <Texto variante="titulo1" selectable style={data.cor_titulo && data.cor_titulo !== '#000000' ? { color: data.cor_titulo } : undefined}>
                {data.titulo}
              </Texto>
              <View className="flex-row items-center gap-3">
                <Avatar nome={data.autor?.nome ?? 'Rede Confiança'} foto={data.autor?.foto} tamanho={36} />
                <View>
                  <Texto variante="corpoForte">{data.autor?.nome ?? 'Rede Confiança'}</Texto>
                  <Texto variante="legenda" tom="fraco">
                    {dataHora(data.criado_em)}
                  </Texto>
                </View>
              </View>
              <Texto selectable style={{ fontSize: 16, lineHeight: 25 }}>
                {data.texto}
              </Texto>
              {data.anexos?.length ? (
                <View className="gap-2">
                  {data.anexos.map((anexo) => (
                    <Botao
                      key={anexo.id}
                      titulo={
                        anexo.tipo === 'video'
                          ? `Assistir: ${anexo.nome}`
                          : `Abrir ${anexo.rotulo ?? (anexo.tipo === 'pdf' ? 'PDF' : 'arquivo')}: ${anexo.nome}${anexo.tamanho ? ` (${tamanhoArquivo(anexo.tamanho)})` : ''}`
                      }
                      variante="secundario"
                      icone={anexo.tipo === 'video' ? 'play-circle-outline' : anexo.tipo === 'documento' ? (anexo.rotulo === 'Word' ? 'document-outline' : 'grid-outline') : 'document-text-outline'}
                      // O nome do arquivo enviado (com a extensão) faz o visualizador saber o tipo (Word/Excel).
                      onPress={() => void abrirArquivo(anexo.url, anexo.arquivo || anexo.nome)}
                    />
                  ))}
                </View>
              ) : null}
              {data.pode_ver_destinatarios ? (
                <Botao
                  titulo="Status dos destinatários"
                  variante="secundario"
                  icone="people-outline"
                  onPress={() => router.push({ pathname: '/destinatarios/[id]', params: { id: String(data.id) } } as unknown as Href)}
                />
              ) : null}
              {data.visualizacoes ? (
                <Texto variante="legenda" tom="fraco">
                  {`${data.visualizacoes} ${data.visualizacoes === 1 ? 'visualização' : 'visualizações'}`}
                </Texto>
              ) : null}
              <Comentarios id={data.id} />
            </Animated.View>
          </ScrollView>

          {/* Confirmação de leitura, como no portal (só para quem recebeu o comunicado) */}
          {data.sou_destinatario === false ? null : (
          <View style={{ paddingHorizontal: 20, paddingTop: 12, paddingBottom: Math.max(insets.bottom, 16), borderTopWidth: 1, borderTopColor: cores.borda, backgroundColor: cores.superficie }}>
            {data.situacao === 'ESTOU_CIENTE' ? (
              <Animated.View entering={ZoomIn.springify()} className="flex-row items-center justify-center gap-2 py-2">
                <Icone nome="checkmark-circle" tamanho={22} cor={estado.sucesso} />
                <Texto variante="corpoForte" tom="sucesso">
                  Você confirmou que está ciente
                </Texto>
              </Animated.View>
            ) : (
              <View className="gap-2">
                {data.situacao === 'ESTOU_COM_DUVIDA' ? (
                  <Texto variante="legenda" tom="suave" className="text-center">
                    Você marcou que está com dúvida. Quando entender, confirme abaixo.
                  </Texto>
                ) : null}
                <View className="flex-row gap-3">
                  {data.situacao !== 'ESTOU_COM_DUVIDA' ? (
                    <Botao titulo="Tenho dúvida" variante="secundario" icone={estreito ? undefined : 'help-circle-outline'} onPress={() => marcar('ESTOU_COM_DUVIDA')} style={{ flex: 1 }} desativado={situacao.isPending} />
                  ) : null}
                  <Botao titulo="Estou ciente" icone={estreito ? undefined : 'checkmark'} onPress={() => marcar('ESTOU_CIENTE')} carregando={situacao.isPending} style={{ flex: 1 }} />
                </View>
              </View>
            )}
          </View>
          )}
        </>
      )}
    </Tela>
  );
}

/** Comentários do comunicado (o detalhe da web): quem recebe comenta; apaga o autor ou quem gerencia usuários. */
function Comentarios({ id }: { id: number }) {
  const cores = useCores();
  const lista = useComentariosComunicado(id);
  const comentar = useComentarComunicado(id);
  const apagar = useApagarComentarioComunicado(id);
  const [texto, setTexto] = useState('');
  const pronto = texto.trim().length > 0 && !comentar.isPending;
  return (
    <View style={{ gap: 12, marginTop: 8 }}>
      <Texto variante="titulo3">{`Comentários${lista.data?.length ? ` (${lista.data.length})` : ''}`}</Texto>
      {(lista.data ?? []).map((c) => (
        <View key={c.id} className="flex-row gap-3">
          <Avatar nome={c.autor?.nome ?? '?'} foto={c.autor?.foto} tamanho={30} />
          <View className="flex-1" style={{ backgroundColor: cores.superficie, borderRadius: raios.md, padding: 10, gap: 2 }}>
            <View className="flex-row items-center gap-2">
              <Texto variante="legenda" style={{ fontFamily: fontes.negrito }} className="flex-1" numberOfLines={1}>
                {c.autor?.nome ?? 'Alguém'}
              </Texto>
              <Texto variante="legenda" tom="fraco" style={{ fontSize: 11 }}>
                {tempoRelativo(c.criado_em)}
              </Texto>
              {c.pode_apagar ? (
                <Pressionavel
                  hitSlop={8}
                  accessibilityLabel="Apagar comentário"
                  onPress={() =>
                    Alert.alert('Apagar comentário', 'Apagar este comentário?', [
                      { text: 'Cancelar', style: 'cancel' },
                      { text: 'Apagar', style: 'destructive', onPress: () => apagar.mutate(c.id) },
                    ])
                  }>
                  <Icone nome="trash-outline" tamanho={14} cor={cores.texto3} />
                </Pressionavel>
              ) : null}
            </View>
            <Texto selectable>{c.texto}</Texto>
          </View>
        </View>
      ))}
      {lista.data && !lista.data.length ? <Texto tom="fraco">Ninguém comentou ainda.</Texto> : null}
      {comentar.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(comentar.error)}
        </Texto>
      ) : null}
      <View className="flex-row items-end gap-2">
        <TextInput
          value={texto}
          onChangeText={setTexto}
          placeholder="Escreva um comentário…"
          placeholderTextColor={cores.texto3}
          multiline
          selectionColor={marca[500]}
          accessibilityLabel="Comentário"
          style={{ flex: 1, maxHeight: 120, minHeight: 44, borderRadius: 22, paddingHorizontal: 16, paddingTop: 12, paddingBottom: 12, backgroundColor: cores.superficie2, color: cores.texto, fontFamily: fontes.media, fontSize: 15, ...(Platform.OS === 'web' ? { outlineWidth: 0 } : null) }}
        />
        <Pressionavel
          onPress={() => pronto && comentar.mutate(texto.trim(), { onSuccess: () => setTexto('') })}
          disabled={!pronto}
          escala={0.88}
          accessibilityLabel="Enviar comentário"
          style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: pronto ? marca[500] : cores.superficie3, alignItems: 'center', justifyContent: 'center' }}>
          <Icone nome={comentar.isPending ? 'hourglass-outline' : 'send'} tamanho={19} cor={pronto ? '#fff' : cores.texto3} />
        </Pressionavel>
      </View>
    </View>
  );
}
