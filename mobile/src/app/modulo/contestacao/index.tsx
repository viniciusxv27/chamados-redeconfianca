import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Pressable, View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { Atalho, Aviso, avisar, COR_CONTESTACAO, confirmar, corDoNao, FolhaTexto, irParaVendas, QuadroTrava, Secao } from '@/components/modulos/contestacao/pecas';
import { Botao, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useDeAcordoNoNao, useResumoContestacao } from '@/hooks/modulos/contestacao';
import { contestacaoGestao, type Nao, type Resumo } from '@/services/modulos/contestacao';
import { reais } from '@/utils/dinheiro';
import { dataHora, prazo } from '@/utils/formatar';

/**
 * Contestação: o topo do /contestacao/ — janela do ciclo, balanço (o que virou contestação e o que
 * ficou no carrinho, com o motivo), o painel da equipe (gerente: o que falta e a trava do envio; CN:
 * os Não para dar o de acordo) e o caminho para todas as funções do módulo.
 */
export default function Contestacao() {
  const consulta = useResumoContestacao();
  const r = consulta.data;
  return (
    <TelaModulo
      titulo="Contestação"
      subtitulo="Exclusões da Vivo"
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}
      esqueleto="painel">
      {r ? <Conteudo r={r} /> : null}
    </TelaModulo>
  );
}

