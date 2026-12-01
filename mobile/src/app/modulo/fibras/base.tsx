/**
 * Bases da Validação (a "prévia" de cada base na /fibras/validacao/ da web: as 200 primeiras linhas tratadas):
 * Base de Vendas (Vivo GO), Esteira de Vendas Vivo e Dados Lojas. A planilha inteira sai no "Baixar".
 */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { ScrollView } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { exportar, Tabela } from '@/components/modulos/fibras/pecas';
import { Botao, Cartao, Segmentado, Texto } from '@/components/ui';
import { useBaseValidacao } from '@/hooks/modulos/fibras';
import { numero } from '@/utils/dinheiro';

type Tipo = 'go' | 'an' | 'lj';
const NOMES: Record<Tipo, string> = { go: 'Base de Vendas', an: 'Esteira Vivo', lj: 'Dados Lojas' };

export default function BaseValidacao() {
  const params = useLocalSearchParams<{ tipo?: string }>();
  const [tipo, setTipo] = useState<Tipo>(params.tipo === 'an' || params.tipo === 'lj' ? params.tipo : 'go');
  const base = useBaseValidacao(tipo);
  const b = base.data;
  return (
    <TelaModulo
      titulo={NOMES[tipo]}
      subtitulo="Base tratada (prévia)"
      carregando={base.isPending}
      erro={base.isError && !b ? base.error : undefined}
      aoAtualizar={() => void base.refetch()}
      atualizando={base.isRefetching}>
      <Segmentado opcoes={(['go', 'an', 'lj'] as Tipo[]).map((v) => ({ valor: v, rotulo: NOMES[v] }))} valor={tipo} aoMudar={setTipo} />
      {b ? (
        <>
          <Texto variante="legenda" tom="suave">
            {`${numero(b.linhas.length)} primeira(s) linha(s) · ${b.colunas.length} coluna(s). Role para o lado para ver todas.`}
          </Texto>
          <Cartao style={{ padding: 12 }}>
            <ScrollView horizontal>
              <Tabela colunas={b.colunas} linhas={b.linhas} max={200} />
            </ScrollView>
          </Cartao>
          <Botao titulo="Baixar a planilha inteira" icone="download-outline" variante="secundario" onPress={() => void exportar({ tipo: 'validacao', o: tipo }, NOMES[tipo])} />
        </>
      ) : null}
    </TelaModulo>
  );
}
