/**
 * Movimentações do Quadro de HC — as abas "Futuras" e "Histórico" da web (quadro_hc/views.py:52-56).
 * Quem gerencia aplica uma agendada no cadastro ou cancela (cancelar recusa o pedido de transferência no
 * /acess), e abre uma nova movimentação daqui.
 */
import * as Haptics from 'expo-haptics';
import { useState } from 'react';
import { Alert, Platform, RefreshControl, ScrollView, View } from 'react-native';

import { dataCurta } from '@/components/modulos/quadro_hc/pecas';
import { abrirMovimentar, abrirPessoa } from '@/components/modulos/quadro_hc/navegar';
import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Cartao, EsqueletoLista, EstadoErro, EstadoVazio, Icone, Segmentado, Selo, Tela, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useAplicarMovimentacao, useCancelarMovimentacao, useMovimentacoesHC } from '@/hooks/modulos/quadro_hc';
import { mensagemDoErro } from '@/services/api';
import type { Movimentacao, SituacaoMov } from '@/services/modulos/quadro_hc';

const COR: Record<SituacaoMov, string> = { AGENDADA: estado.alerta, APLICADA: estado.sucesso, CANCELADA: '#6B7280' };

function quando(iso: string | null) {
  if (!iso) return '';
  const d = new Date(iso);
  return `${d.toLocaleDateString('pt-BR')} ${d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}`;
}

export default function MovimentacoesHC() {
  const [aba, setAba] = useState<'agendadas' | 'historico'>('agendadas');
  const { data, isPending, isError, error, refetch, isRefetching } = useMovimentacoesHC();
  const lista = data ? (aba === 'agendadas' ? data.agendadas : data.historico) : [];

  return (
    <Tela>
      <BarraDetalhe direita={data?.pode_gerenciar ? <BotaoIcone icone="add" rotulo="Nova movimentação" onPress={() => abrirMovimentar()} /> : undefined} />
      <ScrollView
        contentContainerStyle={{ paddingBottom: 40 }}
        refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={() => void refetch()} tintColor={marca[500]} colors={[marca[500]]} />}>
        <CabecalhoGrande titulo="Movimentações" subtitulo={data ? `${data.agendadas.length} agendada(s)${data.para_hoje ? ` · ${data.para_hoje} para hoje` : ''}` : 'Quadro de HC'} />
        <View className="gap-4 px-5">
          <Segmentado
            opcoes={[
              { valor: 'agendadas', rotulo: 'Agendadas' },
              { valor: 'historico', rotulo: 'Histórico' },
            ]}
            valor={aba}
            aoMudar={setAba}
          />
          {data?.pode_gerenciar ? <Botao titulo="Nova movimentação" icone="swap-horizontal" onPress={() => abrirMovimentar()} /> : null}
          {isPending ? (
            <EsqueletoLista quantos={4} />
          ) : isError || !data ? (
            <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
          ) : lista.length ? (
            lista.map((m) => <CartaoMov key={m.id} m={m} podeGerenciar={data.pode_gerenciar} />)
          ) : (
            <EstadoVazio icone="calendar-outline" titulo={aba === 'agendadas' ? 'Nada agendado' : 'Sem histórico'} texto={aba === 'agendadas' ? 'Movimentações com data futura aparecem aqui até serem aplicadas.' : undefined} />
          )}
        </View>
      </ScrollView>
    </Tela>
  );
}

function CartaoMov({ m, podeGerenciar }: { m: Movimentacao; podeGerenciar: boolean }) {
  const aplicar = useAplicarMovimentacao();
  const cancelar = useCancelarMovimentacao();
  const ocupado = aplicar.isPending || cancelar.isPending;
  const erro = aplicar.error ?? cancelar.error;

  function ok(msg?: string) {
    if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
    if (msg) Alert.alert('Quadro de HC', msg);
  }

  function confirmarAplicar() {
    Alert.alert('Aplicar agora no cadastro?', m.resumo, [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Aplicar', onPress: () => aplicar.mutate(m.id, { onSuccess: (r) => ok(r.msg) }) },
    ]);
  }

  function confirmarCancelar() {
    Alert.alert('Cancelar a movimentação?', `${m.resumo}${m.novo_setor ? '\n\nO pedido de transferência no Acess também é recusado.' : ''}`, [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Cancelar movimentação', style: 'destructive', onPress: () => cancelar.mutate(m.id, { onSuccess: (r) => ok(r.msg) }) },
    ]);
  }

  return (
    <Cartao onPress={m.colaborador ? () => abrirPessoa(m.colaborador!.id) : undefined} acessibilidade={m.resumo} style={{ padding: 16, gap: 8 }}>
      <View className="flex-row flex-wrap items-center gap-2">
        <Selo texto={m.situacao_nome} cor={COR[m.situacao]} />
        <Texto variante="corpoForte">{dataCurta(m.data)}</Texto>
        {m.atrasada ? <Selo texto="Para hoje / atrasada" cor={estado.perigo} ponto={false} /> : null}
        {m.desligar ? <Selo texto="Desligamento" cor={estado.perigo} ponto={false} /> : null}
      </View>
      <Texto variante="corpo">{m.resumo}</Texto>
      {m.observacao ? (
        <Texto variante="legenda" tom="suave">
          Obs.: {m.observacao}
        </Texto>
      ) : null}
      <View className="flex-row items-center gap-1.5">
        <Icone nome="person-outline" tamanho={13} cor="#94A3B8" />
        <Texto variante="legenda" tom="fraco" className="flex-1">
          {[
            m.criado_por ? `Criada por ${m.criado_por} em ${quando(m.criado_em)}` : `Criada em ${quando(m.criado_em)}`,
            m.aplicado_em ? `aplicada por ${m.aplicado_por || 'sistema'} em ${quando(m.aplicado_em)}` : '',
            m.cancelado_em ? `cancelada por ${m.cancelado_por || 'sistema'} em ${quando(m.cancelado_em)}` : '',
          ]
            .filter(Boolean)
            .join(' · ')}
        </Texto>
      </View>
      {erro ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(erro)}
        </Texto>
      ) : null}
      {podeGerenciar && m.situacao === 'AGENDADA' ? (
        <View className="flex-row gap-2 pt-1">
          <View className="flex-1">
            <Botao titulo="Aplicar agora" tamanho="sm" icone="checkmark" carregando={aplicar.isPending} desativado={ocupado} onPress={confirmarAplicar} />
          </View>
          <View className="flex-1">
            <Botao titulo="Cancelar" tamanho="sm" variante="secundario" icone="close" carregando={cancelar.isPending} desativado={ocupado} onPress={confirmarCancelar} />
          </View>
        </View>
      ) : null}
    </Cartao>
  );
}
