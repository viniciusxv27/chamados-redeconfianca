import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { avisarErro, BarraProgresso, detalheDoItem, ir, LinhaCheck, numero } from '@/components/modulos/rotina_adm/pecas';
import { Botao, Cartao, EstadoVazio, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCentral, useMarcarItem } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import type { LinhaChecklist } from '@/services/modulos/rotina_adm';

/** Check-list diário da loja: marca conforme for fazendo (a mesma rota da web, checklist_marcar). */
export default function ChecklistDoDia() {
  const cores = useCores();
  const { loja } = useLocalSearchParams<{ loja?: string }>();
  const { data: d, isPending, isError, error, refetch, isRefetching } = useCentral(numero(loja));
  const marcar = useMarcarItem();
  // Marcação na hora (antes da resposta), como a web pinta o item ao tocar.
  const [local, setLocal] = useState<Record<number, boolean>>({});
  const itens = (d?.checklist ?? []).map((l) => (l.id in local ? { ...l, feito: local[l.id] } : l));
  const feitos = itens.filter((l) => l.feito).length;

  function alternar(l: LinhaChecklist) {
    const feito = !l.feito;
    setLocal((x) => ({ ...x, [l.id]: feito }));
    marcar.mutate(
      { id: l.id, feito },
      {
        onError: (e) => avisarErro(e, 'Não deu para salvar'),
        onSettled: () =>
          setLocal((x) => {
            const resto = { ...x };
            delete resto[l.id];
            return resto;
          }),
      },
    );
  }

  return (
    <TelaModulo
      titulo="Check-list da loja"
      subtitulo={d?.loja ? `${d.loja.nome} · hoje` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {d ? (
        itens.length ? (
          <>
            <Cartao style={{ padding: 16, gap: 10 }}>
              <View className="flex-row items-center justify-between">
                <Texto variante="corpoForte">
                  {feitos} de {itens.length} feitos
                </Texto>
                <Texto variante="legenda" tom="suave">
                  {Math.round((feitos * 100) / itens.length)}%
                </Texto>
              </View>
              <BarraProgresso valor={(feitos * 100) / itens.length} cor={estado.sucesso} altura={8} />
            </Cartao>
            <Cartao style={{ paddingHorizontal: 16, paddingVertical: 4 }}>
              {itens.map((l, i) => (
                <View key={l.id} style={i ? { borderTopWidth: 1, borderTopColor: cores.bordaSuave } : undefined}>
                  <LinhaCheck
                    titulo={l.titulo}
                    feito={l.feito}
                    detalhe={detalheDoItem(l)}
                    atrasado={l.atrasado}
                    podeMarcar={d.pode_marcar}
                    carregando={marcar.isPending && marcar.variables?.id === l.id}
                    aoMarcar={() => alternar(l)}
                  />
                </View>
              ))}
            </Cartao>
            {!d.pode_marcar ? (
              <Texto variante="legenda" tom="fraco" className="text-center">
                Só a loja marca o próprio check-list.
              </Texto>
            ) : null}
          </>
        ) : (
          <EstadoVazio icone="list-outline" titulo="Nenhum item montado" texto={d.gestor ? 'Monte a lista da loja ou copie de outra.' : 'O gestor ainda não montou a lista.'} />
        )
      ) : null}
      {d?.gestor && d.loja ? <Botao titulo="Montar check-list" icone="create-outline" variante="secundario" onPress={() => ir('/modulo/rotina_adm/checklist-editar', { loja: d.loja?.id })} /> : null}
    </TelaModulo>
  );
}