function Conteudo({ r }: { r: Resumo }) {
  const p = r.permissoes;
  const e = r.equipe;
  const [sincronizando, setSincronizando] = useState(false);

  async function sincronizar(soAtualizar: boolean) {
    const ok = await confirmar(
      soAtualizar ? 'Atualizar a base' : 'Sincronizar a planilha',
      soAtualizar
        ? 'Atualiza as vendas do lote atual com a planilha nova, sem reabrir o ciclo.'
        : 'Cria um lote novo e reabre a contestação para a rede inteira (3 dias). Continuar?',
      soAtualizar ? 'Atualizar' : 'Sincronizar',
      !soAtualizar,
    );
    if (!ok) return;
    setSincronizando(true);
    await avisar(contestacaoGestao.sincronizar(soAtualizar));
    setSincronizando(false);
  }

  return (
    <>
      <JanelaDoCiclo r={r} />

      <Secao titulo="BALANÇO DO CICLO">
        <View className="flex-row flex-wrap gap-3">
          <Indicador rotulo="Viraram contestação" valor={String(r.balanco.enviadas)} detalhe={reais(r.balanco.valor_enviado)} icone="checkmark-done-outline" cor={estado.sucesso} />
          <Indicador
            rotulo="No carrinho"
            valor={String(r.balanco.no_carrinho)}
            detalhe={r.balanco.no_carrinho ? `${r.balanco.prontas} pronta(s) · ${r.balanco.paradas} parada(s)` : 'Vazio'}
            icone="cart-outline"
            cor={COR_CONTESTACAO}
          />
        </View>
        {r.balanco.paradas_detalhe.length ? (
          <Cartao style={{ padding: 14, gap: 6 }} onPress={() => router.push('/modulo/contestacao/carrinho' as Href)}>
            <Texto variante="legenda" tom="suave">
              Ficaram no carrinho:
            </Texto>
            {r.balanco.paradas_detalhe.map((pd) => (
              <Texto key={pd.rotulo} variante="legenda">
                {pd.quantas} · {pd.rotulo}
              </Texto>
            ))}
          </Cartao>
        ) : null}
      </Secao>

      {e.papel === 'cn' ? <PainelDoCN r={r} /> : null}
      {(e.papel === 'gerente' || e.papel === 'central') && e.lojas.length ? <PainelDaLoja r={r} /> : null}

      <Secao titulo="CONTESTAR">
        <Atalho icone="list-outline" titulo="Base do ciclo" texto={e.papel === 'cn' ? 'As suas vendas na base de exclusão' : 'Responda cada venda: Sim (motivo e evidência) ou Não'} rota="/modulo/contestacao/vendas" />
        {p.contestar ? <Atalho icone="cart-outline" titulo="Carrinho" texto="Conferir e enviar em pedaços de 5" rota="/modulo/contestacao/carrinho" numero={r.balanco.no_carrinho} /> : null}
        {p.minhas ? <Atalho icone="document-text-outline" titulo={e.papel === 'cn' ? 'Contestações das minhas vendas' : 'Contestações da loja'} texto="Situação, parecer do gestor e de acordo" rota="/modulo/contestacao/minhas" /> : null}
        {r.antigas ? <Atalho icone="time-outline" titulo="Contestações antigas" texto="Vendas de lotes anteriores (só conferência)" rota="/modulo/contestacao/vendas?antigas=1" /> : null}
        {p.valores ? (
          <Atalho icone="cash-outline" titulo="Contestação de valores" texto="BASE_PAGAMENTO: diferença entre o recebido e a receita" portal="/contestacao/valores/" numero={r.valores_divergentes} />
        ) : null}
      </Secao>

      {p.gerenciar ? (
        <Secao titulo="GESTÃO">
          <Atalho icone="shield-checkmark-outline" titulo="Gerenciar contestações" texto="Analisar, carrinho do gestor, pagar, reiniciar loja" rota="/modulo/contestacao/gestao" />
          <Atalho icone="bar-chart-outline" titulo="Dashboard e exportações" texto="Métricas do mês e os 3 CSVs" rota="/modulo/contestacao/gestao/dashboard" />
          <Atalho icone="reader-outline" titulo="Histórico" texto="Todas as ações nas contestações" rota="/modulo/contestacao/gestao/historico" />
          <Atalho icone="paper-plane-outline" titulo="Vendas a contestar com a Vivo" texto="As aprovadas como Aprovar e Contestar" portal="/contestacao/gerenciar/vendas-a-contestar-vivo/" />
          <Atalho icone="create-outline" titulo="Edição administrativa" texto="Editar todos os campos de uma contestação" portal="/contestacao/gerenciar/" />
          {p.gestores_globais ? <Atalho icone="people-outline" titulo="Gestores globais" texto="Quem gerencia todas as lojas" portal="/contestacao/gerenciar/" /> : null}
        </Secao>
      ) : null}

      {p.sincronizar || p.liberar_setor || p.resumo_whatsapp ? (
        <Secao titulo="CICLO">
          {p.liberar_setor ? <Atalho icone="lock-open-outline" titulo="Liberar setor" texto="Reabre a contestação de uma loja até uma data" portal="/contestacao/liberar-setor/" /> : null}
          {p.resumo_whatsapp ? <Atalho icone="logo-whatsapp" titulo="Resumo do ciclo no WhatsApp" texto="Quem recebe e o envio do resumo" portal="/contestacao/resumo-whatsapp/" /> : null}
          {p.sincronizar ? (
            <View className="flex-row gap-3">
              <Botao titulo="Sincronizar planilha" icone="sync-outline" variante="secundario" tamanho="sm" larguraTotal={false} carregando={sincronizando} onPress={() => void sincronizar(false)} />
              <Botao titulo="Atualizar sem reiniciar" icone="refresh-outline" variante="fantasma" tamanho="sm" larguraTotal={false} desativado={sincronizando} onPress={() => void sincronizar(true)} />
            </View>
          ) : null}
        </Secao>
      ) : null}
    </>
  );
}

function JanelaDoCiclo({ r }: { r: Resumo }) {
  const j = r.janela;
  if (!j.tem_sincronizacao) return <Aviso texto="A planilha ainda não foi sincronizada: não dá para contestar agora." cor={estado.perigo} icone="alert-circle-outline" />;
  if (j.bloqueada) return <Aviso texto="O prazo de contestação acabou. Novas contestações abrem na próxima sincronização ou quando o SUPERADMIN estender a data." cor={estado.perigo} icone="lock-closed-outline" />;
  const texto = j.liberacao_avulsa
    ? `Liberação da loja ${j.liberacao_avulsa.setor} até ${dataHora(j.liberacao_avulsa.prazo)}${j.liberacao_avulsa.motivo ? ` (${j.liberacao_avulsa.motivo})` : ''}.`
    : `Contestação aberta: faltam ${j.restante} (até ${dataHora(j.prazo)}).`;
  return <Aviso texto={texto} cor={estado.sucesso} icone="time-outline" />;
}

