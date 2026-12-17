import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { View } from 'react-native';

import { Folha } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import { Blocos } from '@/components/modulos/vendas/blocos';
import { BotaoPdf } from '@/components/modulos/vendas/exportar';
import { Abas, BotaoFiltros, EscolherDia, Extras, SeletorTexto } from '@/components/modulos/vendas/filtros';
import { usePainel } from '@/hooks/modulos/vendas_gestao';
import type { Filtros } from '@/services/modulos/vendas_gestao';

const ROTULO: Record<string, string> = { coord: 'Coordenação', loja: 'Loja', cn: 'CN', pilar: 'Pilar', periodo: 'Período', classe: 'Classe' };
/** Trocar a coordenação solta a loja e o CN; trocar a loja solta o CN. */
const SOLTA: Record<string, Filtros> = { coord: { loja: '', cn: '' }, loja: { cn: '' } };

/** Painel Diário (/vendas/painel/…): a abertura e as 15 páginas, numa tela só (?pagina=). Quem o SUPERADMIN liberou, no recorte do cargo (o servidor decide), como na web. */
export default function PainelDiario() {
  const { pagina = 'home', ...iniciais } = useLocalSearchParams<{ pagina?: string }>();
  const [f, setF] = useState<Filtros>(() => Object.fromEntries(Object.entries(iniciais).map(([k, v]) => [k, String(v ?? '')])));
  const [aberta, setAberta] = useState(false);
  const q = usePainel(pagina, f);
  const d = q.data;
  const quantos = useMemo(() => (d ? d.filtros.filter((n) => n !== 'data' && d.filtro[n]).length : 0), [d]);
  const mudar = (nome: string, v: string) => setF({ ...f, ...SOLTA[nome], [nome]: v });
  const visiveis = d ? Object.keys(d.opcoes).filter((n) => d.opcoes[n].length) : [];
  const extras = d?.extras.filter((e) => e.tipo !== 'oculto') ?? [];

  return (
    <TelaModulo
      esqueleto="painel"
      titulo={d?.titulo ?? 'Painel Diário'}
      subtitulo={d ? [d.recorte, d.mes].filter(Boolean).join(' · ') : undefined}
      carregando={q.isPending}
      erro={q.isError && !d ? q.error : undefined}
      aoAtualizar={() => void q.refetch()}
      atualizando={q.isRefetching && !q.isPlaceholderData}>
      {d ? (
        <>
          <EscolherDia data={d.data} hoje={d.hoje} aoMudar={(data) => mudar('data', data)} />
          <Abas itens={d.visoes} aoMudar={(visao) => setF({ ...f, visao, ver: '' })} />
          <Abas itens={d.vers} aoMudar={(ver) => setF({ ...f, ver })} />
          {visiveis.length || extras.length ? <BotaoFiltros quantos={quantos} resumo={d.descricao} aoAbrir={() => setAberta(true)} /> : null}
          <BotaoPdf tela="painel" pagina={pagina} filtros={f} />
          <View style={{ gap: 18, opacity: q.isPlaceholderData ? 0.5 : 1 }}>
            <Blocos
              blocos={d.blocos}
              aoFiltrar={setF}
              aoAbrirPagina={(slug) => {
                const { visao: _v, ver: _r, ...base } = f;
                router.push({ pathname: '/modulo/vendas/painel', params: { ...base, pagina: slug } } as unknown as Href);
              }}
            />
          </View>
          <Folha aberta={aberta} aoFechar={() => setAberta(false)} titulo="Filtros" acao={{ titulo: 'Ver painel', onPress: () => setAberta(false) }}>
            {visiveis.map((n) => (
              <SeletorTexto key={n} rotulo={ROTULO[n] ?? n} opcoes={d.opcoes[n]} valor={d.filtro[n] ?? ''} aoMudar={(v) => mudar(n, v)} />
            ))}
            <Extras campos={extras} valores={f} aoMudar={mudar} />
          </Folha>
        </>
      ) : null}
    </TelaModulo>
  );
}
