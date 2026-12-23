/** Ponto da equipe no dia (/ponto/equipe/ do portal): quem está trabalhando, em intervalo, encerrou ou não bateu. */
import { useState } from 'react';
import { View } from 'react-native';

import { NavegaPeriodo, Numero, SeletorTexto } from '@/components/modulos/ponto/gestao';
import { AZUL_PONTO, Batidas, diaPorExtenso, Faixa, isoDoDia, somarDias } from '@/components/modulos/ponto/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { NomeColaborador } from '@/components/modulos/usuarios/nome-colaborador';
import { Cartao, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useEquipe } from '@/hooks/modulos/ponto';
import type { PessoaEquipe } from '@/services/modulos/ponto';

const COR: Record<string, string> = { TRABALHANDO: estado.sucesso, EM_INTERVALO: estado.alerta, ENCERRADO: AZUL_PONTO, SEM_ENTRADA: '#6B7280' };

export default function EquipeDoDia() {
  const hoje = isoDoDia(new Date());
  const [dia, setDia] = useState(hoje);
  const [setor, setSetor] = useState('');
  const { data, isPending, isError, error, refetch, isRefetching } = useEquipe(dia, setor);

  return (
    <TelaModulo titulo="Ponto da equipe" subtitulo="Quem bateu ponto no dia" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      <NavegaPeriodo rotulo={dia === hoje ? 'Hoje' : diaPorExtenso(dia)} aoVoltar={() => setDia(somarDias(dia, -1))} aoAvancar={() => setDia(somarDias(dia, 1))} podeAvancar={dia < hoje} />
      {data ? (
        <>
          {data.setores.length > 1 ? <SeletorTexto rotulo="Setor" opcoes={data.setores} valor={setor} aoEscolher={setSetor} todos="Todos os setores" /> : null}
          {data.erro ? <Faixa icone="cloud-offline-outline" texto={`O Tangerino não respondeu: ${data.erro}`} cor={estado.perigo} /> : null}
          <View className="flex-row flex-wrap gap-3">
            <Numero rotulo="Trabalhando" valor={data.totais.trabalhando ?? 0} cor={estado.sucesso} />
            <Numero rotulo="Em intervalo" valor={data.totais.em_intervalo ?? 0} cor={estado.alerta} />
            <Numero rotulo="Encerraram" valor={data.totais.encerrado ?? 0} cor={AZUL_PONTO} />
            <Numero rotulo="Sem marcação" valor={data.totais.sem_marcacao ?? 0} />
          </View>
          {data.linhas.length ? (
            data.linhas.map((l, i) => (
              <Entrada key={l.employee_id} indice={i < 8 ? i : 0}>
                <Pessoa linha={l} />
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="people-outline" titulo="Ninguém bateu ponto" texto="Nenhuma marcação neste dia e setor." />
          )}
          {data.sem_marcacao.length ? (
            <Cartao style={{ padding: 16, gap: 8 }}>
              <Texto variante="rotulo" tom="suave">
                Sem marcação no dia ({data.sem_marcacao.length})
              </Texto>
              {data.sem_marcacao.map((l) => (
                <Texto key={l.employee_id} variante="legenda" tom="suave">
                  {l.nome}
                  {l.setor ? ` · ${l.setor}` : ''}
                </Texto>
              ))}
            </Cartao>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

function Pessoa({ linha }: { linha: PessoaEquipe }) {
  const cor = COR[linha.situacao ?? 'SEM_ENTRADA'] ?? '#6B7280';
  return (
    <Cartao style={{ padding: 14, gap: 8 }}>
      <View className="flex-row items-center gap-2">
        <View className="flex-1">
          <NomeColaborador id={linha.usuario_id} nome={linha.nome} variante="corpoForte" numberOfLines={1} />
          {linha.setor ? (
            <Texto variante="legenda" tom="fraco" numberOfLines={1}>
              {linha.setor}
            </Texto>
          ) : null}
        </View>
        <View className="items-end gap-1">
          {linha.rotulo ? <Selo texto={linha.rotulo} cor={cor} /> : null}
          <Texto variante="legenda" tom="suave" style={{ fontVariant: ['tabular-nums'] }}>
            {linha.trabalhado ?? '—'}
          </Texto>
        </View>
      </View>
      <Batidas eventos={linha.eventos} />
    </Cartao>
  );
}
