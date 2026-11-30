import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { COR_PRIORIDADE_META, dataCurta } from '@/components/modulos/impulso/comum';
import { Folha } from '@/components/modulos/impulso/form';
import { Botao, BotaoIcone, Campo, Cartao, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCancelarSolicitacao, useDecidirSolicitacao, useSolicitacoes } from '@/hooks/modulos/impulso';
import { mensagemDoErro } from '@/services/api';
import type { LinhaSolicitacao } from '@/services/modulos/impulso';
import { tempoRelativo } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/** Solicitações de meta (/impulso/metas/solicitacoes/): o gestor aprova ou recusa; quem pediu acompanha ou desiste. */
export default function SolicitacoesImpulso() {
  const { data, isPending, error, refetch, isRefetching } = useSolicitacoes();
  const decidir = useDecidirSolicitacao();
  const cancelar = useCancelarSolicitacao();
  const [recusando, setRecusando] = useState<LinhaSolicitacao | null>(null);
  const [motivo, setMotivo] = useState('');

  function falhou(e: unknown) {
    Alert.alert('Não foi possível', mensagemDoErro(e));
  }

  return (
    <TelaModulo
      titulo="Solicitações"
      subtitulo={data?.titulo ?? 'Metas aguardando aprovação'}
      carregando={isPending}
      erro={data ? undefined : error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => abrirNoPortal('/impulso/metas/solicitacoes/')} />}>
      {data ? (
        <>
          {data.pendentes.length ? (
            data.pendentes.map((s) => (
              <Cartao key={s.id} onPress={() => router.push(`/modulo/impulso/${s.id}` as Href)} acessibilidade={s.titulo} style={{ padding: 16, gap: 10 }}>
                <View className="flex-row flex-wrap gap-2">
                  <Selo texto={s.decide_aqui ? 'Você decide' : 'Aguardando'} cor={s.decide_aqui ? estado.alerta : estado.info} />
                  <Selo texto={s.prioridade_nome} cor={COR_PRIORIDADE_META[s.prioridade]} ponto={false} />
                  {s.duplicada_de ? <Selo texto="Pedido de cópia" cor="#8B5CF6" ponto={false} /> : null}
                </View>
                <Texto variante="corpoForte">{s.titulo}</Texto>
                <Texto variante="legenda" tom="suave">
                  {[
                    s.colaborador ? `Para ${s.colaborador.nome}` : null,
                    s.solicitada_por && s.solicitada_por.id !== s.colaborador?.id ? `pedida por ${s.solicitada_por.nome}` : null,
                    s.gestor ? `aprova: ${s.gestor.nome}` : null,
                    s.prazo ? `prazo ${dataCurta(s.prazo)}` : null,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </Texto>
                {s.decide_aqui ? (
                  <View className="flex-row gap-2">
                    <Botao
                      titulo="Aprovar"
                      icone="checkmark"
                      tamanho="sm"
                      style={{ flex: 1 }}
                      carregando={decidir.isPending && decidir.variables?.id === s.id && decidir.variables.decisao === 'aprovar'}
                      onPress={() => decidir.mutate({ id: s.id, decisao: 'aprovar' }, { onError: falhou })}
                    />
                    <Botao titulo="Recusar" icone="close" variante="secundario" tamanho="sm" style={{ flex: 1 }} onPress={() => setRecusando(s)} />
                  </View>
                ) : null}
                {s.pode_cancelar ? (
                  <Botao
                    titulo="Cancelar o pedido"
                    icone="close-circle-outline"
                    variante="secundario"
                    tamanho="sm"
                    carregando={cancelar.isPending && cancelar.variables === s.id}
                    onPress={() =>
                      Alert.alert('Cancelar o pedido?', 'A solicitação some e o gestor é avisado.', [
                        { text: 'Voltar', style: 'cancel' },
                        { text: 'Cancelar pedido', style: 'destructive', onPress: () => cancelar.mutate(s.id, { onError: falhou }) },
                      ])
                    }
                  />
                ) : null}
              </Cartao>
            ))
          ) : (
            <EstadoVazio icone="checkmark-done-circle-outline" titulo="Nada aguardando" texto={data.is_gestor ? 'Nenhuma solicitação para você decidir agora.' : 'Você não tem pedidos aguardando o gestor.'} />
          )}

          {data.recusadas.length ? (
            <View className="gap-3">
              <Texto variante="rotulo" tom="suave">
                Recusadas recentemente
              </Texto>
              {data.recusadas.map((s) => (
                <Cartao key={s.id} onPress={() => router.push(`/modulo/impulso/${s.id}` as Href)} acessibilidade={s.titulo} style={{ padding: 14, gap: 4 }}>
                  <Texto variante="corpoForte">{s.titulo}</Texto>
                  <Texto variante="legenda" tom="suave">
                    {[s.colaborador?.nome, s.decidida_por ? `recusada por ${s.decidida_por.nome}` : null, s.decidida_em ? tempoRelativo(s.decidida_em) : null].filter(Boolean).join(' · ')}
                  </Texto>
                  {s.motivo_recusa ? (
                    <Texto variante="legenda" tom="perigo">
                      {`Motivo: ${s.motivo_recusa}`}
                    </Texto>
                  ) : null}
                </Cartao>
              ))}
            </View>
          ) : null}
        </>
      ) : null}

      <Folha
        aberta={!!recusando}
        titulo="Recusar a solicitação"
        aoFechar={() => {
          setRecusando(null);
          setMotivo('');
        }}>
        <Texto variante="legenda" tom="suave">
          {recusando?.titulo ?? ''}
        </Texto>
        <Campo rotulo="Motivo (opcional)" placeholder="Ex.: já existe uma meta parecida neste mês" value={motivo} onChangeText={setMotivo} />
        <Botao
          titulo="Confirmar recusa"
          variante="perigo"
          carregando={decidir.isPending}
          onPress={() =>
            recusando &&
            decidir.mutate(
              { id: recusando.id, decisao: 'recusar', motivo: motivo.trim() },
              {
                onSuccess: () => {
                  setRecusando(null);
                  setMotivo('');
                },
                onError: falhou,
              },
            )
          }
        />
      </Folha>
    </TelaModulo>
  );
}
