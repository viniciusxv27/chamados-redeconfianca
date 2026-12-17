import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { ScrollView, View } from 'react-native';

import { Folha } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import { Blocos } from '@/components/modulos/vendas/blocos';
import { BotaoPdf } from '@/components/modulos/vendas/exportar';
import { Abas, BotaoFiltros, EscolherDia, Extras, SeletorTexto } from '@/components/modulos/vendas/filtros';
import { Chip } from '@/components/ui';
import { useParciais } from '@/hooks/modulos/vendas_gestao';
import type { Filtros } from '@/services/modulos/vendas_gestao';

/** Parciais (/vendas/parciais/…): indicadores, metas, vendedor, coordenador e gerentes, no recorte escolhido. */
export default function Parciais() {
  const p = useLocalSearchParams<{ pagina?: string }>();
  const { pagina: inicial = 'indicadores', ...params } = p;
  const [pagina, setPagina] = useState(inicial);
  const [f, setF] = useState<Filtros>(() => Object.fromEntries(Object.entries(params).map(([k, v]) => [k, String(v ?? '')])));
  const [aberta, setAberta] = useState(false);
  const q = useParciais(pagina, f);
  const d = q.data;
  const escopo = d?.filtro.escopo ?? 'rede';
  const nomeEscopo = d ? [...d.opcoes.coord, ...d.opcoes.gerente, ...d.opcoes.loja].find((o) => o.valor === escopo)?.rotulo : '';
  const escolher = (v: string) => setF({ ...f, escopo: v || 'rede' });
  const so = (prefixo: string) => (escopo.startsWith(prefixo) ? escopo : '');

  return (
    <TelaModulo
      esqueleto="painel"
      titulo="Parciais"
      subtitulo={d ? [d.recorte, d.descricao].filter(Boolean).join(' · ') : undefined}
      carregando={q.isPending}
      erro={q.isError && !d ? q.error : undefined}
      aoAtualizar={() => void q.refetch()}
      atualizando={q.isRefetching && !q.isPlaceholderData}>
      {d ? (
        <>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            {d.paginas.map((x) => (
              <Chip
                key={x.valor}
                rotulo={x.rotulo}
                ativo={x.valor === pagina}
                onPress={() => {
                  setPagina(x.valor);
                  setF({ data: f.data ?? '', escopo: f.escopo ?? '', pilar: f.pilar ?? '' });
                }}
              />
            ))}
          </ScrollView>
          <EscolherDia data={d.data} hoje={d.hoje} aoMudar={(data) => setF({ ...f, data })} />
          <Abas itens={d.abas} aoMudar={(aba) => setF({ ...f, aba })} />
          <BotaoFiltros quantos={(escopo !== 'rede' ? 1 : 0) + (d.mostra_pilar && d.filtro.pilar ? 1 : 0)} resumo={nomeEscopo || 'Rede toda'} aoAbrir={() => setAberta(true)} />
          <BotaoPdf tela="parciais" pagina={pagina} filtros={f} />
          <View style={{ gap: 18, opacity: q.isPlaceholderData ? 0.5 : 1 }}>
            <Blocos blocos={d.blocos} aoFiltrar={setF} />
          </View>
          <Folha aberta={aberta} aoFechar={() => setAberta(false)} titulo="Filtros" subtitulo="Um recorte por vez: coordenação, gerente ou loja." acao={{ titulo: 'Ver parciais', onPress: () => setAberta(false) }}>
            <SeletorTexto rotulo="Coordenação" todos="Rede toda" opcoes={d.opcoes.coord} valor={so('c:')} aoMudar={escolher} />
            {d.opcoes.gerente.length ? <SeletorTexto rotulo="Gerente" opcoes={d.opcoes.gerente} valor={so('g:')} aoMudar={escolher} /> : null}
            <SeletorTexto rotulo="Loja" todos="Todas" opcoes={d.opcoes.loja} valor={so('l:')} aoMudar={escolher} />
            {d.mostra_pilar ? <SeletorTexto rotulo="Pilar" opcoes={d.opcoes.pilar} valor={d.filtro.pilar} aoMudar={(pilar) => setF({ ...f, pilar })} /> : null}
            <Extras campos={d.extras} valores={f} aoMudar={(n, v) => setF({ ...f, [n]: v })} />
          </Folha>
        </>
      ) : null}
    </TelaModulo>
  );
}
