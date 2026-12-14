import { type Href, router, useLocalSearchParams } from 'expo-router';

import { TelaModulo } from '@/components/modulos/comum';
import { ResultadoAnalise } from '@/components/modulos/orcamentos_compras/pecas';
import { Botao, Cartao, Texto } from '@/components/ui';
import { useAnalise } from '@/hooks/modulos/orcamentos_compras';

/** Uma análise de preço do histórico (/orcamentos-compras/analise-precos/<id>/). */
export default function FichaAnalise() {
  const { id: bruto } = useLocalSearchParams<{ id: string }>();
  const { data, isPending, error, refetch, isRefetching } = useAnalise(Number(bruto) || 0);
  const pedido = data?.pedido;
  return (
    <TelaModulo titulo="Análise de preço" subtitulo={`Análise #${bruto}`} carregando={isPending} erro={error} aoAtualizar={() => void refetch()} atualizando={isRefetching} esqueleto="detalhe">
      {data ? (
        <>
          {pedido ? <Botao titulo={`Orçamento #${pedido.id} — ${pedido.titulo}`} icone="cart-outline" variante="secundario" tamanho="sm" onPress={() => router.push(`/modulo/orcamentos_compras/${pedido.id}` as Href)} /> : null}
          {data.detalhes ? (
            <Cartao style={{ padding: 14, gap: 4 }}>
              <Texto variante="legenda" tom="fraco">
                Detalhes informados
              </Texto>
              <Texto>{data.detalhes}</Texto>
            </Cartao>
          ) : null}
          <ResultadoAnalise a={data} />
        </>
      ) : null}
    </TelaModulo>
  );
}
