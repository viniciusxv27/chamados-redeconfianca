import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { Barra, CartaoDesenhado, dataBR, ROXO_CARTOES, Secao } from '@/components/modulos/cartoes/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Pressionavel, Segmentado, Texto } from '@/components/ui';
import { usePainelCartoes } from '@/hooks/modulos/cartoes';
import type { FiltroPainel } from '@/services/modulos/cartoes';
import { reais } from '@/utils/dinheiro';
import { abrirNoPortal } from '@/utils/links';

/** Painel dos Cartões (/cartoes/): números do período, os cartões visíveis e os últimos gastos. */
export default function PainelCartoes() {
  const [filtro, setFiltro] = useState<FiltroPainel>({ situacao: '' });
  const [busca, setBusca] = useState('');
  const { data, isPending, error, refetch, isRefetching } = usePainelCartoes(filtro);
  const periodo = data ? `${dataBR(data.periodo.de)} a ${dataBR(data.periodo.ate)}` : '';

  return (
    <TelaModulo
      titulo="Cartões"
      subtitulo={periodo || 'Cartões corporativos e gastos'}
      carregando={isPending}
      erro={error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      esqueleto="painel"
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal('/cartoes/', 'Cartões')} />}>
      {data ? (
        <>
          <View className="flex-row flex-wrap gap-2">
            {data.atalhos.map((a) => (
              <Chip key={a.rotulo} rotulo={a.rotulo} ativo={data.periodo.de === a.de && data.periodo.ate === a.ate} onPress={() => setFiltro((f) => ({ ...f, de: a.de, ate: a.ate }))} />
            ))}
          </View>

          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Gasto no período" valor={reais(data.resumo.total)} icone="wallet-outline" cor={ROXO_CARTOES} />
            <Indicador rotulo="Gastos lançados" valor={String(data.resumo.quantidade)} detalhe={`Ticket médio ${reais(data.resumo.ticket_medio)}`} icone="receipt-outline" cor={ROXO_CARTOES} />
            <Indicador rotulo="Sem comprovante" valor={String(data.resumo.sem_comprovante)} icone="alert-circle-outline" cor={data.resumo.sem_comprovante ? '#E74C3C' : '#27AE60'} />
            <Indicador rotulo="Cartões ativos" valor={`${data.resumo.cartoes_ativos}/${data.resumo.cartoes}`} icone="card-outline" cor={ROXO_CARTOES} />
          </View>

          {data.pode_gerir || data.is_superadmin ? (
            <View className="gap-2">
              {data.pode_gerir ? <Botao titulo="Novo cartão" icone="add-circle-outline" onPress={() => router.push('/modulo/cartoes/novo' as Href)} /> : null}
              {data.pode_gerir ? (
                <Botao
                  titulo={data.tem_fatura_lida ? 'Conciliação geral (fatura lida)' : 'Conciliação geral da fatura'}
                  icone="git-compare-outline"
                  variante="secundario"
                  onPress={() => router.push('/modulo/cartoes/fatura' as Href)}
                />
              ) : null}
              {data.is_superadmin ? <Botao titulo="Quem cuida dos cartões" icone="key-outline" variante="fantasma" onPress={() => router.push('/modulo/cartoes/acessos' as Href)} /> : null}
            </View>
          ) : null}

          <Secao titulo="Cartões">
            <Segmentado
              opcoes={[
                { valor: '', rotulo: 'Todos' },
                { valor: 'ativos', rotulo: 'Ativos' },
                { valor: 'inativos', rotulo: 'Inativos' },
              ]}
              valor={filtro.situacao ?? ''}
              aoMudar={(v) => setFiltro((f) => ({ ...f, situacao: v as FiltroPainel['situacao'] }))}
            />
            {data.pode_gerir ? (
              <Campo
                icone="search-outline"
                placeholder="Apelido, final ou responsável"
                value={busca}
                onChangeText={setBusca}
                returnKeyType="search"
                onSubmitEditing={() => setFiltro((f) => ({ ...f, q: busca.trim() }))}
                onBlur={() => setFiltro((f) => ({ ...f, q: busca.trim() }))}
              />
            ) : null}
            {data.cartoes.length ? (
              data.cartoes.map((c) => (
                <CartaoDesenhado
                  key={c.id}
                  c={c}
                  onPress={() => router.push(`/modulo/cartoes/${c.id}` as Href)}
                  rodape={
                    <View className="flex-row items-center justify-between">
                      <Texto variante="legenda" tom="branco">
                        {reais(c.total ?? 0)} · {c.gastos ?? 0} gasto{c.gastos === 1 ? '' : 's'}
                      </Texto>
                      {c.sem_comprovante ? (
                        <Texto variante="legenda" tom="branco">
                          {c.sem_comprovante} sem comprovante
                        </Texto>
                      ) : null}
                    </View>
                  }
                />
              ))
            ) : (
              <EstadoVazio icone="card-outline" titulo="Nenhum cartão" texto="Nada com esses filtros." />
            )}
          </Secao>

          {data.por_categoria.length ? (
            <Secao titulo="Por categoria">
              <Cartao style={{ padding: 16, gap: 12 }}>
                {data.por_categoria.map((c) => (
                  <Barra key={c.categoria} rotulo={c.categoria} valor={c.total} fatia={c.fatia} detalhe={`${c.n}`} />
                ))}
              </Cartao>
            </Secao>
          ) : null}

          {data.ultimos.length ? (
            <Secao titulo="Últimos gastos">
              <Cartao style={{ padding: 4 }}>
                {data.ultimos.map((g) => (
                  <Pressionavel key={g.id} onPress={() => router.push(`/modulo/cartoes/${g.cartao.id}` as Href)} escala={0.985} style={{ padding: 12, gap: 2 }}>
                    <View className="flex-row items-center justify-between gap-3">
                      <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                        {g.estabelecimento || g.descricao || 'Gasto'}
                      </Texto>
                      <Texto variante="corpoForte">{reais(g.valor)}</Texto>
                    </View>
                    <Texto variante="legenda" tom="suave" numberOfLines={1}>
                      {dataBR(g.data)} · final {g.cartao.last4}
                      {g.categoria ? ` · ${g.categoria}` : ''}
                    </Texto>
                  </Pressionavel>
                ))}
              </Cartao>
            </Secao>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
