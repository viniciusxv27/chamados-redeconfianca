import { useState } from 'react';
import { View } from 'react-native';

import { confirmar, Resultado } from '@/components/modulos/checklists/gestao';
import { abrirExecucao, BarraProgresso, COR_STATUS, diaPorExtenso, isoDoDia, somarDias } from '@/components/modulos/checklists/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { Botao, BotaoIcone, Cartao, Entrada, Selo, Texto } from '@/components/ui';
import { useAcaoGestao, useDiaChecklists } from '@/hooks/modulos/checklists';
import { mensagemDoErro } from '@/services/api';
import { checklists, type ItemDia } from '@/services/modulos/checklists';

/** Todos os checklists de um dia (o calendário do painel web, api_get_day_checklists), com desatribuir. */
export default function DiaChecklists() {
  const [dia, setDia] = useState(() => isoDoDia(new Date()));
  const { data, isPending, isError, error, refetch, isRefetching } = useDiaChecklists(dia);
  const desatribuir = useAcaoGestao((id: number) => checklists.desatribuir(id));

  function tirar(i: ItemDia) {
    confirmar(
      'Desatribuir checklist?',
      `"${i.checklist}" deixa de ser cobrado de ${i.responsavel} (o histórico fica). As execuções já criadas continuam.`,
      'Desatribuir',
      () => desatribuir.mutate(i.atribuicao_id),
      true,
    );
  }

  const manha = data?.itens.filter((i) => i.periodo === 'morning') ?? [];
  const tarde = data?.itens.filter((i) => i.periodo === 'afternoon') ?? [];

  return (
    <TelaModulo
      titulo="Checklists do dia"
      subtitulo={diaPorExtenso(dia, true)}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      <View className="flex-row items-center gap-2">
        <BotaoIcone icone="chevron-back" rotulo="Dia anterior" onPress={() => setDia(somarDias(dia, -1))} />
        <Texto variante="corpoForte" className="flex-1 text-center">
          {diaPorExtenso(dia, true)}
        </Texto>
        <BotaoIcone icone="chevron-forward" rotulo="Próximo dia" onPress={() => setDia(somarDias(dia, 1))} />
      </View>
      {desatribuir.isSuccess ? <Resultado texto={desatribuir.data.mensagem} /> : null}
      {desatribuir.isError ? <Resultado texto={mensagemDoErro(desatribuir.error)} erro /> : null}
      {data && !data.itens.length ? <Texto tom="suave" className="text-center">Nenhum checklist neste dia.</Texto> : null}
      {[
        { titulo: 'Manhã', itens: manha },
        { titulo: 'Tarde', itens: tarde },
      ].map((grupo) =>
        grupo.itens.length ? (
          <View key={grupo.titulo} className="gap-3">
            <Texto variante="rotulo" tom="fraco">{`${grupo.titulo} · ${grupo.itens.length}`}</Texto>
            {grupo.itens.map((i, n) => (
              <Entrada key={i.id} indice={n < 8 ? n : 0}>
                <Cartao onPress={() => abrirExecucao(i.id)} acessibilidade={`${i.checklist}, ${i.responsavel}`} style={{ padding: 14, gap: 10 }}>
                  <View className="flex-row items-start gap-2">
                    <View className="flex-1 gap-0.5">
                      <Texto variante="corpoForte" numberOfLines={2}>
                        {i.checklist}
                      </Texto>
                      <Texto variante="legenda" tom="suave" numberOfLines={1}>
                        {i.responsavel}
                      </Texto>
                      {i.atribuido_por ? (
                        <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                          {`Atribuído por ${i.atribuido_por}`}
                        </Texto>
                      ) : null}
                    </View>
                    <Selo texto={i.status_nome} cor={COR_STATUS[i.status] ?? '#6B7280'} />
                  </View>
                  <BarraProgresso valor={i.progresso} cor={COR_STATUS[i.status]} />
                  {i.pode_desatribuir ? (
                    <Botao titulo="Desatribuir" icone="person-remove-outline" variante="secundario" tamanho="sm" carregando={desatribuir.isPending && desatribuir.variables === i.atribuicao_id} onPress={() => tirar(i)} />
                  ) : null}
                </Cartao>
              </Entrada>
            ))}
          </View>
        ) : null,
      )}
    </TelaModulo>
  );
}
