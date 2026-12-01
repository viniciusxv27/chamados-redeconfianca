import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { CartaoContestacao } from '@/components/modulos/contestacao/pecas';
import { Chip, EstadoVazio, Texto } from '@/components/ui';
import { useMinhas } from '@/hooks/modulos/contestacao';

/** Minhas contestações (my_contestations): o CN vê as das vendas dele; o gerente, as da loja (até 100). */
export default function Minhas() {
  const [status, setStatus] = useState('');
  const consulta = useMinhas(status);
  const d = consulta.data;
  return (
    <TelaModulo
      titulo={d?.so_cn ? 'Das minhas vendas' : 'Contestações'}
      subtitulo="Contestação"
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}>
      {d ? (
        <>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20 }}>
            {d.filtros.map((f) => (
              <Chip key={f.valor || 'todas'} rotulo={f.rotulo} ativo={status === f.valor} onPress={() => setStatus(f.valor)} />
            ))}
          </ScrollView>
          {d.so_cn ? (
            <Texto variante="legenda" tom="suave">
              Quem envia e responde ao parecer do gestor é o gerente da loja; aqui você acompanha.
            </Texto>
          ) : null}
          <View style={{ gap: 12 }}>
            {d.resultados.map((c) => (
              <CartaoContestacao key={c.id} c={c} onPress={() => router.push(`/modulo/contestacao/contestacao/${c.id}` as Href)} />
            ))}
          </View>
          {!d.resultados.length ? <EstadoVazio icone="document-text-outline" titulo="Nenhuma contestação" texto="Nada com essa situação." /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
