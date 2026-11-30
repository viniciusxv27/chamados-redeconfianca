import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { AZUL_FINANCEIRO, COR_PAGAR } from '@/components/modulos/financeiro/pecas';
import { Cartao, EstadoVazio, Icone, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useCaixa } from '@/hooks/modulos/financeiro';
import type { Caixa } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/** Caixa das lojas (/financeiro/caixa/): por loja, cartões a conferir, contas em aberto e o que saiu/entrou em 30 dias. */
export default function CaixaDasLojas() {
  const [loja, setLoja] = useState<number | undefined>(undefined);
  const { data, isPending, error, refetch, isRefetching } = useCaixa(loja);

  function abrir(b: Caixa['blocos'][number]) {
    if (b.chave === 'cartoes') return void abrirNoPortal(b.caminho_web ?? '/financeiro/cartoes/', 'Conciliação de cartões');
    if (b.chave === 'pagas' || b.chave === 'recebidas') return router.push(`/modulo/financeiro/baixas?tipo=${b.tipo}&loja=${data?.loja?.id ?? ''}` as Href);
    router.push(`/modulo/financeiro/titulos?tipo=${b.tipo}&loja=${data?.loja?.id ?? ''}` as Href);
  }

  return (
    <TelaModulo titulo="Caixa das lojas" subtitulo={data?.loja?.nome} carregando={isPending} erro={error} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          {data.lojas.length > 1 ? <Seletor rotulo="Loja" placeholder="Escolha a loja" itens={data.lojas} valor={data.loja?.id ?? null} aoEscolher={setLoja} /> : null}
          {!data.loja ? (
            <EstadoVazio icone="storefront-outline" titulo="Escolha a loja" texto="Veja as contas, as baixas e os cartões de uma loja." />
          ) : (
            <View className="gap-3">
              {data.blocos.map((b) => (
                <Cartao key={b.chave} onPress={() => abrir(b)} style={{ padding: 16, gap: 8 }}>
                  <View className="flex-row items-center gap-3">
                    <View style={{ width: 34, height: 34, borderRadius: 10, backgroundColor: comAlfa(b.alerta ? COR_PAGAR : AZUL_FINANCEIRO, 0.12), alignItems: 'center', justifyContent: 'center' }}>
                      <Icone nome={b.chave === 'cartoes' ? 'card-outline' : b.chave.startsWith('pag') ? 'arrow-up' : 'arrow-down'} tamanho={18} cor={b.alerta ? COR_PAGAR : AZUL_FINANCEIRO} />
                    </View>
                    <Texto variante="corpoForte" className="flex-1">
                      {b.titulo}
                    </Texto>
                    {b.valor != null ? <Texto variante="titulo3">{reais(b.valor)}</Texto> : null}
                  </View>
                  <Texto variante="legenda" tom={b.alerta ? 'perigo' : 'suave'}>
                    {[b.numero, b.detalhe].filter(Boolean).join(' · ')}
                  </Texto>
                </Cartao>
              ))}
            </View>
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
