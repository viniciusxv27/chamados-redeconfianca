import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { ScrollView, View } from 'react-native';

import { EsqueletoBloco, TelaModulo } from '@/components/modulos/comum';
import { isoHoje } from '@/components/modulos/fibras/pecas';
import { atencao, CartaoVendaD1 } from '@/components/modulos/vendas/d1';
import { SeletorTexto } from '@/components/modulos/vendas/filtros';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BotaoIcone, Campo, Chip, EstadoErro, EstadoVazio, Pressionavel, Segmentado, Texto } from '@/components/ui';
import { estado, marca, raios } from '@/constants/theme';
import { useDiasD1, useVendasD1 } from '@/hooks/modulos/vendas_gestao';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { VendaD1 } from '@/services/modulos/vendas_gestao';

type Filtro = 'todas' | 'PENDENTE' | 'CONFORME' | 'DIVERGENTE' | 'CONTESTADA' | 'alertas';
const MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];

function outroMes(mes: string, passo: number) {
  const [a, m] = mes.split('-').map(Number);
  return new Date(Date.UTC(a, m - 1 + passo, 1)).toISOString().slice(0, 7);
}
function ontem() {
  const [a, m, d] = isoHoje().split('-').map(Number);
  return new Date(Date.UTC(a, m - 1, d - 1)).toISOString().slice(0, 10);
}

