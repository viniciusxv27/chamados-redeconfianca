import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { Folha } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import { Blocos } from '@/components/modulos/vendas/blocos';
import { BotaoPdf } from '@/components/modulos/vendas/exportar';
import { BotaoFiltros, EscolherDia, SeletorTexto } from '@/components/modulos/vendas/filtros';
import { useResultado } from '@/hooks/modulos/vendas_gestao';
import type { Filtros } from '@/services/modulos/vendas_gestao';

/**
 * /vendas/resultado/: o resultado detalhado por CN. O recorte é do servidor (CN vê o dele, gerente a loja,
 * coordenador a carteira, SUPERADMIN a rede) e os filtros só andam dentro dele.
 */
export default function ResultadoVendas() {
  const p = useLocalSearchParams<{ data?: string; loja?: string; cn?: string; pilar?: string }>();
  const [f, setF] = useState<Filtros>({ data: p.data ?? '', loja: p.loja ?? '', cn: p.cn ?? '', pilar: p.pilar ?? '' });
  const [aberta, setAberta] = useState(false);
  const q = useResultado(f);
  const d = q.data;
  const nome = (lista: { valor: string; rotulo: string }[], v: string) => lista.find((o) => o.valor === v)?.rotulo;
  const ativos = d ? [nome(d.opcoes.loja, d.filtro.loja), nome(d.opcoes.cn, d.filtro.cn), nome(d.opcoes.pilar, d.filtro.pilar)].filter((x, i) => x && [d.filtro.loja, d.filtro.cn, d.filtro.pilar][i]) : [];

  return (
    <TelaModulo
      esqueleto="painel"
      titulo={d?.titulo ?? 'Resultado'}
      subtitulo={d ? [d.recorte, d.mes].filter(Boolean).join(' · ') : undefined}
      carregando={q.isPending}
      erro={q.isError && !d ? q.error : undefined}
      aoAtualizar={() => void q.refetch()}
      atualizando={q.isRefetching && !q.isPlaceholderData}>
      {d ? (
        <>
          <EscolherDia data={d.data} hoje={d.hoje} aoMudar={(data) => setF({ ...f, data })} />
          <BotaoFiltros quantos={ativos.length} resumo={ativos.join(' · ')} aoAbrir={() => setAberta(true)} />
          <BotaoPdf tela="resultado" filtros={f} />
          <View style={{ gap: 18, opacity: q.isPlaceholderData ? 0.5 : 1 }}>
            <Blocos blocos={d.blocos} aoFiltrar={setF} />
          </View>
          <Folha aberta={aberta} aoFechar={() => setAberta(false)} titulo="Filtros" acao={{ titulo: 'Ver resultado', onPress: () => setAberta(false) }}>
            {d.opcoes.loja.length ? <SeletorTexto rotulo="Loja" todos="Todas" opcoes={d.opcoes.loja} valor={d.filtro.loja} aoMudar={(loja) => setF({ ...f, loja, cn: '' })} /> : null}
            {d.opcoes.cn.length ? <SeletorTexto rotulo="CN" opcoes={d.opcoes.cn} valor={d.filtro.cn} aoMudar={(cn) => setF({ ...f, cn })} /> : null}
            <SeletorTexto rotulo="Pilar" opcoes={d.opcoes.pilar} valor={d.filtro.pilar} aoMudar={(pilar) => setF({ ...f, pilar })} />
          </Folha>
        </>
      ) : null}
    </TelaModulo>
  );
}
