/**
 * Folha do mês ao vivo do Tangerino (/ponto/folhas/ do portal): o mês dia a dia, previsto × feito.
 * Quem administra o ponto escolhe a pessoa (a mesma regra da web).
 */
import { useState } from 'react';
import { View } from 'react-native';

import { NavegaPeriodo, NOMES_MES } from '@/components/modulos/ponto/gestao';
import { AZUL_PONTO, Batidas, diaPorExtenso, Faixa, saldo } from '@/components/modulos/ponto/pecas';
import { LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { Cartao, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useFolhaMes } from '@/hooks/modulos/ponto';

export default function FolhaDoMes() {
  const agora = new Date();
  const [ano, setAno] = useState(agora.getFullYear());
  const [mes, setMes] = useState(agora.getMonth() + 1);
  const [usuario, setUsuario] = useState<number | null>(null);
  const { data, isPending, isError, error, refetch, isRefetching } = useFolhaMes(ano, mes, usuario);
  const atual = ano === agora.getFullYear() && mes === agora.getMonth() + 1;

  function mover(delta: number) {
    const total = ano * 12 + (mes - 1) + delta;
    setAno(Math.floor(total / 12));
    setMes((total % 12) + 1);
  }

  return (
    <TelaModulo titulo="Folha do mês" subtitulo={data && !data.proprio ? data.alvo.nome : 'Ao vivo do Tangerino'} carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      <NavegaPeriodo rotulo={`${NOMES_MES[mes - 1]} de ${ano}`} aoVoltar={() => mover(-1)} aoAvancar={() => mover(1)} podeAvancar={!atual} />
      {data ? (
        <>
          {data.e_gestor && data.pessoas.length ? (
            <Seletor rotulo="Pessoa" placeholder="Eu mesmo" itens={data.pessoas.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.detalhe ?? undefined }))} valor={usuario} aoEscolher={setUsuario} />
          ) : null}
          {!data.vinculado ? <Faixa icone="link-outline" texto={`${data.proprio ? 'Seu usuário' : data.alvo.nome} ainda não está ligado ao ponto da Sólides.`} cor={estado.alerta} /> : null}
          {data.erro ? <Faixa icone="cloud-offline-outline" texto={`O Tangerino não respondeu: ${data.erro}`} cor={estado.perigo} /> : null}
          {data.totais ? (
            <Cartao style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
              <LinhaValor rotulo="Trabalhado no mês" valor={data.totais.feito ?? data.totais.total} destaque />
              {data.totais.previsto ? <LinhaValor rotulo="Previsto (sem contar hoje)" valor={data.totais.previsto} /> : null}
              {data.totais.diferenca_segundos != null ? (
                <LinhaValor rotulo="Saldo" valor={saldo(data.totais.diferenca_segundos)} destaque cor={data.totais.diferenca_segundos < 0 ? estado.perigo : estado.sucesso} />
              ) : null}
              <LinhaValor rotulo="Dias trabalhados" valor={String(data.dias_trabalhados)} />
              {data.dias_em_aberto ? <LinhaValor rotulo="Dias com saída em aberto" valor={String(data.dias_em_aberto)} cor={estado.alerta} /> : null}
              {data.jornada ? <LinhaValor rotulo="Jornada" valor={`${data.jornada.nome} · ${data.jornada.horas_semana}h/sem.`} /> : null}
            </Cartao>
          ) : null}
          {data.dias.length ? (
            data.dias.map((d, i) => (
              <Entrada key={d.dia} indice={i < 6 ? i : 0}>
                <Cartao style={{ padding: 14, gap: 8, opacity: d.sem_marcacao && d.fim_de_semana ? 0.7 : 1 }}>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="corpoForte" className="flex-1" style={{ textTransform: 'capitalize' }}>
                      {diaPorExtenso(d.dia)}
                    </Texto>
                    {d.aberto ? <Selo texto="Saída em aberto" cor={estado.alerta} /> : null}
                    <Texto variante="corpoForte" style={{ fontVariant: ['tabular-nums'], color: AZUL_PONTO }}>
                      {d.horas}
                    </Texto>
                  </View>
                  <Batidas eventos={d.eventos} vazio={d.fim_de_semana ? 'Fim de semana' : 'Sem batidas'} />
                  {d.previsto ? (
                    <Texto variante="legenda" tom="fraco">
                      Previsto {d.previsto}
                      {d.diferenca_segundos != null ? ` · ${saldo(d.diferenca_segundos)}` : ''}
                    </Texto>
                  ) : null}
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="calendar-outline" titulo={data.futuro ? 'Mês ainda não começou' : 'Sem dias para mostrar'} />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