function PainelDaLoja({ r }: { r: Resumo }) {
  const e = r.equipe;
  return (
    <Secao titulo="LOJA NESTE CICLO">
      <Texto variante="legenda" tom="suave">
        Responda cada venda: Sim (motivo e evidência) vai para a contestação; Não (com justificativa) vai para o de acordo do CN, que tem {e.prazo_horas} h — depois fica de acordo automático.
      </Texto>
      {e.lojas.map((loja) => (
        <Cartao key={loja.filial} style={{ padding: 14, gap: 8 }}>
          <View className="flex-row items-center justify-between gap-2">
            <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
              {loja.filial}
            </Texto>
            {loja.travada ? <Selo texto="Travada" cor={estado.alerta} /> : <Selo texto="Livre" cor={estado.sucesso} />}
          </View>
          <View className="flex-row flex-wrap gap-2">
            <Pressable onPress={() => irParaVendas({ filial: loja.filial, sem_resposta: '1' })}>
              <Selo texto={`Faltam ${loja.faltam}`} cor={loja.faltam ? estado.alerta : estado.sucesso} ponto={false} />
            </Pressable>
            <Selo texto={`Para enviar ${loja.para_enviar}`} cor={COR_CONTESTACAO} ponto={false} />
            {loja.cn_aguardando ? <Selo texto={`CN aguardando ${loja.cn_aguardando}`} cor={estado.info} ponto={false} /> : null}
            {loja.cn_discorda ? <Selo texto={`Discordâncias ${loja.cn_discorda}`} cor={estado.perigo} ponto={false} /> : null}
          </View>
          {loja.participantes.map((pt) => (
            <Pressable key={pt.vendedor} onPress={() => irParaVendas({ vendedor: pt.vendedor })} className="flex-row items-center gap-2" style={{ paddingVertical: 3 }}>
              <Texto variante="legenda" className="flex-1" numberOfLines={1}>
                {pt.cn ?? pt.vendedor}
              </Texto>
              <Texto variante="legenda" tom="suave">
                {pt.sim} Sim · {pt.nao} Não · {pt.faltam} faltam
              </Texto>
            </Pressable>
          ))}
        </Cartao>
      ))}
      {e.trava ? <QuadroTrava trava={e.trava} /> : null}
      {e.discordancias.length ? (
        <View className="gap-2">
          <Aviso texto={`${e.discordancias.length} discordância(s) do CN para você decidir.`} cor={estado.perigo} icone="chatbubble-ellipses-outline" />
          {e.discordancias.map((d) => (
            <Cartao key={d.venda?.id} onPress={() => router.push(`/modulo/contestacao/venda/${d.venda?.id}` as Href)} style={{ padding: 14, gap: 4 }}>
              <Texto variante="corpoForte" numberOfLines={1}>
                {d.cn ?? d.venda?.vendedor} · {d.venda?.cliente}
              </Texto>
              <Texto variante="legenda" tom="suave">
                Seu Não: {d.justificativa}
              </Texto>
              <Texto variante="legenda" style={{ color: estado.perigo }}>
                CN: {d.cn_motivo}
              </Texto>
            </Cartao>
          ))}
        </View>
      ) : null}
      {e.pode_enviar && !r.janela.bloqueada ? (
        <Botao
          titulo={e.trava?.travado && !e.para_enviar_liberado ? `Envio travado: ${e.trava.faltam} sem resposta` : `Enviar contestações da loja (${e.para_enviar_liberado})`}
          icone={e.trava?.travado && !e.para_enviar_liberado ? 'lock-closed-outline' : 'paper-plane-outline'}
          desativado={!e.para_enviar_liberado}
          onPress={() => router.push('/modulo/contestacao/carrinho?loja=1' as Href)}
        />
      ) : null}
    </Secao>
  );
}

