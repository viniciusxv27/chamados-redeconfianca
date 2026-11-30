/**
 * Um documento do assistente (/assistente/documentos/<id>/): o texto formatado, as tabelas e os
 * arquivos Word, Excel e Markdown (gerados na hora, abertos dentro do app pelo link assinado).
 */
import { router, useLocalSearchParams } from 'expo-router';
import { Alert, ScrollView, View } from 'react-native';

import { TelaModulo, abrirArquivo } from '@/components/modulos/comum';
import { Botao, BotaoIcone, Cartao, Texto } from '@/components/ui';
import { TextoFormatado } from '@/components/ui/texto-formatado';
import { estado } from '@/constants/theme';
import { useDocumentoAssistente, useExcluirDocumento } from '@/hooks/modulos/assistente';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { dataHora } from '@/utils/formatar';

const ICONES = { docx: 'document-outline', xlsx: 'grid-outline', md: 'code-slash-outline' } as const;

export default function DocumentoAssistente() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const cores = useCores();
  const { data, isPending, error, refetch, isRefetching } = useDocumentoAssistente(Number(id));
  const excluir = useExcluirDocumento();

  function confirmarExcluir() {
    Alert.alert('Excluir o documento?', data?.titulo, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Excluir', style: 'destructive', onPress: () => excluir.mutate(Number(id), { onSuccess: () => router.back(), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <TelaModulo
      titulo={data?.titulo ?? 'Documento'}
      subtitulo={data ? `${dataHora(data.atualizado_em)}${data.versao > 1 ? ` · versão ${data.versao}` : ''}` : undefined}
      esqueleto="detalhe"
      carregando={isPending}
      erro={data ? undefined : error}
      aoAtualizar={refetch}
      atualizando={isRefetching}
      direita={data ? <BotaoIcone icone="trash-outline" rotulo="Excluir documento" cor={estado.perigo} onPress={confirmarExcluir} /> : undefined}>
      {data ? (
        <>
          <View className="flex-row gap-2">
            {data.arquivos.map((a) => (
              <Botao key={a.formato} titulo={a.rotulo} variante="secundario" tamanho="sm" icone={ICONES[a.formato]} larguraTotal={false} style={{ flex: 1 }} onPress={() => void abrirArquivo(a.url, `${data.titulo}.${a.formato}`)} />
            ))}
          </View>
          {data.conteudo ? (
            <Cartao style={{ padding: 16 }}>
              <TextoFormatado texto={data.conteudo} selectable />
            </Cartao>
          ) : null}
          {data.tabelas_dados.map((t, i) => (
            <Cartao key={i} style={{ padding: 14, gap: 8 }}>
              {t.titulo ? <Texto variante="corpoForte">{t.titulo}</Texto> : null}
              <ScrollView horizontal showsHorizontalScrollIndicator>
                <View>
                  <View className="flex-row" style={{ borderBottomWidth: 1, borderBottomColor: cores.borda }}>
                    {t.colunas.map((c, j) => (
                      <Texto key={j} variante="legenda" style={{ width: 140, padding: 6, fontWeight: '600' }}>
                        {c}
                      </Texto>
                    ))}
                  </View>
                  {t.linhas.map((linha, k) => (
                    <View key={k} className="flex-row" style={{ borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
                      {linha.map((celula, j) => (
                        <Texto key={j} variante="legenda" tom="suave" style={{ width: 140, padding: 6 }}>
                          {celula}
                        </Texto>
                      ))}
                    </View>
                  ))}
                </View>
              </ScrollView>
            </Cartao>
          ))}
        </>
      ) : null}
    </TelaModulo>
  );
}
