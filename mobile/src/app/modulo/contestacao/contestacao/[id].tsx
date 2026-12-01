import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { abrirArquivo, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { Aviso, avisar, COR_STATUS, confirmar, EscolherEvidencia, Folha, FolhaTexto, Secao } from '@/components/modulos/contestacao/pecas';
import { Botao, Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoGestao, useDeAcordoNoParecer, useDetalheContestacao, useSalvarNoCarrinhoGestor } from '@/hooks/modulos/contestacao';
import { type Arquivo, contestacaoGestao, type ContestacaoDetalhe, type Decisao } from '@/services/modulos/contestacao';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

type Analise = 'aprovar' | 'aprovar-e-contestar' | 'rejeitar';
const ROTULO_ANALISE: Record<Analise, string> = { aprovar: 'Aprovar (de acordo)', 'aprovar-e-contestar': 'Aprovar e contestar', rejeitar: 'Rejeitar' };

/**
 * Uma contestação: a venda, o motivo, a evidência, o parecer do gestor e o histórico.
 * O gerente dá o de acordo ou nega o parecer; o gestor analisa (com anexo), paga, passa a negada
 * para pagamento, marca anexo errado, edita o valor da venda e põe no carrinho do gestor.
 */
export default function ContestacaoDetalhePagina() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const consulta = useDetalheContestacao(Number(id));
  const c = consulta.data;
  return (
    <TelaModulo
      titulo={c ? `Contestação #${c.id}` : 'Contestação'}
      subtitulo={c ? c.venda.filial : 'Contestação'}
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}
      esqueleto="detalhe">
      {c ? <Conteudo c={c} /> : null}
    </TelaModulo>
  );
}

