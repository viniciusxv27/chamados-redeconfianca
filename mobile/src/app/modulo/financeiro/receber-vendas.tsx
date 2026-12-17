import { type Href, router } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { compartilharPlanilha } from '@/components/modulos/mercadinho/formulario';
import { COR_RECEBER, dataBR } from '@/components/modulos/financeiro/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useVendasReceber } from '@/hooks/modulos/financeiro';
import { mensagemDoErro } from '@/services/api';
import type { FiltroVendasReceber, TipoVendaReceber, VendaReceber } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { abrirNoPortal } from '@/utils/links';

const TIPOS: { valor: '' | TipoVendaReceber; rotulo: string }[] = [
  { valor: '', rotulo: 'Todos' },
  { valor: 'AGORACRED', rotulo: 'Agora Cred' },
  { valor: 'RENOVA_VINI', rotulo: 'Renova Vini' },
  { valor: 'RENOVA_ALIED', rotulo: 'Renova Alied' },
];

/**
 * Contas a receber › "Vendas: Agora Cred e Renova" (/financeiro/receber/vendas/): as vendas de /vendas/ pagas no
 * Agora Cred (inclusive só uma parte) ou com Renova Vini / Renova Alied, com o título que já traz o mesmo
 * contrato/pedido. Nenhum título nasce sozinho: "Lançar título" abre a conta a receber preenchida no portal.
 */
export default function VendasAReceber() {
  const [tipo, setTipo] = useState<'' | TipoVendaReceber>('');
  const [titulo, setTitulo] = useState<'' | 'com' | 'sem'>('');
  const [loja, setLoja] = useState('');
  const [texto, setTexto] = useState('');
  const [busca, setBusca] = useState('');
  const [exportando, setExportando] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setBusca(texto.trim()), 400);
    return () => clearTimeout(t);
  }, [texto]);
  const filtro = useMemo<FiltroVendasReceber>(() => ({ tipo, titulo, loja, q: busca }), [tipo, titulo, loja, busca]);
  const q = useVendasReceber(filtro);
  const primeira = q.data?.pages[0];
  const linhas = useMemo(() => q.data?.pages.flatMap((p) => p.resultados) ?? [], [q.data]);
  const lojas = primeira?.lojas ?? [];

  async function exportar() {
    if (!primeira) return;
    setExportando(true);
    try {
      await compartilharPlanilha(primeira.excel, 'vendas-a-receber.xlsx');
    } catch (e) {
      Alert.alert('Não deu para exportar', mensagemDoErro(e));
    } finally {
      setExportando(false);
    }
  }

  return (
    <TelaModulo
      titulo="Vendas: Agora Cred e Renova"
      subtitulo={primeira ? `${dataBR(primeira.filtro.de)} a ${dataBR(primeira.filtro.ate)}` : 'Contas a receber'}
      carregando={q.isPending}
      erro={q.isError && !primeira ? q.error : undefined}
      aoAtualizar={() => void q.refetch()}
      atualizando={q.isRefetching && !q.isFetchingNextPage}
      direita={<BotaoIcone icone={exportando ? 'hourglass-outline' : 'download-outline'} rotulo="Exportar em Excel" onPress={() => (exportando ? undefined : void exportar())} />}>
      <Campo icone="search" placeholder="Cliente, CPF, vendedor, contrato, pedido ou #venda" value={texto} onChangeText={setTexto} autoCorrect={false} autoCapitalize="none" />
      <View className="flex-row flex-wrap gap-2">
        {TIPOS.map((t) => (
          <Chip key={t.valor || 'todos'} rotulo={t.rotulo} ativo={tipo === t.valor} onPress={() => setTipo(t.valor)} />
        ))}
      </View>
      <View className="flex-row flex-wrap gap-2">
        <Chip rotulo="Com e sem título" ativo={titulo === ''} onPress={() => setTitulo('')} />
        <Chip rotulo="Sem título" ativo={titulo === 'sem'} onPress={() => setTitulo('sem')} />
        <Chip rotulo="Com título" ativo={titulo === 'com'} onPress={() => setTitulo('com')} />
      </View>
      {lojas.length > 1 ? (
        <Seletor
          rotulo="Loja"
          placeholder="Todas as lojas"
          itens={[{ id: 0, nome: 'Todas as lojas' }, ...lojas.map((l) => ({ id: Number(l.valor), nome: l.rotulo }))]}
          valor={loja ? Number(loja) : 0}
          aoEscolher={(id) => setLoja(id ? String(id) : '')}
        />
      ) : null}

      {primeira ? (
        <Cartao style={{ padding: 14, gap: 6, opacity: q.isPlaceholderData ? 0.6 : 1 }}>
          <View className="flex-row justify-between">
            <Texto variante="legenda" tom="suave">{`${primeira.totais.n} a receber`}</Texto>
            <Texto variante="corpoForte" style={{ color: COR_RECEBER }}>
              {reais(primeira.totais.valor)}
            </Texto>
          </View>
          <View className="flex-row justify-between">
            <Texto variante="legenda" tom="fraco">{`Sem título: ${primeira.totais.n_sem_titulo}`}</Texto>
            <Texto variante="legenda" tom="fraco">
              {reais(primeira.totais.sem_titulo)}
            </Texto>
          </View>
          {primeira.totais.tipos.map((t) => (
            <View key={t.tipo} className="flex-row justify-between">
              <Texto variante="legenda" tom="fraco">{`${t.rotulo} (${t.n})`}</Texto>
              <Texto variante="legenda" tom="fraco">
                {reais(t.valor)}
              </Texto>
            </View>
          ))}
          <Texto variante="legenda" tom="fraco">
            Excluída no D-1 aparece riscada e não soma.
          </Texto>
        </Cartao>
      ) : null}

      {primeira && !linhas.length ? <EstadoVazio icone="cash-outline" titulo="Nada a receber" texto="Nenhuma venda com estes filtros no período." /> : null}
      <View className="gap-3">
        {linhas.map((l) => (
          <LinhaVenda key={l.chave} l={l} />
        ))}
      </View>
      {q.hasNextPage ? <Botao titulo="Ver mais" variante="secundario" carregando={q.isFetchingNextPage} onPress={() => void q.fetchNextPage()} /> : null}
    </TelaModulo>
  );
}

