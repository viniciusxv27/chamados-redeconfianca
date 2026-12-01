/**
 * Resultado do último cruzamento (as abas da /fibras/validacao/ da web): "Base de Vendas" venda a venda (toque
 * abre a ORDEM à mão) e "Vendas não lançadas" (ORDEM na Esteira sem venda na Base).
 */
import { useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { COR_FIBRAS, irPara } from '@/components/modulos/fibras/pecas';
import { Botao, Campo, Cartao, Chip, EstadoVazio, Segmentado, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useResultadoValidacao } from '@/hooks/modulos/fibras';
import type { LinhaResultado } from '@/services/modulos/fibras';
import { numero } from '@/utils/dinheiro';

type Aba = 'go' | 'nl';
const s = (v: unknown) => (v === null || v === undefined ? '' : String(v));

export default function ResultadoValidacao() {
  const params = useLocalSearchParams<{ aba?: string }>();
  const [aba, setAba] = useState<Aba>(params.aba === 'nl' ? 'nl' : 'go');
  const [status, setStatus] = useState('');
  const [busca, setBusca] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const filtro = useMemo(() => ({ aba, status: aba === 'go' ? status : '', busca: buscaAplicada }), [aba, status, buscaAplicada]);
  const res = useResultadoValidacao(filtro);
  const topo = res.data?.pages[0];
  const linhas = res.data?.pages.flatMap((p) => p.resultados) ?? [];

  return (
    <TelaModulo
      titulo="Resultado"
      subtitulo={topo?.cruzamento ? `Cruzamento de ${topo.cruzamento.quando}` : 'Validação'}
      carregando={res.isPending}
      erro={res.isError && !topo ? res.error : undefined}
      aoAtualizar={() => void res.refetch()}
      atualizando={res.isRefetching && !res.isFetchingNextPage}>
      <Segmentado
        opcoes={[
          { valor: 'go', rotulo: 'Base de Vendas' },
          { valor: 'nl', rotulo: 'Não lançadas' },
        ]}
        valor={aba}
        aoMudar={(v) => {
          setAba(v);
          setStatus('');
        }}
      />
      <Campo icone="search-outline" placeholder="Buscar" value={busca} onChangeText={setBusca} returnKeyType="search" onSubmitEditing={() => setBuscaAplicada(busca.trim())} onBlur={() => setBuscaAplicada(busca.trim())} />
      {aba === 'go' && topo && Object.keys(topo.contagem).length ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
          <Chip rotulo="Todas" ativo={!status} onPress={() => setStatus('')} />
          {Object.entries(topo.contagem).map(([k, n]) => (
            <Chip key={k} rotulo={`${k} (${numero(n)})`} ativo={status === k} onPress={() => setStatus(status === k ? '' : k)} />
          ))}
        </ScrollView>
      ) : null}
      {topo ? (
        <Texto variante="legenda" tom="suave">
          {topo.cruzamento ? `${numero(topo.total)} linha(s) · ${topo.cruzamento.origem}${topo.cruzamento.por ? ` · ${topo.cruzamento.por}` : ''}` : 'Ainda não houve cruzamento.'}
        </Texto>
      ) : null}
      <View className="gap-3" style={{ opacity: res.isPlaceholderData ? 0.5 : 1 }}>
        {linhas.length ? (
          linhas.map((l, i) => (aba === 'go' ? <LinhaGo key={`${s(l.pid)}-${i}`} l={l} /> : <LinhaNl key={`${s(l.ordem)}-${i}`} l={l} />))
        ) : (
          <EstadoVazio icone="git-compare-outline" titulo="Nada aqui" texto={topo?.cruzamento ? 'Nenhuma linha com esse filtro.' : 'Cruze a Base com a Esteira na Validação.'} />
        )}
        {res.hasNextPage ? <Botao titulo="Carregar mais" variante="secundario" carregando={res.isFetchingNextPage} onPress={() => void res.fetchNextPage()} /> : null}
      </View>
    </TelaModulo>
  );
}

function LinhaGo({ l }: { l: LinhaResultado }) {
  const st = s(l.status);
  return (
    <Cartao onPress={() => irPara('/modulo/fibras/ordem/[id]', { id: s(l.pid) })} acessibilidade={`Venda ${s(l.venda)}`} style={{ padding: 12, gap: 4 }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
          {s(l.cliente) || `Venda ${s(l.venda)}`}
        </Texto>
        <Texto variante="legenda" tom="suave">
          {s(l.data)}
        </Texto>
      </View>
      <Texto variante="legenda" tom="fraco" numberOfLines={1}>
        {[`Venda ${s(l.venda)}`, s(l.filial), s(l.vendedor)].filter(Boolean).join(' · ')}
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={st || 'Sem cruzamento'} cor={st === 'Não localizada' ? estado.perigo : st === 'Venda B2B' ? '#9333EA' : estado.info} />
        {s(l.assert) && s(l.assert) !== '-' ? <Selo texto={s(l.assert)} cor={s(l.assert) === 'Alta' ? estado.sucesso : estado.alerta} ponto={false} /> : null}
        {l.manual ? <Selo texto="À mão" cor={COR_FIBRAS} ponto={false} /> : null}
        {s(l.kanban) ? <Selo texto={s(l.kanban)} cor="#6B7280" ponto={false} /> : null}
      </View>
      <Texto variante="legenda" tom="suave" numberOfLines={2}>
        {[s(l.ordem) ? `ORDEM ${s(l.ordem)}` : `Protocolo ${s(l.protocolo) || '—'}`, s(l.status_inst), s(l.motivo)].filter(Boolean).join(' · ')}
      </Texto>
    </Cartao>
  );
}

function LinhaNl({ l }: { l: LinhaResultado }) {
  return (
    <Cartao style={{ padding: 12, gap: 4 }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="corpoForte" className="flex-1" selectable>
          {`ORDEM ${s(l.ordem)}`}
        </Texto>
        <Texto variante="legenda" tom="suave">
          {s(l.data)}
        </Texto>
      </View>
      <Texto variante="legenda" tom="fraco">
        {[s(l.adabas), s(l.vendedor), s(l.produto)].filter(Boolean).join(' · ')}
      </Texto>
      <Texto variante="legenda" tom="suave">
        {[s(l.etapa), s(l.status_inst)].filter(Boolean).join(' · ')}
      </Texto>
    </Cartao>
  );
}
