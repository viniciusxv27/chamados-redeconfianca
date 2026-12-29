import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Aviso, Folha, Secao, SeletorOpcao } from '@/components/modulos/cartoes/pecas';
import { abrirArquivo, LinhaValor, mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { COR_PRIORIDADE_COMPRA, COR_RESPOSTA, COR_SITUACAO, INDIGO_COMPRAS, ResultadoAnalise } from '@/components/modulos/orcamentos_compras/pecas';
import { EscolhaEmChips } from '@/components/modulos/ponto/campos';
import { Botao, BotaoIcone, Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoPedido, useAnalisarPedido, usePedidoCompra } from '@/hooks/modulos/orcamentos_compras';
import type { AcaoPedido, OpcaoOrcamento, Pedido } from '@/services/modulos/orcamentos_compras';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/** Ficha do orçamento (/orcamentos-compras/<id>/): cotações e anexos, IA, votos, resposta da Diretoria e conversa. */
export default function FichaOrcamento() {
  const { id: bruto } = useLocalSearchParams<{ id: string }>();
  const id = Number(bruto) || 0;
  const { data: p, isPending, error, refetch, isRefetching } = usePedidoCompra(id);
  return (
    <TelaModulo
      titulo={p?.titulo ?? 'Orçamento'}
      subtitulo={`Orçamento #${id}`}
      carregando={isPending}
      erro={p ? undefined : error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      esqueleto="detalhe"
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal(`/orcamentos-compras/${id}/`, `Orçamento #${id}`)} />}>
      {p ? <Ficha p={p} /> : null}
    </TelaModulo>
  );
}