function LinhaVenda({ l }: { l: VendaReceber }) {
  const v = l.venda;
  const riscado = l.excluida ? ({ textDecorationLine: 'line-through' } as const) : undefined;
  return (
    <Cartao style={{ padding: 14, gap: 6, opacity: l.excluida ? 0.7 : 1 }}>
      <View className="flex-row items-start justify-between gap-3">
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={2} style={riscado}>
            {v.cliente ?? 'Sem cliente'}
          </Texto>
          <Texto variante="legenda" tom="suave" numberOfLines={2}>
            {[`#${v.id}`, dataBR(v.data.slice(0, 10)), v.loja, v.vendedor].filter(Boolean).join(' · ')}
          </Texto>
          <Texto variante="legenda" tom="fraco" numberOfLines={2}>
            {[`${l.numero_rotulo}: ${l.numero ?? '—'}`, l.aparelho].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        <View className="items-end gap-1">
          <Texto variante="corpoForte" style={riscado}>
            {reais(l.valor)}
          </Texto>
          <Selo texto={l.rotulo} cor={COR_RECEBER} ponto={false} />
        </View>
      </View>
      {l.excluida ? <Selo texto="Excluída no D-1" cor={estado.perigo} /> : null}
      {l.titulo ? (
        <Texto
          variante="legenda"
          tom={l.titulo.abre ? 'marca' : 'suave'}
          onPress={l.titulo.abre ? () => router.push(`/modulo/financeiro/titulo/${l.titulo!.id}` as Href) : undefined}>
          {`Título: ${l.titulo.descricao} · ${l.titulo.status_nome}${l.titulo.vencimento ? ` · vence ${dataBR(l.titulo.vencimento)}` : ''}`}
        </Texto>
      ) : (
        <Texto variante="legenda" tom="fraco">
          Sem título no Contas a receber.
        </Texto>
      )}
      <View className="flex-row flex-wrap gap-2">
        {v.abre ? <Botao titulo="Ver a venda" icone="receipt-outline" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => router.push(`/modulo/vendas/${v.id}` as Href)} /> : null}
        {l.lancar ? <Botao titulo="Lançar título" icone="add-circle-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirNoPortal(l.lancar!, 'Conta a receber')} /> : null}
      </View>
    </Cartao>
  );
}
