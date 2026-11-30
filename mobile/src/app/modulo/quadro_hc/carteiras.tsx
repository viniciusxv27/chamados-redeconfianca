/** Carteiras do Quadro de HC (a aba Carteiras da web): grupos de lojas de cada coordenação. */
import { RefreshControl, ScrollView, View } from 'react-native';

import { abrirCarteira } from '@/components/modulos/quadro_hc/navegar';
import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Cartao, EsqueletoLista, EstadoErro, EstadoVazio, Icone, Tela, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useCarteirasHC } from '@/hooks/modulos/quadro_hc';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';

export default function CarteirasHC() {
  const cores = useCores();
  const { data, isPending, isError, error, refetch, isRefetching } = useCarteirasHC();
  const semCarteira = data ? data.lojas.filter((l) => !l.carteira) : [];
  return (
    <Tela>
      <BarraDetalhe direita={data?.pode_gerenciar ? <BotaoIcone icone="add" rotulo="Nova carteira" onPress={() => abrirCarteira('nova')} /> : undefined} />
      <ScrollView
        contentContainerStyle={{ paddingBottom: 40 }}
        refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={() => void refetch()} tintColor={marca[500]} colors={[marca[500]]} />}>
        <CabecalhoGrande titulo="Carteiras" subtitulo="Lojas de cada coordenação" />
        <View className="gap-3 px-5">
          {isPending ? (
            <EsqueletoLista quantos={4} />
          ) : isError || !data ? (
            <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
          ) : (
            <>
              {data.pode_gerenciar ? <Botao titulo="Nova carteira" icone="add" variante="secundario" onPress={() => abrirCarteira('nova')} /> : null}
              {data.carteiras.length ? (
                data.carteiras.map((c) => (
                  <Cartao key={c.id} onPress={data.pode_gerenciar ? () => abrirCarteira(c.id) : undefined} acessibilidade={`Carteira ${c.nome}`} style={{ padding: 16, gap: 6 }}>
                    <View className="flex-row items-center gap-2">
                      <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                        {c.nome}
                      </Texto>
                      {data.pode_gerenciar ? <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} /> : null}
                    </View>
                    <Texto variante="legenda" tom="suave">
                      {[c.coordenacao ? `Coordenação ${c.coordenacao}` : 'Sem coordenação', `${c.lojas.length} loja(s)`, `ordem ${c.ordem}`].join(' · ')}
                    </Texto>
                    {c.lojas.length ? (
                      <Texto variante="legenda" tom="fraco">
                        {c.lojas.map((l) => l.nome).join(' · ')}
                      </Texto>
                    ) : null}
                  </Cartao>
                ))
              ) : (
                <EstadoVazio icone="briefcase-outline" titulo="Nenhuma carteira" />
              )}
              {semCarteira.length ? (
                <Texto variante="legenda" tom="fraco">
                  {semCarteira.length} setor(es) sem carteira.
                </Texto>
              ) : null}
            </>
          )}
        </View>
      </ScrollView>
    </Tela>
  );
}
