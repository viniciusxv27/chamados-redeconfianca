import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { abrirArquivo, TelaModulo } from '@/components/modulos/comum';
import { Aviso, avisar, confirmar, corDaSituacaoCarrinho, Folha, QuadroTrava, Secao } from '@/components/modulos/contestacao/pecas';
import { Botao, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { chavesContestacao, useCarrinho, useLimparCarrinho, useRemoverDoCarrinho } from '@/hooks/modulos/contestacao';
import { ErroApi, mensagemDoErro } from '@/services/api';
import { contestacao, type Conferencia, type ItemCarrinho } from '@/services/modulos/contestacao';
import { reais } from '@/utils/dinheiro';
import { useQueryClient } from '@tanstack/react-query';

type Problema = { id: number; situacao: string; rotulo: string };
type Etapa = { fase: 'conferido'; conferencia: Conferencia } | { fase: 'enviando'; feitos: number; total: number } | { fase: 'feito'; criadas: number[]; problemas: Problema[] };

/** Tenta de novo só o que é de conexão/servidor (o 4xx é resposta, não falha). */
async function comTentativas<T>(fn: () => Promise<T>, vezes = 3): Promise<T> {
  let ultimo: unknown;
  for (let i = 0; i < vezes; i++) {
    try {
      return await fn();
    } catch (erro) {
      ultimo = erro;
      const deRede = erro instanceof ErroApi ? erro.semConexao || erro.status >= 500 : true;
      if (!deRede) break;
      await new Promise((ok) => setTimeout(ok, 800 * (i + 1)));
    }
  }
  throw ultimo;
}

/**
 * Carrinho da contestação: o que vai e o que fica (com o motivo), a conferência no servidor antes
 * de enviar e o envio em pedaços de 5 (3 tentativas por pedaço). Só sai do carrinho o que virou
 * contestação; pedaço que falhou é reconferido (o que o servidor criou vira "já contestada").
 * Com ?loja=1 é o envio do gerente: as Sim prontas da loja inteira, de qualquer carrinho.
 */
export default function Carrinho() {
  const { loja } = useLocalSearchParams<{ loja?: string }>();
  const daLoja = loja === '1';
  const consulta = useCarrinho();
  const cliente = useQueryClient();
  const remover = useRemoverDoCarrinho();
  const limpar = useLimparCarrinho();
  const [etapa, setEtapa] = useState<Etapa | null>(null);
  const [conferindo, setConferindo] = useState(false);
  const c = consulta.data;

  async function conferir() {
    setConferindo(true);
    try {
      const conferencia = await comTentativas(() => contestacao.conferir(daLoja ? { loja: true } : {}), 2);
      setEtapa({ fase: 'conferido', conferencia });
    } catch (erro) {
      Alert.alert('Não deu para conferir', mensagemDoErro(erro));
    } finally {
      setConferindo(false);
    }
  }

  async function enviar(conferencia: Conferencia) {
    const ids = conferencia.prontas;
    const lote = Math.max(1, conferencia.lote || 5);
    const criadas: number[] = [];
    const problemas: Problema[] = conferencia.itens.filter((i) => i.situacao !== 'pronta').map((i) => ({ id: i.id, situacao: i.situacao, rotulo: i.situacao_rotulo }));
    setEtapa({ fase: 'enviando', feitos: 0, total: ids.length });
    for (let i = 0; i < ids.length; i += lote) {
      const pedaco = ids.slice(i, i + lote);
      try {
        const r = await comTentativas(() => contestacao.enviar(pedaco));
        criadas.push(...r.criadas);
        r.ignoradas.forEach((x) => problemas.push({ id: x.id, situacao: x.motivo, rotulo: x.motivo_rotulo }));
      } catch {
        pedaco.forEach((id) => problemas.push({ id, situacao: 'falhou', rotulo: 'Não chegou ao servidor: confira e tente de novo' }));
      }
      setEtapa({ fase: 'enviando', feitos: Math.min(i + lote, ids.length), total: ids.length });
    }
    // "Deu erro mas chegou": o pedaço que falhou é reconferido; o que já está contestado conta como enviado.
    const falhados = problemas.filter((p) => p.situacao === 'falhou').map((p) => p.id);
    if (falhados.length) {
      try {
        const recheque = await contestacao.conferir({ ids: falhados });
        for (const item of recheque.itens) {
          const alvo = problemas.find((p) => p.id === item.id);
          if (alvo) Object.assign(alvo, { situacao: item.situacao, rotulo: item.situacao_rotulo });
          if (item.situacao === 'ja_contestada') criadas.push(item.id);
        }
      } catch {
        // Sem recheque: os itens continuam no carrinho, que é o lado seguro.
      }
    }
    setEtapa({ fase: 'feito', criadas, problemas: problemas.filter((p) => !criadas.includes(p.id)) });
    void cliente.invalidateQueries({ queryKey: chavesContestacao.tudo });
  }

  async function tirar(item: ItemCarrinho) {
    if (await confirmar('Tirar do carrinho', `Tirar a venda de ${item.summary.vendedor} (${item.summary.valor}) do carrinho?`, 'Tirar', true)) {
      void avisar(remover.mutateAsync(item.exclusion_id), 'Venda tirada do carrinho.');
    }
  }

  return (
    <TelaModulo
      titulo={daLoja ? 'Enviar da loja' : 'Carrinho'}
      subtitulo="Contestação"
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}>
      {c ? (
        <>
          {c.janela.bloqueada ? <Aviso texto="O prazo do ciclo acabou: o envio está fechado até a próxima sincronização." cor={estado.perigo} icone="lock-closed-outline" /> : null}
          {c.removidos_por_ja_contestada ? <Aviso texto={`${c.removidos_por_ja_contestada} venda(s) saíram do carrinho porque já viraram contestação.`} cor={estado.info} /> : null}
          {c.removidos_por_nao ? <Aviso texto={`${c.removidos_por_nao} venda(s) saíram do carrinho porque foram respondidas como Não.`} cor={estado.info} /> : null}
          <Cartao style={{ padding: 16, gap: 6 }}>
            <Texto variante="corpoForte">
              {c.balanco.enviadas} viraram contestação neste ciclo ({reais(c.balanco.valor_enviado)})
            </Texto>
            <Texto variante="legenda" tom="suave">
              {c.resumo.total ? `${c.resumo.prontas} vão ser enviadas · ${c.resumo.total - c.resumo.prontas} ficam no carrinho` : 'Seu carrinho está vazio.'}
            </Texto>
            {c.resumo.paradas_detalhe.map((p) => (
              <Texto key={p.situacao} variante="legenda" tom="suave">
                {p.quantas} · {p.rotulo}
              </Texto>
            ))}
          </Cartao>

          {daLoja ? (
            <Aviso texto="Envio da loja: vão as vendas com Sim pronto (motivo e evidência) de qualquer carrinho da loja. Loja com venda sem resposta fica travada." cor={estado.info} />
          ) : null}

          {c.pode_enviar && !c.janela.bloqueada && (daLoja || c.resumo.total > 0) ? (
            <Botao titulo="Conferir e enviar" icone="shield-checkmark-outline" carregando={conferindo} onPress={() => void conferir()} />
          ) : null}

          <Secao
            titulo={`NO SEU CARRINHO (${c.itens.length})`}
            direita={
              c.itens.length ? (
                <Botao
                  titulo="Limpar"
                  variante="fantasma"
                  tamanho="sm"
                  larguraTotal={false}
                  onPress={async () => {
                    if (await confirmar('Limpar o carrinho', 'Tira todas as vendas do seu carrinho (motivo e evidência somem).', 'Limpar', true)) void avisar(limpar.mutateAsync(), 'Carrinho limpo.');
                  }}
                />
              ) : undefined
            }>
            {c.itens.map((item) => (
              <Cartao key={item.exclusion_id} onPress={() => router.push(`/modulo/contestacao/venda/${item.exclusion_id}` as Href)} style={{ padding: 14, gap: 8 }}>
                <View className="flex-row items-start justify-between gap-2">
                  <View className="flex-1 gap-0.5">
                    <Texto variante="corpoForte" numberOfLines={1}>
                      {item.summary.vendedor}
                    </Texto>
                    <Texto variante="legenda" tom="suave" numberOfLines={1}>
                      {item.summary.filial} · {item.summary.produto}
                    </Texto>
                  </View>
                  <Texto variante="corpoForte">{item.summary.valor}</Texto>
                </View>
                <Selo texto={item.situacao === 'pronta' ? 'Vai ser enviada' : `Fica no carrinho: ${item.situacao_rotulo}`} cor={corDaSituacaoCarrinho(item.situacao)} />
                {item.ja_enviada ? <Selo texto={`Já contestada em ${item.ja_enviada.em} · ${item.ja_enviada.status}`} cor={estado.info} ponto={false} /> : null}
                {item.reason ? (
                  <Texto variante="legenda" tom="suave" numberOfLines={2}>
                    {item.reason}
                  </Texto>
                ) : null}
                <View className="flex-row gap-2">
                  {item.evidencia ? <Botao titulo="Evidência" icone="attach-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirArquivo(item.evidencia!, item.attachment_name)} /> : null}
                  <Botao titulo="Tirar" icone="trash-outline" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => void tirar(item)} />
                </View>
              </Cartao>
            ))}
          </Secao>
        </>
      ) : null}

      <Folha aberta={etapa != null} titulo={etapa?.fase === 'feito' ? 'Resultado do envio' : etapa?.fase === 'enviando' ? 'Enviando…' : 'Conferência do pedido'} aoFechar={() => (etapa?.fase === 'enviando' ? undefined : setEtapa(null))}>
        {etapa?.fase === 'conferido' ? <Conferido conferencia={etapa.conferencia} aoEnviar={() => void enviar(etapa.conferencia)} aoFechar={() => setEtapa(null)} /> : null}
        {etapa?.fase === 'enviando' ? (
          <Texto variante="corpo">
            Enviando: {etapa.feitos} de {etapa.total}. Não feche o app.
          </Texto>
        ) : null}
        {etapa?.fase === 'feito' ? (
          <>
            <Aviso texto={`${etapa.criadas.length} viraram contestação.${etapa.problemas.length ? ` ${etapa.problemas.length} ficaram no carrinho.` : ''}`} cor={etapa.problemas.length ? estado.alerta : estado.sucesso} icone="checkmark-done-outline" />
            {etapa.problemas.map((p) => (
              <Texto key={p.id} variante="legenda" tom="suave">
                Venda {p.id}: {p.rotulo}
              </Texto>
            ))}
            <Botao titulo="Fechar" onPress={() => setEtapa(null)} />
          </>
        ) : null}
      </Folha>
    </TelaModulo>
  );
}

