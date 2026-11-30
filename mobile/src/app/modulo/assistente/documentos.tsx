/** Documentos que o assistente criou para a pessoa (/assistente/documentos/): os 200 mais recentes. */
import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Cartao, Entrada, EstadoVazio, Icone, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useDocumentosAssistente } from '@/hooks/modulos/assistente';
import { useCores } from '@/providers/tema';
import { comAlfa, dataHora } from '@/utils/formatar';

export default function DocumentosAssistente() {
  const cores = useCores();
  const { data, isPending, error, refetch, isRefetching } = useDocumentosAssistente();
  return (
    <TelaModulo titulo="Documentos" subtitulo="Criados pelo assistente para você" carregando={isPending} erro={data ? undefined : error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data?.length ? (
        data.map((d, i) => (
          <Entrada key={d.id} indice={i < 8 ? i : 0}>
            <Cartao
              onPress={() => router.push({ pathname: '/modulo/assistente/documento/[id]', params: { id: String(d.id) } } as unknown as Href)}
              acessibilidade={d.titulo}
              style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: comAlfa(marca[500], 0.12), alignItems: 'center', justifyContent: 'center' }}>
                <Icone nome="document-text-outline" tamanho={19} cor={marca[500]} />
              </View>
              <View className="flex-1">
                <Texto variante="corpoForte" numberOfLines={2}>
                  {d.titulo}
                </Texto>
                <Texto variante="legenda" tom="fraco">
                  {dataHora(d.atualizado_em)}
                  {d.versao > 1 ? ` · versão ${d.versao}` : ''}
                  {d.tabelas ? ` · ${d.tabelas} tabela(s)` : ''}
                </Texto>
              </View>
              <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
            </Cartao>
          </Entrada>
        ))
      ) : data ? (
        <EstadoVazio icone="document-text-outline" titulo="Nenhum documento ainda" texto="Peça ao assistente um relatório, uma análise ou uma ata: ele aparece aqui." />
      ) : null}
    </TelaModulo>
  );
}
