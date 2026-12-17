import { useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { View } from 'react-native';

import { Alternar, Folha } from '@/components/chamados/folha';
import { ExportarVendas } from '@/components/modulos/vendas/exportar';
import { BotaoFiltros, CampoDataExtra, SeletorTexto } from '@/components/modulos/vendas/filtros';
import { CartaoVenda } from '@/components/modulos/vendas/pecas';
import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Botao, BotaoIcone, Campo, Chip, Segmentado } from '@/components/ui';
import { usePodeVendas, useVendas } from '@/hooks/modulos/vendas';
import { useFiltrosVendas } from '@/hooks/modulos/vendas_gestao';
import type { Escopo, FiltroVendas, Periodo } from '@/services/modulos/vendas';

const PERIODOS: { valor: Periodo; rotulo: string }[] = [
  { valor: 'hoje', rotulo: 'Hoje' },
  { valor: 'mes', rotulo: 'Este mês' },
  { valor: 'todos', rotulo: 'Tudo' },
];

const ESCOPOS: { valor: Escopo; rotulo: string }[] = [
  { valor: 'minhas', rotulo: 'Minhas' },
  { valor: 'loja', rotulo: 'Minha loja' },
  { valor: 'rede', rotulo: 'Rede' },
];

type Extras = Pick<FiltroVendas, 'de' | 'ate' | 'loja' | 'vendedor' | 'servico' | 'comprovante' | 'fake' | 'editado'>;

/** Todas as vendas que a pessoa enxerga (o recorte é do servidor), com busca, período e os filtros da web. */
export default function ListaVendas() {
  const params = useLocalSearchParams<{ periodo?: Periodo; escopo?: Escopo; exportar?: string; editado?: string }>();
  const [periodo, setPeriodo] = useState<Periodo>(params.periodo ?? 'mes');
  const [escopo, setEscopo] = useState<Escopo>(params.escopo ?? 'rede');
  // "itens com valor final editado à mão" (16/12/2026): o aviso da entrada abre a lista já com o filtro.
  const [extras, setExtras] = useState<Extras>(params.editado === '1' ? { editado: '1' } : {});
  const [filtrando, setFiltrando] = useState(false);
  const [exportando, setExportando] = useState(params.exportar === '1');
  const { texto, setTexto, busca } = useBuscaAdiada();
  const pode = usePodeVendas();
  const opcoes = useFiltrosVendas(filtrando).data;
  const filtro = useMemo(() => ({ periodo, escopo, busca: busca || undefined, ...extras }), [periodo, escopo, busca, extras]);
  const consulta = useVendas(filtro);
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const primeira = consulta.data?.pages[0];
  const total = primeira?.total ?? 0;
  const quantos = Object.values(extras).filter(Boolean).length;
  const resumo = `${total} ${total === 1 ? 'venda' : 'vendas'}`;
  const por = (k: keyof Extras) => (v: string) => setExtras((a) => ({ ...a, [k]: v || undefined }));

  return (
    <>
      <TelaLista
        titulo={extras.editado ? 'Vendas com valor editado' : 'Vendas'}
        subtitulo={consulta.isPending ? ' ' : resumo}
        direita={pode?.exportar ? <BotaoIcone icone="download-outline" rotulo="Exportar vendas" onPress={() => setExportando(true)} /> : undefined}
        consulta={consulta}
        itens={itens}
        chave={(v) => String(v.id)}
        item={(v) => <CartaoVenda venda={v} />}
        vazio={{
          icone: busca ? 'search-outline' : 'receipt-outline',
          titulo: busca ? 'Nada encontrado' : 'Nenhuma venda',
          texto: busca ? `Nenhuma venda com "${busca}".` : quantos ? 'Nenhuma venda com estes filtros.' : 'Troque o período para ver outras vendas.',
        }}
        filtros={
          <>
            <Campo icone="search" placeholder="Cliente, CPF ou nº da venda" value={texto} onChangeText={setTexto} returnKeyType="search" autoCorrect={false} clearButtonMode="while-editing" />
            <Segmentado
              opcoes={PERIODOS}
              valor={periodo}
              aoMudar={(p) => {
                setPeriodo(p);
                setExtras((a) => ({ ...a, de: undefined, ate: undefined }));
              }}
            />
            {primeira?.rede ? (
              <View className="flex-row flex-wrap gap-2">
                {ESCOPOS.map((e) => (
                  <Chip key={e.valor} rotulo={e.rotulo} ativo={primeira.escopo === e.valor} onPress={() => setEscopo(e.valor)} />
                ))}
              </View>
            ) : null}
            <BotaoFiltros quantos={quantos} resumo={extras.de || extras.ate ? 'As datas escolhidas valem no lugar do período.' : undefined} aoAbrir={() => setFiltrando(true)} />
          </>
        }
      />
      <Folha aberta={filtrando} aoFechar={() => setFiltrando(false)} titulo="Filtros" acao={{ titulo: 'Ver vendas', onPress: () => setFiltrando(false) }}>
        <View key={`${extras.de ? 1 : 0}${extras.ate ? 1 : 0}`} className="flex-row gap-3">
          <View className="flex-1">
            <CampoDataExtra rotulo="De" iso={extras.de ?? ''} aoMudar={por('de')} />
          </View>
          <View className="flex-1">
            <CampoDataExtra rotulo="Até" iso={extras.ate ?? ''} aoMudar={por('ate')} />
          </View>
        </View>
        {opcoes?.lojas.length ? <SeletorTexto rotulo="Loja" todos="Todas" opcoes={opcoes.lojas} valor={extras.loja ?? ''} aoMudar={por('loja')} /> : null}
        {opcoes?.vendedores.length ? <SeletorTexto rotulo="Vendedor" opcoes={opcoes.vendedores} valor={extras.vendedor ?? ''} aoMudar={por('vendedor')} /> : null}
        <SeletorTexto rotulo="Serviço" opcoes={opcoes?.servicos ?? []} valor={extras.servico ?? ''} aoMudar={por('servico')} />
        <SeletorTexto rotulo="Comprovante" opcoes={opcoes?.comprovantes ?? []} valor={extras.comprovante ?? ''} aoMudar={por('comprovante')} />
        <Alternar rotulo="Só com número fictício" valor={extras.fake === '1'} aoMudar={(v) => setExtras((a) => ({ ...a, fake: v ? '1' : undefined }))} />
        <Alternar rotulo="Só valor final editado à mão" valor={extras.editado === '1'} aoMudar={(v) => setExtras((a) => ({ ...a, editado: v ? '1' : undefined }))} />
        {quantos ? <Botao titulo="Limpar filtros" variante="fantasma" onPress={() => setExtras({})} /> : null}
      </Folha>
      <ExportarVendas aberta={exportando} aoFechar={() => setExportando(false)} resumo={resumo} filtros={Object.fromEntries(Object.entries(filtro).filter(([, v]) => v)) as Record<string, string>} />
    </>
  );
}