function Conferido({ conferencia, aoEnviar, aoFechar }: { conferencia: Conferencia; aoEnviar: () => void; aoFechar: () => void }) {
  const prontas = conferencia.prontas.length;
  const faltam = conferencia.total - prontas;
  return (
    <>
      <Texto variante="corpo">
        {prontas} de {conferencia.total} prontas para enviar.{faltam > 0 ? ` ${faltam} ficam no carrinho até você resolver.` : ''}
      </Texto>
      {conferencia.trava ? <QuadroTrava trava={conferencia.trava} /> : null}
      {conferencia.itens.map((i) => (
        <View key={i.id} className="flex-row items-center gap-2">
          <Texto variante="legenda" className="flex-1" numberOfLines={1}>
            {i.vendedor || `Venda ${i.id}`} · {i.valor}
          </Texto>
          <Selo texto={i.situacao === 'pronta' ? 'Pronta' : i.situacao_rotulo} cor={corDaSituacaoCarrinho(i.situacao)} ponto={false} />
        </View>
      ))}
      {prontas ? <Botao titulo={`Enviar ${prontas}`} icone="paper-plane-outline" onPress={aoEnviar} /> : null}
      <Botao titulo="Voltar" variante="fantasma" onPress={aoFechar} />
    </>
  );
}
