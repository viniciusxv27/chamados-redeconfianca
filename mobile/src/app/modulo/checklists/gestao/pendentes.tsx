import { type ReactNode, useState } from 'react';
import { View } from 'react-native';

import { confirmar, dataBr, PedirTexto, Resultado } from '@/components/modulos/checklists/gestao';
import { TelaModulo } from '@/components/modulos/comum';
import { Botao, Cartao, Entrada, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoGestao, usePendentes } from '@/hooks/modulos/checklists';
import { mensagemDoErro } from '@/services/api';
import { checklists, type Pendente } from '@/services/modulos/checklists';
import { dataHora } from '@/utils/formatar';

const COR = { pending: estado.alerta, approved: estado.sucesso, rejected: estado.perigo } as const;

function quando(p: Pendente) {
  if (p.agenda === 'custom') return `${p.datas.length} data${p.datas.length === 1 ? '' : 's'}: ${p.datas.slice(0, 4).map(dataBr).join(', ')}${p.datas.length > 4 ? '…' : ''}`;
  return `${p.agenda_nome} · ${dataBr(p.inicio)} a ${dataBr(p.fim)}`;
}

/** Atribuições pedidas por quem precisa de aprovação (admin_pending_assignments da web). */
export default function AtribuicoesPendentes() {
  const { data, isPending, isError, error, refetch, isRefetching } = usePendentes();
  const [rejeitar, setRejeitar] = useState<Pendente | 'todas' | null>(null);
  const decidir = useAcaoGestao(({ id, acao, motivo }: { id: number | 'todas'; acao: 'aprovar' | 'reprovar'; motivo?: string }) => checklists.decidirPendente(id, acao, motivo));

  return (
    <TelaModulo
      titulo="Atribuições pendentes"
      subtitulo={data ? `${data.pendentes.length} esperando aprovação` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {data ? (
        <>
          {decidir.isSuccess ? <Resultado texto={decidir.data.mensagem} /> : null}
          {decidir.isError ? <Resultado texto={mensagemDoErro(decidir.error)} erro /> : null}
          {data.pode_decidir && data.pendentes.length > 1 ? (
            <View className="flex-row gap-3">
              <View className="flex-1">
                <Botao
                  titulo="Aprovar todas"
                  icone="checkmark-done"
                  tamanho="sm"
                  onPress={() => confirmar('Aprovar todas?', `As ${data.pendentes.length} atribuições viram checklists de verdade.`, 'Aprovar', () => decidir.mutate({ id: 'todas', acao: 'aprovar' }))}
                />
              </View>
              <View className="flex-1">
                <Botao titulo="Rejeitar todas" icone="close" tamanho="sm" variante="secundario" onPress={() => setRejeitar('todas')} />
              </View>
            </View>
          ) : null}
          {!data.pendentes.length ? <Texto tom="suave" className="text-center">Nenhuma atribuição esperando.</Texto> : null}
          {data.pendentes.map((p, i) => (
            <Entrada key={p.id} indice={i < 8 ? i : 0}>
              <CartaoPendente p={p}>
                {data.pode_decidir ? (
                  <View className="flex-row gap-3">
                    <View className="flex-1">
                      <Botao
                        titulo="Aprovar"
                        icone="checkmark"
                        tamanho="sm"
                        carregando={decidir.isPending && decidir.variables?.id === p.id && decidir.variables.acao === 'aprovar'}
                        onPress={() => decidir.mutate({ id: p.id, acao: 'aprovar' })}
                      />
                    </View>
                    <View className="flex-1">
                      <Botao titulo="Rejeitar" icone="close" tamanho="sm" variante="secundario" onPress={() => setRejeitar(p)} />
                    </View>
                  </View>
                ) : null}
              </CartaoPendente>
            </Entrada>
          ))}
          {data.historico.length ? (
            <View className="gap-3">
              <Texto variante="rotulo" tom="fraco">
                Últimos 30 dias
              </Texto>
              {data.historico.map((p) => (
                <CartaoPendente key={p.id} p={p} />
              ))}
            </View>
          ) : null}
        </>
      ) : null}
      <PedirTexto
        aberto={rejeitar !== null}
        titulo={rejeitar === 'todas' ? 'Rejeitar todas' : 'Rejeitar atribuição'}
        botao="Rejeitar"
        aoFechar={() => setRejeitar(null)}
        aoConfirmar={(motivo) => {
          const alvo = rejeitar;
          setRejeitar(null);
          if (alvo) decidir.mutate({ id: alvo === 'todas' ? 'todas' : alvo.id, acao: 'reprovar', motivo });
        }}
      />
    </TelaModulo>
  );
}

function CartaoPendente({ p, children }: { p: Pendente; children?: ReactNode }) {
  return (
    <Cartao style={{ padding: 14, gap: 8 }}>
      <View className="flex-row items-start gap-2">
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={2}>
            {p.modelo.nome}
          </Texto>
          {p.modelo.setor ? (
            <Texto variante="legenda" tom="fraco">
              {p.modelo.setor}
            </Texto>
          ) : null}
        </View>
        <Selo texto={p.status_nome} cor={COR[p.status]} />
      </View>
      <Texto variante="legenda" tom="suave">{`Para ${p.para?.nome ?? '—'} · pedido por ${p.por?.nome ?? '—'}`}</Texto>
      <Texto variante="legenda" tom="suave">{`${quando(p)} · ${p.periodo_nome}`}</Texto>
      {p.decidido_por ? (
        <Texto variante="legenda" tom="fraco">{`${p.status === 'approved' ? 'Aprovada' : 'Rejeitada'} por ${p.decidido_por.nome} em ${dataHora(p.decidido_em)}`}</Texto>
      ) : null}
      {p.motivo ? (
        <Texto variante="legenda" tom="perigo">
          {p.motivo}
        </Texto>
      ) : null}
      {children}
    </Cartao>
  );
}
