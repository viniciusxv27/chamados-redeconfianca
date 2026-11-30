import { router, type Href } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { FolhaAjusteSolides } from '@/components/modulos/ponto/ajuste-solides';
import { AZUL_PONTO, Batidas, diaPorExtenso, Faixa, saldo } from '@/components/modulos/ponto/pecas';
import { LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { Botao, Cartao, Entrada, EstadoVazio, Selo, Segmentado, Texto } from '@/components/ui';
import { estado, fontes } from '@/constants/theme';
import { useCancelarAjusteSolides, useMarcacoes, useOpcoesAjuste } from '@/hooks/modulos/ponto';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { AjusteSolides, DiaPonto } from '@/services/modulos/ponto';
import { tempoRelativo } from '@/utils/formatar';

type Recorte = 'semana' | 'periodo';

const COR_AJUSTE: Record<AjusteSolides['status'], string> = {
  PENDENTE: estado.info,
  APLICADA: estado.sucesso,
  RECUSADA: estado.perigo,
  ERRO: estado.alerta,
  CANCELADA: '#6B7280',
};

/** Marcações do período (o mesmo recorte do "Meu ponto" do portal: semana atual + 28 dias). */
export default function MarcacoesDoPeriodo() {
  const { data, isPending, isError, error, refetch, isRefetching } = useMarcacoes();
  const [recorte, setRecorte] = useState<Recorte>('semana');
  const ligado = !!data?.ajustes_solides.ligado;
  const opcoes = useOpcoesAjuste(ligado);
  const [ajustar, setAjustar] = useState<DiaPonto | null>(null);
  const dias = (data?.dias ?? []).filter((d) => recorte === 'periodo' || d.dia >= (data?.inicio_semana ?? ''));
  const totais = recorte === 'semana' ? data?.semana : data?.periodo;

  return (
    <TelaModulo titulo="Marcações" subtitulo="Meu ponto" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          {data.erro ? <Faixa icone="alert-circle-outline" texto={`O ponto não respondeu: ${data.erro}`} cor={estado.perigo} /> : null}
          {!data.vinculado ? <Faixa icone="link-outline" texto="Seu usuário ainda não está ligado ao ponto da Sólides. Fale com o RH." cor={estado.alerta} /> : null}
          <Segmentado
            opcoes={[
              { valor: 'semana', rotulo: 'Esta semana' },
              { valor: 'periodo', rotulo: 'Últimos 28 dias' },
            ]}
            valor={recorte}
            aoMudar={setRecorte}
          />
          {totais ? (
            <Cartao style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
              <LinhaValor rotulo="Trabalhado" valor={totais.feito ?? '—'} destaque />
              {totais.previsto ? <LinhaValor rotulo="Previsto (sem contar hoje)" valor={totais.previsto} /> : null}
              {totais.diferenca_segundos != null ? (
                <LinhaValor rotulo="Saldo" valor={saldo(totais.diferenca_segundos)} destaque cor={totais.diferenca_segundos < 0 ? estado.perigo : estado.sucesso} />
              ) : null}
              {data.jornada ? <LinhaValor rotulo="Jornada" valor={`${data.jornada.nome} · ${data.jornada.horas_semana}h/sem.`} /> : null}
            </Cartao>
          ) : null}

          {data.ajustes_solides.ligado && data.ajustes_solides.pedidos.length ? <PedidosSolides pedidos={data.ajustes_solides.pedidos} /> : null}

          {dias.length ? (
            dias.map((d, i) => (
              <Entrada key={d.dia} indice={i < 8 ? i : 0}>
                <Dia dia={d} hoje={d.dia === data.hoje} aoAjustarSolides={ligado && opcoes.data?.ligado ? () => setAjustar(d) : undefined} />
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="calendar-outline" titulo="Sem dias para mostrar" />
          )}
          {ajustar && opcoes.data ? (
            <FolhaAjusteSolides
              aberta
              dia={ajustar.dia}
              eventos={ajustar.eventos}
              justificativas={opcoes.data.justificativas}
              tipos={opcoes.data.tipos}
              aoFechar={() => setAjustar(null)}
              aoConcluir={(msg) => Alert.alert('Ajuste de ponto', msg)}
            />
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

function Dia({ dia, hoje, aoAjustarSolides }: { dia: DiaPonto; hoje: boolean; aoAjustarSolides?: () => void }) {
  const cores = useCores();
  const negativo = (dia.diferenca_segundos ?? 0) < 0 && !hoje;
  return (
    <Cartao style={{ padding: 14, gap: 10, opacity: dia.sem_marcacao && dia.fim_de_semana ? 0.7 : 1 }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="corpoForte" className="flex-1" style={{ textTransform: 'capitalize' }}>
          {hoje ? 'Hoje' : diaPorExtenso(dia.dia)}
        </Texto>
        <Texto variante="corpoForte" style={{ fontVariant: ['tabular-nums'] }}>
          {dia.horas}
        </Texto>
      </View>
      <Batidas eventos={dia.eventos} vazio={dia.fim_de_semana ? 'Fim de semana' : 'Sem batidas'} />
      <View className="flex-row flex-wrap items-center gap-2">
        {dia.aberto ? <Selo texto="Saída em aberto" cor={estado.alerta} /> : null}
        {dia.previsto ? (
          <Texto variante="legenda" tom="fraco">
            Previsto {dia.previsto}
          </Texto>
        ) : null}
        {dia.diferenca_segundos != null && !hoje && dia.previsto ? (
          <Texto variante="legenda" style={{ color: negativo ? estado.perigo : estado.sucesso, fontFamily: fontes.seminegrito }}>
            {saldo(dia.diferenca_segundos)}
          </Texto>
        ) : null}
        <View className="ml-auto flex-row gap-1">
          {aoAjustarSolides ? (
            <Botao titulo="Ajustar na Sólides" tamanho="sm" variante="fantasma" icone="swap-horizontal-outline" larguraTotal={false} onPress={aoAjustarSolides} />
          ) : null}
          <Botao
            titulo={aoAjustarSolides ? 'Pedir ao DP' : 'Pedir ajuste'}
            tamanho="sm"
            variante="fantasma"
            icone="create-outline"
            larguraTotal={false}
            onPress={() => router.push({ pathname: '/modulo/ponto/nova', params: { tipo: 'AJUSTE', data: dia.dia } } as unknown as Href)}
          />
        </View>
      </View>
      {dia.eventos.some((e) => e.editado) ? (
        <Texto variante="legenda" style={{ color: cores.texto3 }}>
          Batida com lápis: editada na Sólides.
        </Texto>
      ) : null}
    </Cartao>
  );
}

/** Pedidos de ajuste feitos pelo portal para a Sólides (só aparecem com a função ligada). */
function PedidosSolides({ pedidos }: { pedidos: AjusteSolides[] }) {
  const cancelar = useCancelarAjusteSolides();
  function confirmar(p: AjusteSolides) {
    Alert.alert('Cancelar o pedido?', `${p.tipo_nome} em ${diaPorExtenso(p.dia)} (${p.resumo}).`, [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Cancelar pedido',
        style: 'destructive',
        onPress: () => cancelar.mutate(p.id, { onError: (e) => Alert.alert('Não deu para cancelar', mensagemDoErro(e)) }),
      },
    ]);
  }
  return (
    <Cartao style={{ padding: 16, gap: 12 }}>
      <Texto variante="rotulo" tom="suave">
        Pedidos de ajuste na Sólides
      </Texto>
      {pedidos.map((p) => (
        <View key={p.id} className="gap-1.5">
          <View className="flex-row items-center gap-2">
            <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
              {p.tipo_nome} · {p.resumo}
            </Texto>
            <Selo texto={p.status_nome} cor={COR_AJUSTE[p.status] ?? AZUL_PONTO} />
          </View>
          <Texto variante="legenda" tom="fraco">
            {diaPorExtenso(p.dia)} · pedido {tempoRelativo(p.criado_em)}
          </Texto>
          {p.resposta ? (
            <Texto variante="legenda" tom="suave">
              Resposta: {p.resposta}
            </Texto>
          ) : null}
          {p.pode_cancelar ? (
            <Botao titulo="Cancelar pedido" tamanho="sm" variante="secundario" larguraTotal={false} carregando={cancelar.isPending && cancelar.variables === p.id} onPress={() => confirmar(p)} />
          ) : null}
        </View>
      ))}
    </Cartao>
  );
}
