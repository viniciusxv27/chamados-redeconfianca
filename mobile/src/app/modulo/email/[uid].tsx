import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { abrirArquivo } from '@/components/modulos/comum';
import { dataLonga, DocumentoEmail, EscolherPasta, irParaEscrever, LinhaEnderecos, nomeDe } from '@/components/modulos/email/pecas';
import { Avatar, BarraDetalhe, BotaoIcone, EsqueletoDetalhe, EstadoErro, Icone, type NomeIcone, Pressionavel, Tela, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useAcao, useMensagem, usePastas, useVigiarReconexao } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { Acao, Pasta } from '@/services/modulos/email';
import { comAlfa, tamanhoArquivo } from '@/utils/formatar';

/** Ler a mensagem: cabeçalho, anexos (abrem dentro do app), corpo seguro e as ações da web. */
export default function LerEmail() {
  const params = useLocalSearchParams<{ uid: string; pasta?: string }>();
  const uid = Number(params.uid) || 0;
  const pasta = params.pasta || 'INBOX';
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const [imagens, setImagens] = useState(false);
  const [detalhes, setDetalhes] = useState(false);
  const [mover, setMover] = useState(false);
  const consulta = useMensagem(pasta, uid, imagens);
  const pastas = usePastas(true);
  const acao = useAcao();
  useVigiarReconexao(consulta.error ?? acao.error);
  const m = consulta.data;
  const papel = pastas.data?.find((p) => p.id === pasta)?.papel ?? (pasta === 'INBOX' ? 'entrada' : '');

  function executar(qual: Acao, destino?: Pasta, sair = true) {
    const fazer = () =>
      acao.mutate(
        { pasta, uids: [uid], acao: qual, destino: destino?.id },
        {
          onSuccess: () => {
            if (sair && router.canGoBack()) router.back();
          },
          onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
        },
      );
    if (qual === 'lixeira' && papel === 'lixeira') {
      Alert.alert('Excluir para sempre?', 'Na Lixeira, excluir apaga a mensagem do servidor. Não dá para desfazer.', [
        { text: 'Cancelar', style: 'cancel' },
        { text: 'Excluir', style: 'destructive', onPress: fazer },
      ]);
      return;
    }
    fazer();
  }

  return (
    <Tela>
      <BarraDetalhe
        direita={
          m ? (
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <BotaoIcone
                icone={m.sinalizada ? 'star' : 'star-outline'}
                cor={m.sinalizada ? '#F59E0B' : undefined}
                rotulo={m.sinalizada ? 'Tirar de Importante' : 'Marcar como Importante'}
                onPress={() => executar(m.sinalizada ? 'tirar_sinal' : 'sinalizar', undefined, false)}
              />
              <BotaoIcone icone="trash-outline" rotulo="Excluir" onPress={() => executar('lixeira')} />
            </View>
          ) : undefined
        }
      />
      {consulta.isPending ? (
        <View className="px-5">
          <EsqueletoDetalhe />
        </View>
      ) : consulta.isError || !m ? (
        <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
      ) : (
        <View style={{ flex: 1 }}>
          <ScrollView style={{ flexGrow: 0, maxHeight: '55%' }} contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 10, gap: 12 }}>
            <Texto variante="titulo2" selectable>
              {m.assunto || '(sem assunto)'}
            </Texto>
            <Pressionavel onPress={() => setDetalhes((d) => !d)} escala={0.99} style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }} accessibilityLabel="Ver detalhes do cabeçalho">
              <Avatar nome={nomeDe(m.de)} tamanho={42} />
              <View style={{ flex: 1 }}>
                <Texto variante="corpoForte" numberOfLines={1}>
                  {nomeDe(m.de)}
                </Texto>
                <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                  {m.de?.email ?? ''} · {dataLonga(m.data)}
                </Texto>
              </View>
              <Icone nome={detalhes ? 'chevron-up' : 'chevron-down'} tamanho={18} cor={cores.texto3} />
            </Pressionavel>
            {detalhes ? (
              <View style={{ gap: 4 }}>
                <LinhaEnderecos rotulo="De" lista={m.de ? [m.de] : []} />
                <LinhaEnderecos rotulo="Para" lista={m.para ?? []} />
                <LinhaEnderecos rotulo="Cc" lista={m.cc ?? []} />
                <Pressionavel onPress={() => void abrirArquivo(m.original, `mensagem-${m.uid}.eml`)} style={{ alignSelf: 'flex-start', paddingVertical: 4 }}>
                  <Texto variante="legenda" tom="marca">
                    Ver o original (.eml)
                  </Texto>
                </Pressionavel>
              </View>
            ) : null}

            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
              <BotaoAcao icone="arrow-undo-outline" rotulo="Responder" onPress={() => irParaEscrever({ modo: 'responder', pasta, uid })} />
              <BotaoAcao icone="arrow-undo-circle-outline" rotulo="Responder a todos" onPress={() => irParaEscrever({ modo: 'responder_todos', pasta, uid })} />
              <BotaoAcao icone="arrow-redo-outline" rotulo="Encaminhar" onPress={() => irParaEscrever({ modo: 'encaminhar', pasta, uid })} />
              <BotaoAcao icone="git-commit-outline" rotulo="Conversa" onPress={() => router.push({ pathname: '/modulo/email/conversa' as Href as never, params: { pasta, uid: String(uid) } })} />
              <BotaoAcao icone="mail-unread-outline" rotulo="Não lida" onPress={() => executar('nao_lida')} />
              <BotaoAcao icone="folder-open-outline" rotulo="Mover" onPress={() => setMover(true)} />
              {m.de?.email ? (
                <BotaoAcao
                  icone="funnel-outline"
                  rotulo="Sempre mover deste remetente"
                  onPress={() => router.push({ pathname: '/modulo/email/regras' as Href as never, params: { remetente: m.de.email } })}
                />
              ) : null}
              {papel === 'lixeira' || papel === 'spam' ? (
                <BotaoAcao icone="arrow-undo-outline" rotulo="Restaurar" onPress={() => executar('restaurar')} />
              ) : (
                <>
                  {papel !== 'arquivo' ? <BotaoAcao icone="archive-outline" rotulo="Arquivar" onPress={() => executar('arquivo')} /> : null}
                  <BotaoAcao icone="warning-outline" rotulo="Spam" onPress={() => executar('spam')} />
                </>
              )}
            </ScrollView>

            {m.anexos?.length ? (
              <View style={{ gap: 8 }}>
                <Texto variante="rotulo" tom="fraco">
                  {m.anexos.length === 1 ? '1 anexo' : `${m.anexos.length} anexos`}
                </Texto>
                {m.anexos.map((a) => (
                  <Pressionavel
                    key={a.secao}
                    onPress={() => void abrirArquivo(a.link, a.nome)}
                    accessibilityLabel={`Abrir anexo ${a.nome}`}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 12, padding: 12, borderRadius: 12, backgroundColor: cores.superficie, borderWidth: 1, borderColor: cores.borda }}>
                    <View style={{ width: 36, height: 36, borderRadius: 10, backgroundColor: comAlfa(marca[500], 0.12), alignItems: 'center', justifyContent: 'center' }}>
                      <Icone nome={iconeDoAnexo(a.mime)} tamanho={18} cor={marca[500]} />
                    </View>
                    <View style={{ flex: 1 }}>
                      <Texto variante="legenda" numberOfLines={1}>
                        {a.nome}
                      </Texto>
                      <Texto variante="legenda" tom="fraco" style={{ fontSize: 11 }}>
                        {tamanhoArquivo(a.tamanho)}
                      </Texto>
                    </View>
                    <Icone nome="open-outline" tamanho={18} cor={cores.texto3} />
                  </Pressionavel>
                ))}
              </View>
            ) : null}

            {m.imagens_bloqueadas ? (
              <Pressionavel
                onPress={() => setImagens(true)}
                style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 12, borderRadius: 12, backgroundColor: comAlfa('#F59E0B', 0.12) }}
                accessibilityLabel="Mostrar imagens">
                <Icone nome="image-outline" tamanho={18} cor="#B45309" />
                <Texto variante="legenda" className="flex-1" style={{ color: '#92400E' }}>
                  As imagens de fora foram bloqueadas (podem avisar ao remetente que você abriu). Toque para mostrar.
                </Texto>
              </Pressionavel>
            ) : null}
          </ScrollView>
          {/* Sem borderRadius + overflow:hidden em volta da WebView: no Android esse recorte derruba o app
              (falha nativa conhecida do WebView com corte arredondado). Só a borda reta. */}
          <View style={{ flex: 1, marginHorizontal: 12, marginBottom: Math.max(insets.bottom, 12), borderWidth: 1, borderColor: cores.borda }}>
            <DocumentoEmail key={imagens ? 'com-imagens' : 'sem-imagens'} html={m.documento || '<p></p>'} />
          </View>
        </View>
      )}
      <EscolherPasta
        visivel={mover}
        titulo="Mover para"
        pastas={pastas.data ?? []}
        atual={pasta}
        aoFechar={() => setMover(false)}
        aoEscolher={(p) => {
          setMover(false);
          executar('mover', p);
        }}
      />
    </Tela>
  );
}

function iconeDoAnexo(mime: string): NomeIcone {
  if (mime.startsWith('image/')) return 'image-outline';
  if (mime === 'application/pdf') return 'document-text-outline';
  if (/sheet|excel|csv/.test(mime)) return 'grid-outline';
  if (/zip|compressed|rar/.test(mime)) return 'archive-outline';
  return 'document-outline';
}

function BotaoAcao({ icone, rotulo, onPress }: { icone: NomeIcone; rotulo: string; onPress: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={onPress}
      vibrar
      accessibilityLabel={rotulo}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 6, height: 38, paddingHorizontal: 14, borderRadius: 19, backgroundColor: cores.superficie, borderWidth: 1, borderColor: cores.borda }}>
      <Icone nome={icone} tamanho={17} cor={marca[500]} />
      <Texto variante="legenda">{rotulo}</Texto>
    </Pressionavel>
  );
}
