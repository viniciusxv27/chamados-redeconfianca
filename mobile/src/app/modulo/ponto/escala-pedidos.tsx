/**
 * Pedidos ao DP (/ponto/escala/pedidos-dp/ da web): escalas salvas diferentes do grupo, para o Departamento
 * Pessoal ajustar na Sólides. Ver = pedidos.ver; marcar "Ajustado na Sólides" ou reabrir = pedidos.editar.
 * Marcar aqui não fala com a Sólides (o ajuste lá é do DP); quem pediu é avisado no sino.
 */
import { useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Folha } from '@/components/modulos/ponto/folha';
import { dataCurta } from '@/components/modulos/ponto/pecas';
import { NomeColaborador } from '@/components/modulos/usuarios/nome-colaborador';
import { Botao, Campo, Cartao, Chip, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { usePedidosDP, useTratarPedido } from '@/hooks/modulos/ponto-escala';
import { mensagemDoErro } from '@/services/api';
import type { PedidoDP } from '@/services/modulos/ponto-escala';
import { dataHora } from '@/utils/formatar';

const COR: Record<PedidoDP['status'], string> = { PENDENTE: estado.alerta, FEITO: estado.sucesso, CANCELADO: '#6B7280' };

export default function PedidosAoDP() {
  const [status, setStatus] = useState('PENDENTE');
  const { data, isPending, isError, error, refetch, isRefetching } = usePedidosDP(status);
  const tratar = useTratarPedido();
  const [marcando, setMarcando] = useState<PedidoDP | null>(null);
  const [obs, setObs] = useState('');

  function enviar(pedido: number, acao: 'feito' | 'reabrir', observacao = '') {
    tratar.mutate(
      { pedido, acao, observacao },
      { onSuccess: (r) => (setMarcando(null), Alert.alert('Pedidos ao DP', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) },
    );
  }

  return (
    <TelaModulo titulo="Pedidos ao DP" subtitulo="Escalas diferentes do grupo, para ajustar na Sólides" carregando={isPending} erro={isError && !data ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            {data.status_opcoes.map((o) => (
              <Chip key={o.valor} rotulo={`${o.rotulo} (${o.n})`} ativo={status === o.valor} onPress={() => setStatus(o.valor)} />
            ))}
          </ScrollView>
          {data.pedidos.length ? (
            data.pedidos.map((p, i) => (
              <Entrada key={p.id} indice={i < 8 ? i : 0}>
                <Cartao style={{ padding: 14, gap: 8 }}>
                  <View className="flex-row items-start gap-2">
                    <View className="flex-1">
                      <NomeColaborador id={p.colaborador.id} nome={p.colaborador.nome} variante="corpoForte" numberOfLines={1} />
                      <Texto variante="legenda" tom="fraco">
                        {[p.colaborador.setor, `semana de ${dataCurta(p.semana_inicio, true)}`, p.grupo ? `grupo ${p.grupo}` : null].filter(Boolean).join(' · ')}
                      </Texto>
                    </View>
                    <Selo texto={p.status_nome} cor={COR[p.status]} />
                  </View>
                  {p.diferencas.map((d, j) => (
                    <Texto key={`${d.dia}-${j}`} variante="legenda" tom="suave">
                      {`${d.dia}: grupo ${d.modelo} → escala ${d.escala}`}
                    </Texto>
                  ))}
                  <Texto variante="legenda" tom="fraco">
                    {[p.solicitante ? `pedido por ${p.solicitante}` : null, p.atendido_por ? `ajustado por ${p.atendido_por} ${p.atendido_em ? dataHora(p.atendido_em) : ''}` : null].filter(Boolean).join(' · ')}
                  </Texto>
                  {p.observacao ? <Texto variante="legenda">{p.observacao}</Texto> : null}
                  {p.pode_tratar && p.status === 'PENDENTE' ? (
                    <Botao titulo="Ajustado na Sólides" icone="checkmark-done-outline" tamanho="sm" onPress={() => (setObs(''), setMarcando(p))} />
                  ) : null}
                  {p.pode_tratar && p.status === 'FEITO' ? (
                    <Botao titulo="Reabrir" icone="refresh-outline" variante="fantasma" tamanho="sm" carregando={tratar.isPending} onPress={() => enviar(p.id, 'reabrir')} />
                  ) : null}
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="checkmark-done-circle-outline" titulo="Nada aqui" texto="Nenhum pedido neste filtro." />
          )}
        </>
      ) : null}

      <Folha aberta={!!marcando} titulo="Ajustado na Sólides" aoFechar={() => setMarcando(null)}>
        <Texto variante="legenda" tom="suave">
          {marcando ? `Confirme que a escala de ${marcando.colaborador.nome} já foi ajustada na Sólides. Quem pediu é avisado.` : ''}
        </Texto>
        <Campo rotulo="Observação (opcional)" value={obs} onChangeText={setObs} maxLength={500} multiline />
        <Botao titulo="Marcar como ajustado" icone="checkmark-done-outline" carregando={tratar.isPending} onPress={() => marcando && enviar(marcando.id, 'feito', obs)} />
      </Folha>
    </TelaModulo>
  );
}
