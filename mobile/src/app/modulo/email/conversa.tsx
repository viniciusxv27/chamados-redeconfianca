import { type Href, router, useLocalSearchParams } from 'expo-router';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { dataLonga, nomeDe } from '@/components/modulos/email/pecas';
import { EstadoVazio, Icone, Pressionavel, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useConversa, useVigiarReconexao } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import { comAlfa } from '@/utils/formatar';

/** A linha do tempo da conversa (webmail cliente.conversa): o que chegou e o que a pessoa respondeu. */
export default function ConversaEmail() {
  const params = useLocalSearchParams<{ uid: string; pasta?: string }>();
  const uid = Number(params.uid) || 0;
  const pasta = params.pasta || 'INBOX';
  const cores = useCores();
  const consulta = useConversa(pasta, uid);
  useVigiarReconexao(consulta.error);
  const itens = consulta.data ?? [];

  return (
    <TelaModulo
      titulo="Conversa"
      subtitulo={itens.length ? `${itens.length} ${itens.length === 1 ? 'mensagem' : 'mensagens'}` : undefined}
      carregando={consulta.isPending}
      erro={consulta.error}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}>
      {!itens.length ? (
        <EstadoVazio icone="git-commit-outline" titulo="Só esta mensagem" texto="Não achamos outras mensagens desta conversa." />
      ) : (
        <View style={{ gap: 0 }}>
          {itens.map((m, i) => {
            const cor = m.enviada ? '#10B981' : marca[500];
            return (
              <View key={`${m.pasta}-${m.uid}`} style={{ flexDirection: 'row', gap: 12 }}>
                <View style={{ alignItems: 'center', width: 22 }}>
                  <View style={{ width: 2, height: 14, backgroundColor: i ? cores.borda : 'transparent' }} />
                  <View style={{ width: 22, height: 22, borderRadius: 11, backgroundColor: comAlfa(cor, 0.15), alignItems: 'center', justifyContent: 'center' }}>
                    <Icone nome={m.enviada ? 'arrow-redo' : 'mail'} tamanho={12} cor={cor} />
                  </View>
                  <View style={{ width: 2, flex: 1, backgroundColor: i < itens.length - 1 ? cores.borda : 'transparent' }} />
                </View>
                <Pressionavel
                  disabled={m.atual}
                  onPress={() => router.push({ pathname: '/modulo/email/[uid]' as Href as never, params: { uid: String(m.uid), pasta: m.pasta } })}
                  style={{
                    flex: 1,
                    marginVertical: 6,
                    padding: 14,
                    gap: 4,
                    borderRadius: 14,
                    backgroundColor: m.atual ? comAlfa(marca[500], 0.08) : cores.superficie,
                    borderWidth: 1,
                    borderColor: m.atual ? marca[500] : cores.borda,
                  }}>
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                    <Texto variante="corpoForte" numberOfLines={1} className="flex-1">
                      {m.enviada ? `Você → ${m.para.map((p) => p.nome || p.email).join(', ')}` : nomeDe(m.de)}
                    </Texto>
                    {m.anexo ? <Icone nome="attach" tamanho={15} cor={cores.texto3} /> : null}
                  </View>
                  <Texto variante="legenda" tom="fraco">
                    {dataLonga(m.data)}
                    {m.atual ? ' · aberta' : ''}
                  </Texto>
                  {m.previa ? (
                    <Texto variante="legenda" tom="suave" numberOfLines={3}>
                      {m.previa}
                    </Texto>
                  ) : null}
                </Pressionavel>
              </View>
            );
          })}
        </View>
      )}
    </TelaModulo>
  );
}
