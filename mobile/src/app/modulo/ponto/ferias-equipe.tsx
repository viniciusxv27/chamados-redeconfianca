/** Férias da equipe (/ferias/equipe/ do portal): quem está de férias, vencidas, vencendo e programadas. */
import { useState } from 'react';
import { View } from 'react-native';

import { Numero, SeletorTexto } from '@/components/modulos/ponto/gestao';
import { dataCurta, Faixa } from '@/components/modulos/ponto/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { Cartao, Entrada, EstadoVazio, Segmentado, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useFeriasEquipe } from '@/hooks/modulos/ponto';

type Filtro = 'todas' | 'em_gozo' | 'vencidas' | 'vencendo' | 'programadas';

export default function FeriasDaEquipe() {
  const [setor, setSetor] = useState('');
  const [filtro, setFiltro] = useState<Filtro>('todas');
  const { data, isPending, isError, error, refetch, isRefetching } = useFeriasEquipe(setor);
  const linhas = (data?.linhas ?? []).filter((l) =>
    filtro === 'em_gozo' ? !!l.em_gozo : filtro === 'vencidas' ? l.dias_vencidos > 0 : filtro === 'vencendo' ? l.vencendo.length > 0 : filtro === 'programadas' ? !!l.proxima : true,
  );

  return (
    <TelaModulo titulo="Férias da equipe" subtitulo="Saldo, vencimentos e programação" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          {data.erro ? <Faixa icone="cloud-offline-outline" texto={`O Tangerino não respondeu: ${data.erro}`} cor={estado.perigo} /> : null}
          <SeletorTexto rotulo="Setor" opcoes={data.setores} valor={setor} aoEscolher={setSetor} todos="Todos os setores" />
          <View className="flex-row flex-wrap gap-3">
            <Numero rotulo="Pessoas" valor={data.total_pessoas} />
            <Numero rotulo="De férias hoje" valor={data.em_gozo} cor="#14B8A6" />
            <Numero rotulo="Com férias vencidas" valor={data.vencidas} cor={data.vencidas ? estado.perigo : undefined} />
            <Numero rotulo="Vencendo" valor={data.vencendo} cor={data.vencendo ? estado.alerta : undefined} />
            <Numero rotulo="Programadas" valor={data.programadas} />
          </View>
          <Segmentado
            opcoes={[
              { valor: 'todas', rotulo: 'Todas' },
              { valor: 'em_gozo', rotulo: 'Hoje' },
              { valor: 'vencidas', rotulo: 'Vencidas' },
              { valor: 'vencendo', rotulo: 'Vencendo' },
              { valor: 'programadas', rotulo: 'Prog.' },
            ]}
            valor={filtro}
            aoMudar={setFiltro}
          />
          {linhas.length ? (
            linhas.map((l, i) => (
              <Entrada key={l.employee_id} indice={i < 8 ? i : 0}>
                <Cartao style={{ padding: 14, gap: 4 }}>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {l.nome}
                    </Texto>
                    {l.em_gozo ? <Selo texto="De férias" cor="#14B8A6" /> : null}
                    {l.dias_vencidos ? <Selo texto={`${l.dias_vencidos} d vencidos`} cor={estado.perigo} /> : null}
                  </View>
                  <Texto variante="legenda" tom="fraco">
                    {l.setor ?? 'Sem setor'} · saldo {l.saldo_total} dia(s)
                    {l.admissao ? ` · admissão ${dataCurta(l.admissao, true)}` : ''}
                  </Texto>
                  {l.em_gozo ? (
                    <Texto variante="legenda" tom="suave">
                      Em férias até {dataCurta(l.em_gozo.fim, true)}
                      {l.volta_em ? ` · volta ${dataCurta(l.volta_em, true)}` : ''}
                    </Texto>
                  ) : null}
                  {l.proxima ? (
                    <Texto variante="legenda" tom="suave">
                      Próximas: {dataCurta(l.proxima.inicio, true)} a {dataCurta(l.proxima.fim, true)} ({l.proxima.dias} dias)
                    </Texto>
                  ) : null}
                  {l.vencendo.map((v) => (
                    <Texto key={v.fim} variante="legenda" style={{ color: estado.alerta }}>
                      {v.saldo} dia(s) vencem em {dataCurta(v.fim, true)} ({v.dias} dias)
                    </Texto>
                  ))}
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="sunny-outline" titulo="Ninguém neste filtro" />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
