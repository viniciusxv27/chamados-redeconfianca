import { useState } from 'react';
import { ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { dataCurta } from '@/components/modulos/rotina_adm/pecas';
import { Botao, BotaoIcone, Cartao, Chip, EstadoVazio, Icone, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useAgendaRotina } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import { abrirNoPortal } from '@/utils/links';

/** Agenda semanal (Rotina Gerencial) da central: a de quem vê; Gestor olha a de outra pessoa. */
export default function AgendaSemanal() {
  const cores = useCores();
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [semana, setSemana] = useState<string | null>(null);
  const [dia, setDia] = useState<number | null>(null);
  const { data: d, isPending, isError, error, refetch, isRefetching } = useAgendaRotina(pessoa, semana);
  const a = d?.agenda;
  const foco = dia ?? a?.foco ?? 0;
  const doDia = a?.dias[Math.min(foco, (a?.dias.length ?? 1) - 1)];

  function trocarSemana(nova: string) {
    setSemana(nova);
    setDia(null);
  }

  return (
    <TelaModulo
      titulo="Agenda semanal"
      subtitulo={d ? `${d.propria ? 'Sua Rotina ADM' : d.pessoa.nome}${a ? ` · ${a.feitas} de ${a.total} concluída(s)` : ''}` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {d ? (
        <>
          {d.gestor && d.pessoas ? (
            <Seletor
              rotulo="Pessoa"
              placeholder="Escolha quem"
              itens={[{ id: 0, nome: 'Eu' }, ...d.pessoas]}
              valor={pessoa ?? 0}
              aoEscolher={(id) => {
                setPessoa(id || null);
                setDia(null);
              }}
            />
          ) : null}
          <View className="flex-row items-center justify-between gap-2">
            <BotaoIcone icone="chevron-back" rotulo="Semana anterior" onPress={() => trocarSemana(d.semana_anterior)} />
            <View className="flex-1 items-center">
              <Texto variante="corpoForte">{a ? `${dataCurta(a.inicio)} a ${dataCurta(a.fim)}` : `Semana de ${dataCurta(d.segunda)}`}</Texto>
              {!d.semana_atual ? (
                <Texto variante="legenda" tom="marca" onPress={() => trocarSemana('')}>
                  Voltar para esta semana
                </Texto>
              ) : null}
            </View>
            <BotaoIcone icone="chevron-forward" rotulo="Próxima semana" onPress={() => trocarSemana(d.semana_seguinte)} />
          </View>
          {a ? (
            <>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                {a.dias.map((x, i) => (
                  <Chip key={x.data} rotulo={`${x.curto} ${dataCurta(x.data)}${x.hoje ? ' · hoje' : ''}`} ativo={i === foco} onPress={() => setDia(i)} />
                ))}
              </ScrollView>
              {doDia && doDia.itens.length ? (
                <View className="gap-2">
                  {doDia.itens.map((i) => (
                    <Cartao key={i.id} style={{ padding: 14, flexDirection: 'row', gap: 12, borderLeftWidth: 4, borderLeftColor: i.cor }}>
                      <View className="flex-1 gap-1">
                        <Texto variante="legenda" tom="fraco">
                          {i.inicio}–{i.fim} · {i.categoria}
                        </Texto>
                        <Texto variante="corpoForte">{i.titulo}</Texto>
                        {i.descricao ? (
                          <Texto variante="legenda" tom="suave" numberOfLines={3}>
                            {i.descricao}
                          </Texto>
                        ) : null}
                      </View>
                      <Icone
                        nome={i.feita ? 'checkmark-circle' : i.perdida ? 'close-circle-outline' : 'ellipse-outline'}
                        tamanho={24}
                        cor={i.feita ? estado.sucesso : i.perdida ? estado.perigo : cores.texto3}
                      />
                    </Cartao>
                  ))}
                </View>
              ) : (
                <EstadoVazio icone="sunny-outline" titulo="Nada neste dia" />
              )}
            </>
          ) : (
            <EstadoVazio icone="calendar-outline" titulo="Sem Rotina ADM ativa" texto={d.propria ? 'Você ainda não tem rotina ativa.' : `${d.pessoa.nome} não tem rotina ativa.`} />
          )}
          {d.propria ? <Botao titulo="Abrir minha Rotina ADM" icone="open-outline" variante="secundario" onPress={() => void abrirNoPortal(d.url_rotina, 'Minha Rotina')} /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