/** Auditoria D-1 (/vendas/d1/): escolher o dia, filtrar as vendas e abrir cada uma para conferir. Só o SUPERADMIN. */
export default function EsteiraD1() {
  const [modo, setModo] = useState<'dia' | 'contestacoes' | 'busca'>('dia');
  const [dia, setDia] = useState(ontem);
  const [mes, setMes] = useState(dia.slice(0, 7));
  const [filtro, setFiltro] = useState<Filtro>('todas');
  const [pdv, setPdv] = useState('');
  const [pilar, setPilar] = useState('');
  const { texto, setTexto, busca } = useBuscaAdiada();
  const dias = useDiasD1(mes);
  const q = useVendasD1(modo, modo === 'dia' ? dia : modo === 'busca' ? (busca) : '');
  const vendas = useMemo(() => q.data ?? [], [q.data]);
  const abertas = dias.data?.contestacoes_abertas ?? 0;

  const opcoes = (pega: (v: VendaD1) => string[]) => Array.from(new Set(vendas.flatMap(pega).filter(Boolean))).sort().map((x) => ({ valor: x, rotulo: x }));
  const visiveis = vendas.filter((v) => (filtro === 'todas' || (filtro === 'alertas' ? atencao(v) > 0 : v.status === filtro)) && (!pdv || v.pdv === pdv) && (!pilar || v.pilares.includes(pilar)));
  const conta = (f: Filtro) => (f === 'todas' ? vendas.length : f === 'alertas' ? vendas.filter((v) => atencao(v) > 0).length : vendas.filter((v) => v.status === f).length);

  return (
    <TelaModulo
      titulo="Auditoria D-1"
      subtitulo="Conferir as vendas do dia anterior"
      aoAtualizar={() => {
        void dias.refetch();
        void q.refetch();
      }}
      atualizando={q.isRefetching}>
      <Segmentado
        opcoes={[
          { valor: 'dia', rotulo: 'Por dia' },
          { valor: 'contestacoes', rotulo: abertas ? `Contestações ${abertas}` : 'Contestações' },
          { valor: 'busca', rotulo: 'Buscar' },
        ]}
        valor={modo}
        aoMudar={(m) => {
          setModo(m);
          setFiltro('todas');
          setPdv('');
          setPilar('');
        }}
      />
      {modo === 'dia' ? (
        <View className="gap-2">
          <View className="flex-row items-center justify-between">
            <BotaoIcone icone="chevron-back" rotulo="Mês anterior" onPress={() => setMes(outroMes(mes, -1))} />
            <Texto variante="titulo3">{`${MESES[Number(mes.slice(5)) - 1]} de ${mes.slice(0, 4)}`}</Texto>
            {mes < isoHoje().slice(0, 7) ? <BotaoIcone icone="chevron-forward" rotulo="Próximo mês" onPress={() => setMes(outroMes(mes, 1))} /> : <View style={{ width: 44 }} />}
          </View>
          {dias.isError && !dias.data ? <EstadoErro mensagem={mensagemDoErro(dias.error)} aoTentar={() => void dias.refetch()} /> : null}
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            {[...(dias.data?.dias ?? [])].sort((a, b) => b.dia.localeCompare(a.dia)).map((d) => (
              <CartaoDia key={d.dia} d={d} ativo={d.dia === dia} aoTocar={() => setDia(d.dia)} />
            ))}
          </ScrollView>
        </View>
      ) : null}
      {modo === 'busca' ? <Campo icone="search" placeholder="Nº da venda, CPF/CNPJ ou linha" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" /> : null}

      {vendas.length ? (
        <>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            {(
              [
                ['todas', 'Todas'],
                ['PENDENTE', 'Pendentes'],
                ['CONFORME', 'Conformes'],
                ['DIVERGENTE', 'Divergentes'],
                ['CONTESTADA', 'Contestadas'],
                ['alertas', 'Com atenção'],
              ] as [Filtro, string][]
            ).map(([f, r]) => (
              <Chip key={f} rotulo={`${r} · ${conta(f)}`} ativo={filtro === f} onPress={() => setFiltro(f)} />
            ))}
          </ScrollView>
          {modo !== 'busca' ? (
            <View className="flex-row gap-3">
              <View className="flex-1">
                <SeletorTexto rotulo="Loja" todos="Todas" opcoes={opcoes((v) => [v.pdv])} valor={pdv} aoMudar={setPdv} />
              </View>
              <View className="flex-1">
                <SeletorTexto rotulo="Pilar" opcoes={opcoes((v) => v.pilares)} valor={pilar} aoMudar={setPilar} />
              </View>
            </View>
          ) : null}
        </>
      ) : null}

      {modo === 'busca' && !busca ? (
        <EstadoVazio icone="search-outline" titulo="Busque a venda" texto="Digite o número da venda, o CPF/CNPJ do cliente ou a linha." />
      ) : q.isPending ? (
        <EsqueletoBloco linhas={4} />
      ) : q.isError ? (
        <EstadoErro mensagem={mensagemDoErro(q.error)} aoTentar={() => void q.refetch()} />
      ) : visiveis.length ? (
        visiveis.map((v) => <CartaoVendaD1 key={v.id} v={v} comDia={modo !== 'dia'} aoTocar={() => router.push({ pathname: '/modulo/vendas/d1/[id]', params: { id: String(v.id) } } as unknown as Href)} />)
      ) : (
        <EstadoVazio icone="checkmark-done-outline" titulo={modo === 'contestacoes' ? 'Nenhuma contestação aberta' : 'Nenhuma venda aqui'} />
      )}
    </TelaModulo>
  );
}

function CartaoDia({ d, ativo, aoTocar }: { d: { dia: string; total: number; verificadas: number; divergentes: number }; ativo: boolean; aoTocar: () => void }) {
  const cores = useCores();
  const pronto = d.total > 0 && d.verificadas >= d.total;
  return (
    <Pressionavel
      onPress={aoTocar}
      accessibilityLabel={`Dia ${d.dia.slice(8)}: ${d.verificadas} de ${d.total} conferidas`}
      accessibilityState={{ selected: ativo }}
      style={{ width: 74, paddingVertical: 8, alignItems: 'center', borderRadius: raios.md, borderWidth: ativo ? 2 : 1, borderColor: ativo ? marca[500] : cores.borda, backgroundColor: cores.superficie }}>
      <Texto variante="titulo3">{d.dia.slice(8)}</Texto>
      <Texto variante="legenda" style={{ color: pronto ? estado.sucesso : cores.texto3 }}>{`${d.verificadas}/${d.total}`}</Texto>
      {d.divergentes > 0 ? <Texto variante="legenda" tom="perigo" style={{ fontSize: 11 }}>{`${d.divergentes} div.`}</Texto> : null}
    </Pressionavel>
  );
}