function PainelDoCN({ r }: { r: Resumo }) {
  const e = r.equipe;
  const deAcordo = useDeAcordoNoNao();
  const [discordar, setDiscordar] = useState<Nao | null>(null);

  async function concordar(n: Nao) {
    if (!n.venda) return;
    const cliente = n.venda.cliente || n.venda.vendedor;
    const pergunta = n.pelo_cn
      ? `Dar o de acordo neste Não em nome do CN (venda de ${cliente})? Fica no histórico com o seu nome.`
      : `Você concorda com o Não do gerente na venda de ${cliente}?`;
    if (!(await confirmar(n.pelo_cn ? 'De acordo pelo CN' : 'De acordo', pergunta, 'De acordo'))) return;
    await avisar(deAcordo.mutateAsync({ id: n.venda.id, acao: 'de_acordo' }));
  }

  return (
    <Secao titulo="SUAS VENDAS NESTE CICLO">
      <Texto variante="legenda" tom="suave">
        Quem responde e envia é o gerente da loja. Você dá o de acordo nas vendas que ele marcar como Não, em até {e.prazo_horas} h — depois fica de acordo automático.
      </Texto>
      <View className="flex-row flex-wrap gap-3">
        <Indicador rotulo="Suas vendas na base" valor={String(e.total_do_cn)} icone="receipt-outline" cor={COR_CONTESTACAO} />
        <Indicador rotulo="O gerente contestando" valor={String(e.sim_do_cn)} detalhe={`${e.pendentes_do_gerente} ainda sem resposta`} icone="git-pull-request-outline" cor={estado.sucesso} />
      </View>
      {e.naos.map((n) => (
        <Cartao key={n.venda?.id} style={{ padding: 14, gap: 8 }} onPress={() => n.venda && router.push(`/modulo/contestacao/venda/${n.venda.id}` as Href)}>
          <View className="flex-row items-start justify-between gap-2">
            <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
              {n.venda?.cliente || n.venda?.vendedor}
            </Texto>
            <Texto variante="corpoForte">{reais(n.venda?.receita)}</Texto>
          </View>
          <Selo texto={n.situacao_cn_rotulo} cor={corDoNao(n)} />
          <Texto variante="legenda" tom="suave">
            Não do gerente: {n.justificativa}
          </Texto>
          {n.gerente_resposta ? (
            <Texto variante="legenda" tom="suave">
              Resposta do gerente: {n.gerente_resposta}
            </Texto>
          ) : null}
          {n.eu_dou_de_acordo ? (
            <>
              {n.prazo_cn ? (
                <Texto variante="legenda" style={{ color: estado.alerta }}>
                  Prazo: {prazo(n.prazo_cn)}
                </Texto>
              ) : null}
              <View className="flex-row gap-2">
                <Botao titulo={n.pelo_cn ? 'De acordo pelo CN' : 'De acordo'} icone="checkmark-outline" tamanho="sm" larguraTotal={false} carregando={deAcordo.isPending} onPress={() => void concordar(n)} />
                {n.eu_discordo ?? !n.pelo_cn ? (
                  <Botao titulo="Discordo" icone="close-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setDiscordar(n)} />
                ) : null}
              </View>
            </>
          ) : null}
        </Cartao>
      ))}
      {!e.naos.length ? <CartaoVazio texto="Nenhum Não do gerente nas suas vendas." /> : null}
      <FolhaTexto
        aberta={discordar != null}
        titulo="Discordar do Não"
        rotulo="Por que você discorda?"
        explicacao="A venda volta para o gerente decidir: contestar ou manter o Não."
        minimo={r.min_justificativa}
        botao="Enviar discordância"
        carregando={deAcordo.isPending}
        aoFechar={() => setDiscordar(null)}
        aoConfirmar={(motivo) => {
          const id = discordar?.venda?.id;
          if (!id) return;
          void avisar(deAcordo.mutateAsync({ id, acao: 'discorda', motivo })).then((ok) => ok && setDiscordar(null));
        }}
      />
    </Secao>
  );
}

function CartaoVazio({ texto }: { texto: string }) {
  return (
    <Cartao style={{ padding: 14 }}>
      <Texto variante="legenda" tom="suave">
        {texto}
      </Texto>
    </Cartao>
  );
}

