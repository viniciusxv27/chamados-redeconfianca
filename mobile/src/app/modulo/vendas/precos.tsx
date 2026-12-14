import { useMemo, useState } from 'react';
import { ScrollView } from 'react-native';

import { Folha } from '@/components/chamados/folha';
import { BotaoFiltros, SeletorTexto } from '@/components/modulos/vendas/filtros';
import { CartaoProduto } from '@/components/modulos/vendas/pecas';
import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Campo, Chip } from '@/components/ui';
import { usePrecos } from '@/hooks/modulos/vendas';
import type { FiltroPrecos } from '@/services/modulos/vendas';

/** Tabela de preços no balcão: busca por aparelho, marca ou SKU, e as abas do catálogo. */
export default function TabelaDePrecos() {
  const [categoria, setCategoria] = useState('');
  const [sub, setSub] = useState('');
  const [marca, setMarca] = useState('');
  const [ordem, setOrdem] = useState<NonNullable<FiltroPrecos['ordem']>>('');
  const [filtrando, setFiltrando] = useState(false);
  const { texto, setTexto, busca } = useBuscaAdiada();
  const filtro = useMemo(() => ({ busca: busca || undefined, categoria: categoria || undefined, sub: sub || undefined, marca: marca || undefined, ordem: ordem || undefined }), [busca, categoria, sub, marca, ordem]);
  const consulta = usePrecos(filtro);
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const primeira = consulta.data?.pages[0];
  const abas = primeira?.abas ?? [];
  const total = primeira?.total ?? 0;

  const opcoes = primeira?.filtros;
  const trocarAba = (c: string) => {
    setCategoria(c);
    setSub('');
    setMarca('');
  };

  return (
    <>
      <TelaLista
        titulo="Tabela de preços"
        subtitulo={consulta.isPending ? ' ' : `${total} ${total === 1 ? 'produto' : 'produtos'}`}
        consulta={consulta}
        itens={itens}
        chave={(p) => String(p.id)}
        item={(p) => <CartaoProduto produto={p} />}
        vazio={{
          icone: 'search-outline',
          titulo: busca ? 'Nada encontrado' : 'Tabela vazia',
          texto: busca ? `Nenhum produto com "${busca}". Tente o modelo, a marca ou o SKU.` : 'Nenhum produto nesta aba.',
        }}
        filtros={
          <>
            <Campo
              icone="search"
              placeholder="Aparelho, marca ou SKU"
              value={texto}
              onChangeText={setTexto}
              returnKeyType="search"
              autoCorrect={false}
              autoCapitalize="none"
              clearButtonMode="while-editing"
            />
            {abas.length ? (
              <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                <Chip rotulo="Todos" ativo={!categoria} onPress={() => trocarAba('')} />
                {abas.map((a) => (
                  <Chip key={a.valor} rotulo={`${a.rotulo} · ${a.n}`} ativo={categoria === a.valor} onPress={() => trocarAba(a.valor)} />
                ))}
              </ScrollView>
            ) : null}
            <BotaoFiltros quantos={[sub, marca, ordem].filter(Boolean).length} resumo={[sub, marca, opcoes?.ordem.find((o) => ordem && o.valor === ordem)?.rotulo].filter(Boolean).join(' · ')} aoAbrir={() => setFiltrando(true)} />
          </>
        }
      />
      <Folha aberta={filtrando} aoFechar={() => setFiltrando(false)} titulo="Filtros" acao={{ titulo: 'Ver produtos', onPress: () => setFiltrando(false) }}>
        <SeletorTexto rotulo="Tipo" opcoes={opcoes?.sub ?? []} valor={sub} aoMudar={setSub} />
        <SeletorTexto rotulo="Marca" todos="Todas" opcoes={opcoes?.marca ?? []} valor={marca} aoMudar={setMarca} />
        <SeletorTexto rotulo="Ordem" todos="Da tabela" opcoes={opcoes?.ordem ?? []} valor={ordem} aoMudar={(v) => setOrdem(v as NonNullable<FiltroPrecos['ordem']>)} />
      </Folha>
    </>
  );
}
