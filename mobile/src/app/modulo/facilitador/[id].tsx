import { useLocalSearchParams } from 'expo-router';
import * as Clipboard from 'expo-clipboard';
import * as Haptics from 'expo-haptics';
import { useState } from 'react';
import { Platform, Share, View } from 'react-native';

import { LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { COR_FACILITADOR, IconeRecurso, legendaDoRecurso, useAbrir } from '@/components/modulos/facilitador/pecas';
import { BotaoIcone, Botao, Cartao, Icone, Pressionavel, Selo, Texto } from '@/components/ui';
import { Web } from '@/components/ui/web';
import { estado } from '@/constants/theme';
import { useRecurso } from '@/hooks/modulos/facilitador';
import { tempoRelativo } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/** Um item do Facilitador: a explicação e o botão de abrir (link, página ou arquivo). */
export default function DetalheRecurso() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const recursoId = Number(id) || 0;
  const { data: r, isPending, error, refetch, isRefetching } = useRecurso(recursoId);
  const { executar, abrindo, qual } = useAbrir();
  const abrindoArquivo = abrindo && qual?.como === 'arquivo';
  const abrindoPrincipal = abrindo && !qual?.como;

  return (
    <TelaModulo
      titulo={r?.titulo ?? 'Facilitador'}
      subtitulo={r?.categoria ?? 'Facilitador'}
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}
      esqueleto="detalhe"
      direita={
        r?.tipo === 'link' && r.url ? (
          <BotaoIcone icone="share-outline" rotulo="Compartilhar link" onPress={() => void Share.share({ message: r.url ?? '' })} />
        ) : undefined
      }>
      {r ? (
        <>
          <Cartao style={{ padding: 18, gap: 16 }}>
            <View className="flex-row items-center gap-4">
              <IconeRecurso recurso={r} tamanho={56} />
              <View className="flex-1 gap-1">
                <Texto variante="corpoForte" numberOfLines={2}>
                  {r.tipo === 'link' ? 'Link' : r.pagina ? 'Página' : (r.nome_arquivo ?? 'Arquivo')}
                </Texto>
                <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                  {legendaDoRecurso(r)}
                </Texto>
              </View>
            </View>
            {r.oculto ? <Selo texto="Oculto: só quem gerencia vê" cor={estado.alerta} /> : null}
            <Botao
              titulo={r.tipo === 'link' ? 'Abrir link' : r.pagina ? 'Abrir página' : 'Abrir arquivo'}
              icone={r.tipo === 'link' ? 'open-outline' : r.pagina ? 'globe-outline' : 'document-outline'}
              tamanho="lg"
              carregando={abrindoPrincipal}
              onPress={() => executar(r.id)}
              style={{ backgroundColor: COR_FACILITADOR, boxShadow: '0px 10px 24px rgba(20,184,166,0.3)' }}
            />
            {r.pagina ? <Botao titulo="Baixar o arquivo" icone="download-outline" variante="secundario" carregando={abrindoArquivo} onPress={() => executar(r.id, 'arquivo')} /> : null}
          </Cartao>

          {r.pagina ? <LinkDaPagina link={r.link_pagina ?? null} ativo={!!r.link_pagina_ativo} /> : null}

          {r.descricao ? (
            <Cartao style={{ padding: 18, gap: 8 }}>
              <Texto variante="rotulo" tom="fraco">
                Como usar
              </Texto>
              <Texto selectable>{r.descricao}</Texto>
            </Cartao>
          ) : null}

          <Cartao style={{ paddingHorizontal: 18, paddingVertical: 8 }}>
            {r.tipo === 'link' && r.dominio ? <LinhaValor rotulo="Site" valor={r.dominio} /> : null}
            {r.categoria ? <LinhaValor rotulo="Categoria" valor={r.categoria} /> : null}
            {r.atualizado_em ? <LinhaValor rotulo="Atualizado" valor={tempoRelativo(r.atualizado_em)} /> : null}
            {r.acessos != null ? <LinhaValor rotulo={r.tipo === 'link' ? 'Cliques' : 'Downloads'} valor={String(r.acessos)} /> : null}
          </Cartao>

          <Botao titulo="Ver no portal" icone="desktop-outline" variante="fantasma" onPress={() => void abrirNoPortal(r.caminho_web)} />
        </>
      ) : null}
    </TelaModulo>
  );
}

/**
 * "Link da página" (como no detalhe da web): o endereço final do site gerado pelo arquivo HTML, com
 * copiar e compartilhar, e a prévia da página logo abaixo. Só funciona com o item visível para todos.
 */
function LinkDaPagina({ link, ativo }: { link: string | null; ativo: boolean }) {
  const [copiado, setCopiado] = useState(false);
  if (!link || !ativo) {
    return (
      <Cartao style={{ padding: 16, gap: 6, backgroundColor: 'rgba(20,184,166,0.08)' }}>
        <Texto variante="rotulo" style={{ color: '#115E59' }}>
          Link da página
        </Texto>
        <Texto variante="legenda" style={{ color: '#134E4A' }}>
          O link funciona quando o item estiver visível para todos.
        </Texto>
      </Cartao>
    );
  }
  async function copiar() {
    await Clipboard.setStringAsync(link ?? '');
    if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2000);
  }
  return (
    <>
      <Cartao style={{ padding: 16, gap: 10, backgroundColor: 'rgba(20,184,166,0.08)' }}>
        <View className="flex-row items-center gap-2">
          <Icone nome="link" tamanho={16} cor="#0F766E" />
          <Texto variante="rotulo" style={{ color: '#115E59' }}>
            Link da página
          </Texto>
        </View>
        <Pressionavel onPress={() => void copiar()} escala={0.99} accessibilityLabel="Copiar o link da página">
          <Texto selectable style={{ color: '#134E4A', fontSize: 14 }}>
            {link}
          </Texto>
        </Pressionavel>
        <Texto variante="legenda" style={{ color: '#0F766E', fontSize: 12 }}>
          Abre sem login, para quem tiver o link, enquanto o item estiver visível. Trocar o arquivo por outro HTML mantém o link.
        </Texto>
        <View className="flex-row gap-2">
          <Botao
            titulo={copiado ? 'Copiado!' : 'Copiar link'}
            icone={copiado ? 'checkmark' : 'copy-outline'}
            variante="secundario"
            onPress={() => void copiar()}
            style={{ flex: 1 }}
          />
          <Botao titulo="Compartilhar" icone="share-social-outline" variante="secundario" onPress={() => void Share.share({ message: link ?? '' })} style={{ flex: 1 }} />
        </View>
      </Cartao>
      <Cartao style={{ padding: 0, gap: 0 }}>
        <Texto variante="rotulo" tom="fraco" style={{ paddingHorizontal: 16, paddingTop: 14, paddingBottom: 10 }}>
          Prévia
        </Texto>
        {/* Sem borderRadius/overflow:hidden em volta da WebView (no Android esse recorte derruba o app). */}
        <View style={{ height: 420, borderTopWidth: 1, borderColor: 'rgba(0,0,0,0.08)', backgroundColor: '#FFFFFF' }}>
          <Web source={{ uri: link }} style={{ flex: 1, backgroundColor: '#FFFFFF' }} javaScriptEnabled domStorageEnabled setSupportMultipleWindows={false} nestedScrollEnabled />
        </View>
      </Cartao>
    </>
  );
}
