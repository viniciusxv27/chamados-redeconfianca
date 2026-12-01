/**
 * Ordens inconsistentes da Esteira (o bloco da lista do /fibras/ da web: as 200 mais recentes) — ORDEM com
 * status que o portal não sabe ler, quantas vezes apareceu e quando.
 */
import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Campo, Cartao, EstadoVazio, Texto } from '@/components/ui';
import { useInconsistencias } from '@/hooks/modulos/fibras';
import { dataHora } from '@/utils/formatar';

export default function Inconsistencias() {
  const q = useInconsistencias();
  const [busca, setBusca] = useState('');
  const termo = busca.trim().toLowerCase();
  const itens = (q.data ?? []).filter((i) => !termo || `${i.ordem} ${i.status}`.toLowerCase().includes(termo));
  return (
    <TelaModulo
      titulo="Ordens inconsistentes"
      subtitulo="Esteira Vivo"
      carregando={q.isPending}
      erro={q.isError && !q.data ? q.error : undefined}
      aoAtualizar={() => void q.refetch()}
      atualizando={q.isRefetching}>
      <Campo icone="search-outline" placeholder="Buscar ORDEM ou status" value={busca} onChangeText={setBusca} />
      <View className="gap-3">
        {itens.length ? (
          itens.map((i) => (
            <Cartao key={i.id} style={{ padding: 12, gap: 4 }}>
              <Texto variante="corpoForte" selectable>
                {`ORDEM ${i.ordem}`}
              </Texto>
              <Texto variante="legenda" tom="suave">
                {i.status || 'sem status'}
              </Texto>
              <Texto variante="legenda" tom="fraco">
                {`${i.vezes} vez(es) · última ${dataHora(i.ultima)}`}
              </Texto>
            </Cartao>
          ))
        ) : (
          <EstadoVazio icone="checkmark-done-outline" titulo="Nenhuma ordem inconsistente" />
        )}
      </View>
    </TelaModulo>
  );
}
