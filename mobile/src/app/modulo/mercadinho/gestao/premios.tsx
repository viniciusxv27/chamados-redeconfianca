import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, View } from 'react-native';

import { confirmar } from '@/components/modulos/mercadinho/formulario';
import { cs, FotoPremio, VERDE_MERCADINHO } from '@/components/modulos/mercadinho/pecas';
import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { BotaoIcone, Botao, Campo, Cartao, Segmentado, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoPremio, usePremiosGestao } from '@/hooks/modulos/mercadinho';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { PremioGestao } from '@/services/modulos/mercadinho';
import { dataHora } from '@/utils/formatar';

type Aba = 'ativos' | 'excluidos';

/** Lista da gestão (prizes/manage.html): estoque que conta pendente+aprovado+entregue, pausar, excluir e restaurar. */
export default function PremiosGestao() {
  const [aba, setAba] = useState<Aba>('ativos');
  const { texto, setTexto, busca } = useBuscaAdiada();
  const consulta = usePremiosGestao({ excluidos: aba === 'excluidos', busca });
  const acao = useAcaoPremio();
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);

  const fazer = (p: PremioGestao, tipo: 'status' | 'excluir' | 'restaurar') =>
    acao.mutate(
      { id: p.id, acao: tipo },
      { onSuccess: (r) => (tipo === 'status' ? undefined : Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) },
    );

  return (
    <TelaLista
      titulo="Prêmios"
      subtitulo="Gestão do Mercadinho"
      consulta={consulta}
      itens={itens}
      chave={(p) => String(p.id)}
      direita={<BotaoIcone icone="add" rotulo="Cadastrar prêmio" onPress={() => router.push('/modulo/mercadinho/gestao/premio' as Href)} />}
      filtros={
        <>
          <Segmentado
            opcoes={[
              { valor: 'ativos', rotulo: 'Na gestão' },
              { valor: 'excluidos', rotulo: 'Excluídos' },
            ]}
            valor={aba}
            aoMudar={setAba}
          />
          <Campo icone="search" placeholder="Buscar prêmio" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" />
        </>
      }
      item={(p) => (
        <CartaoPremioGestao
          premio={p}
          ocupado={acao.isPending && acao.variables?.id === p.id}
          aoEditar={() => router.push({ pathname: '/modulo/mercadinho/gestao/premio', params: { id: String(p.id) } } as unknown as Href)}
          aoResgates={() => router.push({ pathname: '/modulo/mercadinho/gestao/resgates', params: { premio: String(p.id), nome: p.nome } } as unknown as Href)}
          aoPausar={() => fazer(p, 'status')}
          aoExcluir={() =>
            confirmar('Excluir prêmio', `"${p.nome}" sai da vitrine e da gestão. Os resgates continuam no histórico e dá para restaurar depois.`, 'Excluir', () => fazer(p, 'excluir'))
          }
          aoRestaurar={() => fazer(p, 'restaurar')}
        />
      )}
      vazio={{ icone: 'gift-outline', titulo: aba === 'excluidos' ? 'Nenhum prêmio excluído' : 'Nenhum prêmio', texto: busca ? 'Tente outro nome.' : undefined }}
    />
  );
}

function CartaoPremioGestao({
  premio: p,
  ocupado,
  aoEditar,
  aoResgates,
  aoPausar,
  aoExcluir,
  aoRestaurar,
}: {
  premio: PremioGestao;
  ocupado: boolean;
  aoEditar: () => void;
  aoResgates: () => void;
  aoPausar: () => void;
  aoExcluir: () => void;
  aoRestaurar: () => void;
}) {
  const cores = useCores();
  const r = p.resgates;
  const estoque = p.ilimitado ? 'Estoque à vontade' : `${p.restantes ?? 0} de ${p.estoque_total} disponíveis`;
  return (
    <Cartao onPress={p.excluido ? undefined : aoEditar} acessibilidade={`Editar ${p.nome}`} style={{ padding: 16, gap: 12 }}>
      <View className="flex-row gap-3">
        <View style={{ width: 64 }}>
          <FotoPremio uri={p.imagem} altura={64} raio={12} />
        </View>
        <View className="flex-1 gap-1">
          <Texto variante="corpoForte" numberOfLines={2}>
            {p.nome}
          </Texto>
          <Texto variante="legenda" tom="suave">
            {`${cs(p.valor_final)}${p.desconto_percentual != null ? ` (${Math.round(p.desconto_percentual)}% off)` : ''} · ${p.categoria?.nome ?? 'Sem categoria'}`}
          </Texto>
          <View className="flex-row flex-wrap gap-1.5">
            {p.excluido ? (
              <Selo texto={`Excluído ${dataHora(p.excluido_em)}`} cor={estado.perigo} />
            ) : (
              <Selo texto={p.ativo ? 'Ativo' : 'Pausado'} cor={p.ativo ? VERDE_MERCADINHO : cores.texto3} />
            )}
            {p.esgotado ? <Selo texto="Esgotado" cor={estado.alerta} /> : null}
            {p.prioridade === 'ALTA' || p.prioridade === 'DESTAQUE' ? <Selo texto={p.prioridade_nome} cor={estado.info} ponto={false} /> : null}
          </View>
        </View>
      </View>
      <Texto variante="legenda" tom="fraco">
        {`${estoque} · ${r.pendentes ?? 0} pendente(s) · ${r.aprovados ?? 0} aprovado(s) · ${r.entregues ?? 0} entregue(s)`}
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        {p.excluido ? (
          <Botao titulo="Restaurar" icone="refresh-outline" tamanho="sm" variante="secundario" carregando={ocupado} onPress={aoRestaurar} />
        ) : (
          <>
            <Botao titulo="Editar" icone="create-outline" tamanho="sm" variante="secundario" onPress={aoEditar} />
            <Botao titulo={p.ativo ? 'Pausar' : 'Ativar'} icone={p.ativo ? 'pause-outline' : 'play-outline'} tamanho="sm" variante="secundario" carregando={ocupado} onPress={aoPausar} />
            <Botao titulo="Resgates" icone="receipt-outline" tamanho="sm" variante="fantasma" onPress={aoResgates} />
            <Botao titulo="Excluir" icone="trash-outline" tamanho="sm" variante="fantasma" onPress={aoExcluir} />
          </>
        )}
      </View>
    </Cartao>
  );
}