function Conteudo({ c }: { c: ContestacaoDetalhe }) {
  return (
    <>
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={c.status_rotulo} cor={COR_STATUS[c.status] ?? estado.secundaria} />
        {c.pagamento !== 'not_applicable' ? <Selo texto={c.pagamento_rotulo} cor={c.pagamento === 'paid' ? estado.sucesso : estado.alerta} ponto={false} /> : null}
        {c.modo_aprovacao_rotulo ? <Selo texto={c.modo_aprovacao_rotulo} cor={estado.info} ponto={false} /> : null}
        {c.anexo_errado ? <Selo texto="Anexo veio errado" cor={estado.perigo} ponto={false} /> : null}
      </View>

      <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
        <LinhaValor rotulo="Cliente" valor={c.venda.cliente || '—'} />
        <LinhaValor rotulo="Vendedor" valor={c.venda.vendedor || '—'} />
        <LinhaValor rotulo="Receita" valor={reais(c.venda.receita)} destaque />
        {c.valor_editado ? <LinhaValor rotulo="Valor original" valor={reais(c.valor_original)} /> : null}
        <LinhaValor rotulo="Pilar" valor={c.venda.pilar || '—'} />
        <LinhaValor rotulo="Nº da venda" valor={c.venda.numero_venda || '—'} />
        <LinhaValor rotulo="Data da venda" valor={c.venda.data_venda || '—'} />
        <LinhaValor rotulo="Aberta em" valor={dataHora(c.criada_em)} />
        <LinhaValor rotulo="CN (dono)" valor={c.solicitante?.nome ?? '—'} />
        {c.preenchido_por ? <LinhaValor rotulo="Preenchida por" valor={c.preenchido_por.nome} /> : null}
        {c.enviado_por ? <LinhaValor rotulo="Enviada por" valor={c.enviado_por.nome} /> : null}
      </Cartao>

      <Secao titulo="MOTIVO">
        <Cartao style={{ padding: 14, gap: 10 }}>
          <Texto variante="corpo">{c.motivo || '—'}</Texto>
          {c.anexo ? <Botao titulo="Ver a evidência" icone="attach-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirArquivo(c.anexo!, c.anexo_nome ?? undefined)} /> : null}
        </Cartao>
      </Secao>

      {c.analisada_em || c.parecer ? (
        <Secao titulo="PARECER DO GESTOR">
          <Cartao style={{ padding: 14, gap: 8 }}>
            <Texto variante="corpo">{c.parecer || 'Sem parecer escrito.'}</Texto>
            <Texto variante="legenda" tom="suave">
              {c.analisada_por?.nome ?? ''} · {dataHora(c.analisada_em)}
            </Texto>
            {c.anexo_parecer ? (
              <Botao titulo="Anexo do parecer" icone="attach-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirArquivo(c.anexo_parecer!, c.anexo_parecer_nome ?? undefined)} />
            ) : null}
          </Cartao>
        </Secao>
      ) : null}

      {c.confirmada_em && c.observacao_confirmacao ? (
        <Aviso texto={`${c.confirmada_por?.nome ?? 'Gerente'} (${dataHora(c.confirmada_em)}): ${c.observacao_confirmacao}`} cor={estado.info} icone="chatbubble-outline" />
      ) : null}

      {c.de_acordo_meu ? <DeAcordoDoGerente c={c} /> : null}
      {c.sou_o_cn && (c.status === 'accepted' || c.status === 'rejected') ? (
        <Aviso texto="Você vê o parecer; quem questiona junto à conferência de vendas é o gerente da loja." cor={estado.info} />
      ) : null}

      {c.acoes.na_fila_do_gestor ? <AcoesDoGestor c={c} /> : null}

      <Secao titulo="HISTÓRICO">
        {c.historico.map((h) => (
          <Cartao key={h.id} style={{ padding: 12, gap: 4 }}>
            <Texto variante="corpoForte">
              {h.acao_rotulo}
              {h.pelo_carrinho ? ' (carrinho do gestor)' : ''}
            </Texto>
            <Texto variante="legenda" tom="suave">
              {h.pessoa?.nome ?? 'Sistema'} · {dataHora(h.em)}
            </Texto>
            {h.observacao ? <Texto variante="legenda">{h.observacao}</Texto> : null}
          </Cartao>
        ))}
      </Secao>
    </>
  );
}

function DeAcordoDoGerente({ c }: { c: ContestacaoDetalhe }) {
  const acao = useDeAcordoNoParecer(c.id);
  const [folha, setFolha] = useState<'confirmar' | 'negar' | null>(null);
  return (
    <Secao titulo="SEU DE ACORDO">
      <Texto variante="legenda" tom="suave">
        {c.status === 'accepted' ? 'O gestor aprovou: confirme para ir a pagamento.' : 'O gestor rejeitou: dê o de acordo ou negue (questiona a conferência de vendas).'}
      </Texto>
      <View className="flex-row gap-2">
        <Botao titulo="De acordo" icone="checkmark-outline" larguraTotal={false} onPress={() => setFolha('confirmar')} />
        <Botao titulo="Negar" icone="close-outline" variante="perigo" larguraTotal={false} onPress={() => setFolha('negar')} />
      </View>
      <FolhaTexto
        aberta={folha != null}
        titulo={folha === 'negar' ? 'Negar o parecer' : 'De acordo com o parecer'}
        rotulo="Observação (opcional)"
        botao={folha === 'negar' ? 'Negar' : 'De acordo'}
        perigo={folha === 'negar'}
        carregando={acao.isPending}
        aoFechar={() => setFolha(null)}
        aoConfirmar={(observacao) => folha && void avisar(acao.mutateAsync({ acao: folha, observacao })).then((ok) => ok && setFolha(null))}
      />
    </Secao>
  );
}

function AcoesDoGestor({ c }: { c: ContestacaoDetalhe }) {
  const [analise, setAnalise] = useState<Analise | null>(null);
  const [folha, setFolha] = useState<'passar' | 'valor' | null>(null);
  const analisar = useAcaoGestao((v: { acao: Analise; observacao: string; anexo: Arquivo | null }) => contestacaoGestao.analisar(c.id, v.acao, v.observacao, v.anexo));
  const pagar = useAcaoGestao(() => contestacaoGestao.pagar(c.id));
  const passar = useAcaoGestao((observacao: string) => contestacaoGestao.passarParaPagamento(c.id, observacao));
  const anexoErrado = useAcaoGestao((valor: boolean) => contestacaoGestao.anexoErrado(c.id, valor));
  const valor = useAcaoGestao((novo: string) => contestacaoGestao.editarValor(c.id, novo));
  const carrinho = useSalvarNoCarrinhoGestor();

  async function porNoCarrinho(decisao: Decisao, rotulo: string) {
    await avisar(carrinho.mutateAsync({ ids: [c.id], decisao }), `No carrinho do gestor: ${rotulo}.`);
  }

  return (
    <Secao titulo="GESTÃO">
      {c.acoes.analisar ? (
        <>
          <View className="flex-row flex-wrap gap-2">
            <Botao titulo="Aprovar" icone="checkmark-circle-outline" tamanho="sm" larguraTotal={false} onPress={() => setAnalise('aprovar')} />
            <Botao titulo="Aprovar e contestar" icone="git-compare-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setAnalise('aprovar-e-contestar')} />
            <Botao titulo="Rejeitar" icone="close-circle-outline" variante="perigo" tamanho="sm" larguraTotal={false} onPress={() => setAnalise('rejeitar')} />
          </View>
          <Texto variante="legenda" tom="suave">
            Ou marque no carrinho do gestor e aplique várias de uma vez:
          </Texto>
          <View className="flex-row flex-wrap gap-2">
            <Botao titulo="Carrinho: de acordo" variante="fantasma" tamanho="sm" larguraTotal={false} carregando={carrinho.isPending} onPress={() => void porNoCarrinho('approved', 'de acordo')} />
            <Botao titulo="Carrinho: negar" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => void porNoCarrinho('rejected', 'negar')} />
          </View>
        </>
      ) : null}
      {c.acoes.pagar ? (
        <Botao
          titulo="Marcar como paga"
          icone="cash-outline"
          carregando={pagar.isPending}
          onPress={async () => {
            if (await confirmar('Marcar como paga', `Contestação #${c.id} (${reais(c.venda.receita)}).`, 'Marcar paga')) void avisar(pagar.mutateAsync(undefined));
          }}
        />
      ) : null}
      {c.acoes.passar_para_pagamento ? <Botao titulo="Passar negada para pagamento" icone="arrow-redo-outline" variante="secundario" onPress={() => setFolha('passar')} /> : null}
      <View className="flex-row flex-wrap gap-2">
        {c.acoes.anexo_errado ? (
          <Botao
            titulo={c.anexo_errado ? 'Anexo certo' : 'Anexo veio errado'}
            icone="alert-circle-outline"
            variante="fantasma"
            tamanho="sm"
            larguraTotal={false}
            carregando={anexoErrado.isPending}
            onPress={() => void avisar(anexoErrado.mutateAsync(!c.anexo_errado), c.anexo_errado ? 'Anexo marcado como certo.' : 'Anexo marcado como errado.')}
          />
        ) : null}
        {c.acoes.editar_valor ? <Botao titulo="Editar valor" icone="create-outline" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => setFolha('valor')} /> : null}
        <Botao titulo="Edição completa" icone="open-outline" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => void abrirNoPortal('/contestacao/gerenciar/', 'Gerenciar contestações')} />
      </View>
      <Botao titulo="Abrir a venda na base" icone="receipt-outline" variante="fantasma" onPress={() => router.push(`/modulo/contestacao/venda/${c.venda.id}` as Href)} />

      <FolhaAnalise
        aberta={analise != null}
        acao={analise}
        carregando={analisar.isPending}
        aoFechar={() => setAnalise(null)}
        aoConfirmar={(observacao, anexo) => analise && void avisar(analisar.mutateAsync({ acao: analise, observacao, anexo })).then((ok) => ok && setAnalise(null))}
      />
      <FolhaTexto
        aberta={folha === 'passar'}
        titulo="Passar para pagamento"
        rotulo="Observação (opcional)"
        explicacao="A contestação negada pelo gerente volta como confirmada, aguardando pagamento."
        botao="Passar para pagamento"
        carregando={passar.isPending}
        aoFechar={() => setFolha(null)}
        aoConfirmar={(obs) => void avisar(passar.mutateAsync(obs)).then((ok) => ok && setFolha(null))}
      />
      <FolhaTexto
        aberta={folha === 'valor'}
        titulo="Valor da venda"
        rotulo="Novo valor (ex.: 1234,56)"
        explicacao={`Hoje: ${reais(c.venda.receita)}. O valor original fica guardado.`}
        minimo={1}
        botao="Salvar valor"
        carregando={valor.isPending}
        aoFechar={() => setFolha(null)}
        aoConfirmar={(novo) => void avisar(valor.mutateAsync(novo)).then((ok) => ok && setFolha(null))}
      />
    </Secao>
  );
}

