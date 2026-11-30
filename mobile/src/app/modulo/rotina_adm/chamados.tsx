import { useLocalSearchParams } from 'expo-router';
import { View } from 'react-native';

import { CartaoChamado } from '@/components/chamados/cartao-chamado';
import { TelaModulo } from '@/components/modulos/comum';
import { numero } from '@/components/modulos/rotina_adm/pecas';
import { Entrada, EstadoVazio, Texto } from '@/components/ui';
import { useCentral } from '@/hooks/modulos/rotina_adm';

/** Chamados em aberto abertos por quem é da loja (o "Ver detalhes" da central na web). */
export default function ChamadosDaLoja() {
  const { loja } = useLocalSearchParams<{ loja?: string }>();
  const { data: d, isPending, isError, error, refetch, isRefetching } = useCentral(numero(loja));
  const lista = d?.chamados ?? [];
  return (
    <TelaModulo
      titulo="Chamados da loja"
      subtitulo={d?.loja ? `${d.loja.nome} · ${d.chamados_total ?? 0} em aberto` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {d ? (
        lista.length ? (
          <View className="gap-3">
            {lista.map((c, i) => (
              <Entrada key={c.id} indice={i}>
                <CartaoChamado chamado={c} />
              </Entrada>
            ))}
            {(d.chamados_total ?? 0) > lista.length ? (
              <Texto variante="legenda" tom="fraco" className="text-center">
                Mostrando os {lista.length} mais recentes de {d.chamados_total}.
              </Texto>
            ) : null}
          </View>
        ) : (
          <EstadoVazio icone="checkmark-done-outline" titulo="Nenhum chamado em aberto" texto="Quem é da loja não tem chamado esperando solução." />
        )
      ) : null}
    </TelaModulo>
  );
}
