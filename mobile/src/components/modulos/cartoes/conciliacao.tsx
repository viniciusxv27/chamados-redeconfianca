/** Relatório da conciliação de um cartão (fatura × gastos do portal), o mesmo de templates/cartoes/_conciliacao_tabela.html. */
import { useState } from 'react';
import { View } from 'react-native';

import { Chip, Cartao, Icone, Texto } from '@/components/ui';
import { useCores } from '@/providers/tema';
import type { Leitura, Relatorio, Situacao } from '@/services/modulos/cartoes';
import { reais } from '@/utils/dinheiro';

import { dataBR, SITUACOES } from './pecas';

export function NumerosDaLeitura({ leitura }: { leitura: Leitura }) {
  return (
    <View className="gap-1">
      <Linha rotulo="Lido na fatura" valor={reais(leitura.lido)} />
      {leitura.lido_internacional ? <Linha rotulo={`Internacional + IOF (${leitura.internacionais})`} valor={reais(leitura.lido_internacional)} /> : null}
      <Linha rotulo="Total declarado pela fatura" valor={leitura.declarado == null ? 'não encontrado' : reais(leitura.declarado)} />
      <Linha rotulo="Confere" valor={leitura.confere ? 'Sim' : leitura.diferenca == null ? '—' : `Não (diferença ${reais(leitura.diferenca)})`} />
    </View>
  );
}

function Linha({ rotulo, valor }: { rotulo: string; valor: string }) {
  return (
    <View className="flex-row items-center justify-between gap-3">
      <Texto variante="legenda" tom="suave" className="flex-1">
        {rotulo}
      </Texto>
      <Texto variante="legenda">{valor}</Texto>
    </View>
  );
}

export function ResumoRelatorio({ r }: { r: Relatorio }) {
  return (
    <Cartao style={{ padding: 16, gap: 8 }}>
      <View className="flex-row items-center justify-between">
        <Texto variante="corpoForte">Conciliado</Texto>
        <Texto variante="titulo3">{r.percentual_conciliado.toLocaleString('pt-BR')}%</Texto>
      </View>
      <Linha rotulo="Total da fatura" valor={reais(r.total_fatura)} />
      <Linha rotulo="Lançado no portal (janela)" valor={reais(r.total_extrato)} />
      <Linha rotulo="Conferido" valor={reais(r.total_conferido)} />
      <Linha rotulo="Só na fatura" valor={reais(r.total_so_na_fatura)} />
      <Linha rotulo="Só no portal" valor={reais(r.total_so_no_extrato)} />
      <View className="flex-row flex-wrap gap-2" style={{ marginTop: 4 }}>
        {(Object.keys(SITUACOES) as Situacao[]).map((s) => (
          <View key={s} className="flex-row items-center gap-1">
            <Icone nome={SITUACOES[s].icone} tamanho={14} cor={SITUACOES[s].cor} />
            <Texto variante="legenda" tom="suave">
              {SITUACOES[s].rotulo}: {r.contagem[s]}
            </Texto>
          </View>
        ))}
      </View>
    </Cartao>
  );
}

/** As linhas do relatório, com filtro por situação (as que pedem atenção primeiro). */
export function LinhasRelatorio({ r }: { r: Relatorio }) {
  const cores = useCores();
  const [filtro, setFiltro] = useState<Situacao | ''>('');
  const linhas = (r.linhas ?? []).filter((l) => !filtro || l.situacao === filtro);
  return (
    <View className="gap-3">
      <View className="flex-row flex-wrap gap-2">
        <Chip rotulo="Todas" ativo={!filtro} onPress={() => setFiltro('')} />
        {(Object.keys(SITUACOES) as Situacao[]).map((s) =>
          r.contagem[s] ? <Chip key={s} rotulo={`${SITUACOES[s].rotulo} (${r.contagem[s]})`} ativo={filtro === s} onPress={() => setFiltro(s)} /> : null,
        )}
      </View>
      {linhas.map((l, n) => {
        const s = SITUACOES[l.situacao];
        return (
          <Cartao key={n} style={{ padding: 12, gap: 6, borderLeftWidth: 4, borderLeftColor: s.cor }}>
            <View className="flex-row items-center gap-2">
              <Icone nome={s.icone} tamanho={16} cor={s.cor} />
              <Texto variante="rotulo" style={{ color: s.cor }}>
                {s.rotulo.toUpperCase()}
              </Texto>
              {l.fatura?.internacional ? (
                <Texto variante="rotulo" tom="suave">
                  {l.fatura.iof ? '· IOF' : '· INTERNACIONAL'}
                </Texto>
              ) : null}
            </View>
            {l.fatura ? (
              <View className="flex-row items-start justify-between gap-3">
                <View className="flex-1">
                  <Texto variante="corpoForte" numberOfLines={2}>
                    {l.fatura.estabelecimento}
                  </Texto>
                  <Texto variante="legenda" tom="suave">
                    Fatura · {dataBR(l.fatura.data)}
                    {l.fatura.parcela ? ` · parcela ${l.fatura.parcela}` : ''}
                    {l.fatura.cidade ? ` · ${l.fatura.cidade}` : ''}
                  </Texto>
                </View>
                <Texto variante="corpoForte">{reais(l.fatura.valor)}</Texto>
              </View>
            ) : null}
            {l.gasto ? (
              <View className="flex-row items-start justify-between gap-3" style={l.fatura ? { borderTopWidth: 1, borderTopColor: cores.borda, paddingTop: 6 } : undefined}>
                <View className="flex-1">
                  <Texto variante="legenda" numberOfLines={2}>
                    {l.gasto.estabelecimento || l.gasto.descricao || 'Gasto'}
                  </Texto>
                  <Texto variante="legenda" tom="suave">
                    Portal · {dataBR(l.gasto.data)}
                    {l.gasto.parcelas > 1 ? ` · ${l.gasto.parcelas}x` : ''}
                    {l.gasto.lancado_por ? ` · ${l.gasto.lancado_por}` : ''}
                  </Texto>
                </View>
                <Texto variante="legenda">{reais(l.gasto.valor)}</Texto>
              </View>
            ) : null}
            {l.situacao === 'divergente' && l.diferenca ? (
              <Texto variante="legenda" style={{ color: s.cor }}>
                Diferença de {reais(l.diferenca)}
                {l.total_parcelado ? ` (total parcelado ${reais(l.total_parcelado)})` : ''}
              </Texto>
            ) : null}
            {l.parcelado ? (
              <Texto variante="legenda" tom="fraco">
                Parcela de compra lançada pelo valor total.
              </Texto>
            ) : null}
          </Cartao>
        );
      })}
    </View>
  );
}