function Ficha({ p }: { p: Pedido }) {
  const acao = useAcaoPedido(p.id);
  const analisar = useAnalisarPedido(p.id);
  const [folha, setFolha] = useState<'' | 'prioridade' | 'responder'>('');
  const [texto, setTexto] = useState('');
  const { acesso } = p;

  function agir(a: AcaoPedido, depois?: () => void) {
    acao.mutate(a, {
      onSuccess: (r) => {
        depois?.();
        Alert.alert('Pronto', r.mensagem);
      },
      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
    });
  }
  const confirmar = (titulo: string, mensagem: string, botao: string, a: AcaoPedido) => Alert.alert(titulo, mensagem, [{ text: 'Cancelar', style: 'cancel' }, { text: botao, onPress: () => agir(a) }]);

  return (
    <>
      <Cartao style={{ padding: 16, gap: 10 }}>
        <View className="flex-row flex-wrap gap-2">
          <Selo texto={p.status_nome} cor={COR_SITUACAO[p.status]} />
          <Selo texto={`Prioridade ${p.prioridade_nome.toLowerCase()}`} cor={COR_PRIORIDADE_COMPRA[p.prioridade] ?? estado.info} ponto={false} />
        </View>
        {p.descricao ? <Texto selectable>{p.descricao}</Texto> : null}
        {p.anexos?.map((a) => (
          <Botao key={a.id} titulo={a.nome} icone="attach-outline" variante="secundario" tamanho="sm" onPress={() => void abrirArquivo(a.url, a.nome)} />
        ))}
        <Texto variante="legenda" tom="suave">
          {`Lançado por ${p.criado_por ?? '—'} em ${dataHora(p.criado_em)}`}
        </Texto>
        <Texto variante="legenda" tom={p.envio_erro ? 'perigo' : 'fraco'}>
          {p.envio_erro ? `WhatsApp: ${p.envio_erro}` : p.envios ? `Enviado ${p.envios}x ao grupo de compras (último: ${dataHora(p.enviado_em)})` : 'Ainda não foi para o grupo de compras'}
        </Texto>
        <View className="flex-row flex-wrap gap-2">
          {acesso.pode_lancar || acesso.pode_responder ? <Botao titulo="Prioridade" icone="flag-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setFolha('prioridade')} /> : null}
          {acesso.pode_lancar && p.status === 'PENDENTE' ? (
            <Botao
              titulo="Lembrar o grupo"
              icone="notifications-outline"
              variante="secundario"
              tamanho="sm"
              larguraTotal={false}
              onPress={() => confirmar('Reenviar para o grupo?', 'O orçamento vai de novo para o grupo de compras, como lembrete.', 'Reenviar', { acao: 'reenviar' })}
            />
          ) : null}
        </View>
      </Cartao>

      {p.decisao ? (
        <Aviso
          cor={COR_SITUACAO[p.status]}
          texto={`Resposta definitiva: ${p.status_nome}${p.escolhido ? ` — ${p.escolhido}` : ''}\n${p.decisao.por ?? '—'}, ${dataHora(p.decisao.em)}${p.decisao.comentario ? `\n${p.decisao.comentario}` : ''}`}
        />
      ) : null}
      {acesso.pode_responder ? (
        <View className="gap-2">
          <Botao titulo={p.decisao ? 'Trocar a resposta' : 'Responder'} icone="hammer-outline" variante={p.decisao ? 'secundario' : 'primario'} onPress={() => setFolha('responder')} />
          {p.decisao ? (
            <Botao
              titulo='Voltar para "Aguardando resposta"'
              variante="fantasma"
              tamanho="sm"
              onPress={() => confirmar('Reabrir o orçamento?', 'A resposta definitiva é desfeita e ele volta a aguardar.', 'Reabrir', { acao: 'reabrir' })}
            />
          ) : null}
        </View>
      ) : null}

      <Secao titulo={`Orçamentos (${p.opcoes.length})`}>
        {p.opcoes.map((o) => (
          <CartaoOpcao key={o.id} o={o} />
        ))}
      </Secao>

      <Secao titulo="Estamos pagando caro?">
        {p.analise ? (
          <ResultadoAnalise a={p.analise} />
        ) : (
          <Texto variante="legenda" tom="suave">
            A IA compara estas cotações com a faixa de preço de mercado (dólar, combustíveis e inflação de hoje) e aponta barato, justo ou caro e o melhor custo-benefício.
          </Texto>
        )}
        <Botao
          titulo={p.analise ? 'Analisar de novo' : 'Analisar com IA'}
          icone="sparkles-outline"
          variante="secundario"
          carregando={analisar.isPending}
          onPress={() => analisar.mutate(undefined, { onError: (e) => Alert.alert('Análise de preços', mensagemDoErro(e)) })}
        />
        {analisar.isPending ? (
          <Texto variante="legenda" tom="fraco">
            Analisando… leva até 1 minuto.
          </Texto>
        ) : null}
        {p.n_analises > 1 ? <Botao titulo={`Ver as ${p.n_analises} análises no histórico`} variante="fantasma" tamanho="sm" onPress={() => router.push({ pathname: '/modulo/orcamentos_compras/analise' as Href as never, params: { q: p.titulo } })} /> : null}
      </Secao>

      <Secao titulo="Votos da Diretoria">
        <Cartao style={{ padding: 16, gap: 12 }}>
          <View className="flex-row flex-wrap gap-2">
            {p.respostas.map((r) => (
              <Selo key={r.valor} texto={`${r.rotulo}: ${p.placar[r.valor] ?? 0}`} cor={COR_RESPOSTA[r.valor]} />
            ))}
          </View>
          {p.votos.length ? (
            p.votos.map((v) => (
              <View key={v.id}>
                <Texto variante="corpoForte">{v.pessoa}</Texto>
                <Texto variante="legenda" style={{ color: COR_RESPOSTA[v.resposta] }}>
                  {`${v.resposta_nome}${v.opcao ? ` · ${v.opcao}` : ''}`}
                </Texto>
                {v.comentario ? (
                  <Texto variante="legenda" tom="suave">
                    {v.comentario}
                  </Texto>
                ) : null}
              </View>
            ))
          ) : (
            <Texto variante="legenda" tom="fraco">
              Ninguém votou ainda.
            </Texto>
          )}
        </Cartao>
      </Secao>

      {p.rastro?.length ? (
        <Secao titulo="Quem respondeu">
          <Cartao style={{ padding: 16, gap: 12 }}>
            {p.rastro.map((r) => (
              <View key={r.id}>
                <Texto variante="corpoForte">{r.pessoa ?? '—'}</Texto>
                <Texto variante="legenda" style={{ color: r.resposta ? COR_RESPOSTA[r.resposta] : undefined }}>
                  {r.tipo === 'REABERTURA' ? 'Voltou para "Aguardando resposta"' : `${r.resposta_nome}${r.opcao ? ` · ${r.opcao}` : ''}`}
                </Texto>
                <Texto variante="legenda" tom="fraco">
                  {[r.tipo === 'REABERTURA' ? null : r.tipo_nome, dataHora(r.em), r.origem].filter(Boolean).join(' · ')}
                </Texto>
                {r.comentario ? (
                  <Texto variante="legenda" tom="suave">
                    {r.comentario}
                  </Texto>
                ) : null}
              </View>
            ))}
          </Cartao>
        </Secao>
      ) : null}

      <Secao titulo="Observações e histórico">
        <Cartao style={{ padding: 16, gap: 14 }}>
          {p.observacoes.map((o) => (
            <View key={o.id} className="gap-0.5">
              {o.sistema ? (
                <Texto variante="legenda" tom="suave">
                  {o.texto}
                </Texto>
              ) : (
                <Texto selectable>{o.texto}</Texto>
              )}
              <Texto variante="legenda" tom="fraco">
                {`${o.minha ? 'Você' : (o.por ?? 'Portal')} · ${dataHora(o.em)}`}
              </Texto>
            </View>
          ))}
          <Campo rotulo="Nova observação" value={texto} onChangeText={setTexto} multiline maxLength={5000} placeholder={acesso.pode_responder && !acesso.pode_lancar ? 'Para a equipe de compras…' : 'Para a Diretoria…'} />
          <Botao titulo="Enviar observação" icone="paper-plane-outline" variante="secundario" desativado={!texto.trim()} carregando={acao.isPending} onPress={() => agir({ acao: 'observar', texto: texto.trim() }, () => setTexto(''))} />
        </Cartao>
      </Secao>

      <Folha aberta={folha === 'prioridade'} titulo="Prioridade" aoFechar={() => setFolha('')}>
        <EscolhaEmChips rotulo="Qual a urgência?" opcoes={p.prioridades} valor={p.prioridade} aoEscolher={(v) => agir({ acao: 'prioridade', prioridade: v }, () => setFolha(''))} />
      </Folha>
      <Folha aberta={folha === 'responder'} titulo="Responder" aoFechar={() => setFolha('')}>
        <Responder p={p} enviando={acao.isPending} aoResponder={(a) => agir(a, () => setFolha(''))} />
      </Folha>
    </>
  );
}

function CartaoOpcao({ o }: { o: OpcaoOrcamento }) {
  const cor = o.escolhida ? estado.sucesso : o.menor_preco ? INDIGO_COMPRAS : undefined;
  return (
    <Cartao style={{ padding: 16, gap: 6, ...(cor ? { borderColor: cor, borderWidth: 2 } : null) }}>
      {o.escolhida ? <Selo texto="Escolhido" cor={estado.sucesso} /> : o.menor_preco ? <Selo texto="Menor preço" cor={INDIGO_COMPRAS} /> : null}
      <Texto variante="titulo3">{`${o.ordem}. ${o.fornecedor}`}</Texto>
      <LinhaValor rotulo="À vista" valor={reais(o.avista)} destaque />
      <LinhaValor rotulo="Parcelado" valor={o.parcelado === null ? '—' : `${reais(o.parcelado)}${(o.parcelas ?? 1) > 1 ? ` (${o.parcelas}x de ${reais(o.valor_parcela)})` : ''}`} />
      <LinhaValor rotulo="Entrega" valor={o.prazo || '—'} />
      {o.observacao ? (
        <Texto variante="legenda" tom="suave">
          {o.observacao}
        </Texto>
      ) : null}
      {o.anexos.map((a) => (
        <Botao key={a.id} titulo={a.nome} icone="attach-outline" variante="secundario" tamanho="sm" onPress={() => void abrirArquivo(a.url, a.nome)} />
      ))}
    </Cartao>
  );
}

/** Votar registra a opinião; a resposta definitiva fecha o orçamento e avisa o grupo. */
function Responder({ p, enviando, aoResponder }: { p: Pedido; enviando: boolean; aoResponder: (a: AcaoPedido) => void }) {
  const [resposta, setResposta] = useState(p.meu_voto?.resposta ?? '');
  const [opcao, setOpcao] = useState(String(p.meu_voto?.opcao ?? p.decisao?.opcao ?? ''));
  const [comentario, setComentario] = useState('');
  const falta = !resposta || (resposta === 'APROVADO' && p.opcoes.length > 1 && !opcao);

  const enviar = (acao: 'votar' | 'decidir') => aoResponder({ acao, resposta, opcao: Number(opcao) || null, comentario: comentario.trim() });
  return (
    <>
      <EscolhaEmChips rotulo="Sua resposta" opcoes={p.respostas} valor={resposta} aoEscolher={setResposta} />
      {resposta === 'APROVADO' && p.opcoes.length > 1 ? (
        <SeletorOpcao rotulo="Qual orçamento?" placeholder="Escolha" opcoes={p.opcoes.map((o) => ({ valor: String(o.id), rotulo: `${o.ordem}) ${o.fornecedor}${o.menor_valor === null ? '' : ` — ${reais(o.menor_valor)}`}` }))} valor={opcao} aoEscolher={setOpcao} />
      ) : null}
      <Campo rotulo="Comentário (opcional)" value={comentario} onChangeText={setComentario} multiline maxLength={500} />
      <Botao titulo="Votar" icone="checkbox-outline" variante="secundario" desativado={falta} carregando={enviando} onPress={() => enviar('votar')} />
      <Botao
        titulo="Resposta definitiva"
        icone="hammer-outline"
        desativado={falta}
        carregando={enviando}
        onPress={() =>
          Alert.alert('Marcar como resposta definitiva?', 'O orçamento é respondido e o grupo de compras é avisado no WhatsApp.', [
            { text: 'Cancelar', style: 'cancel' },
            { text: 'Confirmar', onPress: () => enviar('decidir') },
          ])
        }
      />
      <Texto variante="legenda" tom="fraco">
        Votar registra sua opinião. A resposta definitiva fecha o orçamento e avisa o grupo.
      </Texto>
    </>
  );
}
