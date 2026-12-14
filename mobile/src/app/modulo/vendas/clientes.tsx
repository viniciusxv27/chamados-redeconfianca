import { useMemo, useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { Folha } from '@/components/chamados/folha';
import { mensagemDoErro } from '@/components/modulos/comum';
import { BotaoFiltros, SeletorTexto } from '@/components/modulos/vendas/filtros';
import { CartaoCliente } from '@/components/modulos/vendas/pecas';
import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Botao, Campo, Chip, Texto } from '@/components/ui';
import { useClientes } from '@/hooks/modulos/vendas';
import { useSincronizarClientes } from '@/hooks/modulos/vendas_gestao';
import type { FiltroClientes, SituacaoCliente } from '@/services/modulos/vendas';
import { numero } from '@/utils/dinheiro';
import { tempoRelativo } from '@/utils/formatar';

type Ordem = NonNullable<FiltroClientes['ordem']>;
const ORDENS: { valor: Ordem; rotulo: string }[] = [
  { valor: 'recentes', rotulo: 'Compra mais recente' },
  { valor: 'receita', rotulo: 'Maior receita' },
  { valor: 'vendas', rotulo: 'Mais compras' },
  { valor: 'nome', rotulo: 'Nome' },
];

const SITUACOES: { valor: SituacaoCliente; rotulo: string }[] = [
  { valor: '', rotulo: 'Todos' },
  { valor: 'ativos', rotulo: 'Compraram em 30 dias' },
  { valor: 'novos', rotulo: 'Novos no mês' },
  { valor: 'recorrentes', rotulo: 'Recorrentes' },
  { valor: 'sumidos', rotulo: 'Sumidos' },
  { valor: 'portal', rotulo: 'Do portal' },
];

/** Clientes da loja (ou da rede, para quem vê a rede): base do Vivo GO + cadastro do portal. */
export default function Clientes() {
  const [situacao, setSituacao] = useState<SituacaoCliente>('');
  const [pdv, setPdv] = useState('');
  const [ordem, setOrdem] = useState<Ordem>('recentes');
  const [filtrando, setFiltrando] = useState(false);
  const sincronizar = useSincronizarClientes();
  const { texto, setTexto, busca } = useBuscaAdiada();
  const filtro = useMemo(() => ({ busca: busca || undefined, situacao: situacao || undefined, pdv: pdv || undefined, ordem }), [busca, situacao, pdv, ordem]);
  const consulta = useClientes(filtro);
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const total = consulta.data?.pages[0]?.total ?? 0;

  const topo = consulta.data?.pages[0]?.topo;

  return (
    <>
      <TelaLista
        titulo="Clientes"
        subtitulo={consulta.isPending ? ' ' : `${total} ${total === 1 ? 'cliente' : 'clientes'}`}
        consulta={consulta}
        itens={itens}
        chave={(c) => c.cpf}
        item={(c) => <CartaoCliente cliente={c} />}
        vazio={{
          icone: busca ? 'search-outline' : 'people-outline',
          titulo: busca ? 'Nada encontrado' : 'Nenhum cliente',
          texto: busca ? `Nenhum cliente com "${busca}".` : 'Nenhum cliente neste filtro.',
        }}
        filtros={
          <>
            <Campo icone="search" placeholder="Nome, CPF, telefone ou linha" value={texto} onChangeText={setTexto} returnKeyType="search" autoCorrect={false} clearButtonMode="while-editing" />
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
              {SITUACOES.map((s) => (
                <Chip key={s.valor || 'todos'} rotulo={s.rotulo} ativo={situacao === s.valor} onPress={() => setSituacao(s.valor)} />
              ))}
            </ScrollView>
            {topo ? (
              <Texto variante="legenda" tom="suave">
                {`Na base: ${numero(topo.total)} clientes · ${numero(topo.ativos)} compraram em 30 dias · ${numero(topo.novos)} novos no mês · ${numero(topo.recorrentes)} recorrentes`}
              </Texto>
            ) : null}
            <BotaoFiltros quantos={(pdv ? 1 : 0) + (ordem !== 'recentes' ? 1 : 0)} resumo={[pdv, ORDENS.find((o) => o.valor === ordem)?.rotulo].filter(Boolean).join(' · ')} aoAbrir={() => setFiltrando(true)} />
          </>
        }
      />
      <Folha aberta={filtrando} aoFechar={() => setFiltrando(false)} titulo="Filtros" acao={{ titulo: 'Ver clientes', onPress: () => setFiltrando(false) }}>
        {topo?.pdvs.length ? <SeletorTexto rotulo="Último PDV" opcoes={topo.pdvs.map((x) => ({ valor: x, rotulo: x }))} valor={pdv} aoMudar={setPdv} /> : null}
        <SeletorTexto rotulo="Ordem" todos={null} opcoes={ORDENS} valor={ordem} aoMudar={(v) => setOrdem(v as Ordem)} />
        {topo?.pode_sincronizar ? (
          <View className="gap-2">
            <Texto variante="legenda" tom="fraco">
              {topo.vivogo_em ? `Base do Vivo GO atualizada ${tempoRelativo(topo.vivogo_em)}.` : 'Base do Vivo GO ainda não atualizada.'}
              {topo.vivogo_falhou_em ? ` A última tentativa falhou ${tempoRelativo(topo.vivogo_falhou_em)}.` : ''}
            </Texto>
            <Botao
              titulo="Atualizar base do Vivo GO"
              variante="secundario"
              icone="sync-outline"
              carregando={sincronizar.isPending}
              onPress={() => sincronizar.mutate(undefined, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })}
            />
          </View>
        ) : null}
      </Folha>
    </>
  );
}