function FolhaAnalise({ aberta, acao, carregando, aoFechar, aoConfirmar }: { aberta: boolean; acao: Analise | null; carregando: boolean; aoFechar: () => void; aoConfirmar: (observacao: string, anexo: Arquivo | null) => void }) {
  return (
    <Folha aberta={aberta} titulo={acao ? ROTULO_ANALISE[acao] : ''} aoFechar={aoFechar}>
      {aberta && acao ? <CorpoAnalise acao={acao} carregando={carregando} aoConfirmar={aoConfirmar} /> : null}
    </Folha>
  );
}

function CorpoAnalise({ acao, carregando, aoConfirmar }: { acao: Analise; carregando: boolean; aoConfirmar: (observacao: string, anexo: Arquivo | null) => void }) {
  const [texto, setTexto] = useState('');
  const [anexo, setAnexo] = useState<Arquivo | null>(null);
  return (
    <>
      <Texto variante="legenda" tom="suave">
        {acao === 'rejeitar' ? 'Rejeitada volta para o de acordo do gerente; o parecer vai para a observação da venda.' : 'Aprovada vai direto para pagamento.'}
      </Texto>
      <Campo rotulo="Parecer" value={texto} onChangeText={setTexto} multiline />
      <EscolherEvidencia rotulo="Anexo do parecer (opcional)" arquivo={anexo} aoMudar={setAnexo} />
      <Botao titulo={ROTULO_ANALISE[acao]} variante={acao === 'rejeitar' ? 'perigo' : 'primario'} carregando={carregando} onPress={() => aoConfirmar(texto.trim(), anexo)} />
    </>
  );
}
