import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { Aviso } from '@/components/modulos/cartoes/pecas';
import { mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { COR_PRIORIDADE_COMPRA, COR_SITUACAO } from '@/components/modulos/orcamentos_compras/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoPedido, useListaCompras } from '@/hooks/modulos/orcamentos_compras';
import type { Acesso, Lista } from '@/services/modulos/orcamentos_compras';
import { dataHora, tempoRelativo } from '@/utils/formatar';

/** Orçamentos de Compras (/orcamentos-compras/): abas por situação, busca, prioridade e o sininho do gestor. */
export default function OrcamentosCompras() {
  const { aba: daRota } = useLocalSearchParams<{ aba?: string }>();
  const [aba, setAba] = useState(daRota || 'pendentes');
  const [prioridade, setPrioridade] = useState('');
  const [texto, setTexto] = useState('');
  const [q, setQ] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setQ(texto.trim()), 350);
    return () => clearTimeout(t);
  }, [texto]);
  const consulta = useListaCompras({ aba, prioridade, q });
  const paginas = consulta.data?.pages ?? [];
  const topo = paginas[0];
  const acesso = topo?.acesso;

  return (
    <TelaModulo
      titulo="Orçamentos de Compras"
      subtitulo="Gestão Corporativa"
      carregando={consulta.isPending}
      erro={topo ? undefined : consulta.error}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}
      direita={acesso?.pode_configurar ? <BotaoIcone icone="settings-outline" rotulo="Grupo e pessoas" onPress={() => router.push('/modulo/orcamentos_compras/configuracoes' as Href)} /> : undefined}>
      {topo && acesso ? (
        <>
          {topo.tem_grupo ? null : <Aviso texto={`Nenhum grupo do WhatsApp escolhido: os orçamentos ficam só no portal. ${acesso.pode_configurar ? 'Escolha o grupo na engrenagem.' : 'Peça ao SUPERADMIN para escolher o grupo.'}`} />}
          <View className="gap-2">
            {acesso.pode_lancar ? <Botao titulo="Novo orçamento" icone="add-circle-outline" onPress={() => router.push('/modulo/orcamentos_compras/novo' as Href)} /> : null}
            <Botao titulo="Análise de preços com IA" icone="sparkles-outline" variante="secundario" onPress={() => router.push('/modulo/orcamentos_compras/analise' as Href)} />
          </View>

          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            {topo.abas.map((a) => (
              <Chip key={a.chave} rotulo={`${a.rotulo} (${a.total})`} ativo={topo.aba === a.chave} onPress={() => setAba(a.chave)} />
            ))}
          </ScrollView>
          <Campo icone="search" placeholder="Serviço, produto ou fornecedor" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" />
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            <Chip rotulo="Toda prioridade" ativo={!prioridade} onPress={() => setPrioridade('')} />
            {topo.prioridades.map((p) => (
              <Chip key={p.valor} rotulo={p.rotulo} ativo={prioridade === p.valor} onPress={() => setPrioridade(prioridade === p.valor ? '' : p.valor)} />
            ))}
          </ScrollView>

          {topo.total ? (
            paginas.flatMap((x) => x.pedidos).map((p) => <CartaoPedido key={p.id} p={p} acesso={acesso} />)
          ) : (
            <EstadoVazio icone="cart-outline" titulo="Nada aqui" texto={q || prioridade ? 'Nenhum orçamento com esses filtros.' : 'Os orçamentos desta situação aparecem aqui.'} />
          )}
          {consulta.hasNextPage ? <Botao titulo="Carregar mais" variante="secundario" carregando={consulta.isFetchingNextPage} onPress={() => void consulta.fetchNextPage()} /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

function CartaoPedido({ p, acesso }: { p: Lista['pedidos'][number]; acesso: Acesso }) {
  const acao = useAcaoPedido(p.id);
  const abrir = () => router.push(`/modulo/orcamentos_compras/${p.id}` as Href);
  const pendente = p.status === 'PENDENTE';

  function reenviar() {
    Alert.alert('Reenviar para o grupo?', `O orçamento #${p.id} vai de novo para o grupo de compras, como lembrete.`, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Reenviar', onPress: () => acao.mutate({ acao: 'reenviar' }, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <Cartao onPress={abrir} acessibilidade={`Orçamento ${p.id}, ${p.titulo}, ${p.status_nome}`} style={{ padding: 16, gap: 8, ...(pendente && p.prioridade === 'URGENTE' ? { borderColor: estado.perigo } : null) }}>
      <View className="flex-row flex-wrap items-center gap-2">
        <Texto variante="legenda" tom="fraco">{`#${p.id}`}</Texto>
        <Selo texto={p.prioridade_nome} cor={COR_PRIORIDADE_COMPRA[p.prioridade] ?? estado.info} />
        <Selo texto={p.status_nome} cor={COR_SITUACAO[p.status]} ponto={false} />
      </View>
      <Texto variante="corpoForte" numberOfLines={2}>
        {p.titulo}
      </Texto>
      <Texto variante="legenda" tom="suave">
        {`${p.n_opcoes} orçamento${p.n_opcoes === 1 ? '' : 's'}${p.escolhido ? ` · escolhido: ${p.escolhido}` : ''} · ${p.n_votos} voto${p.n_votos === 1 ? '' : 's'} · ${p.n_obs} observaç${p.n_obs === 1 ? 'ão' : 'ões'}`}
      </Texto>
      <Texto variante="legenda" tom="fraco">
        {`Por ${p.criado_por ?? '—'} · ${pendente ? tempoRelativo(p.criado_em) : dataHora(p.criado_em)}`}
      </Texto>
      {p.envio_erro ? (
        <Texto variante="legenda" tom="perigo">
          Não foi para o grupo do WhatsApp
        </Texto>
      ) : null}
      {pendente && (acesso.pode_responder || acesso.pode_lancar) ? (
        <View className="flex-row flex-wrap gap-2">
          {acesso.pode_responder ? <Botao titulo="Responder" icone="hammer-outline" tamanho="sm" larguraTotal={false} onPress={abrir} /> : null}
          {acesso.pode_lancar ? <Botao titulo={p.envios > 1 ? `Lembrar o grupo (${p.envios}x)` : 'Lembrar o grupo'} icone="notifications-outline" variante="secundario" tamanho="sm" larguraTotal={false} carregando={acao.isPending} onPress={reenviar} /> : null}
        </View>
      ) : null}
    </Cartao>
  );
}
