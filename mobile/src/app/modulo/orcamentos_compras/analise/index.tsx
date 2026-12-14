import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { Aviso, Secao } from '@/components/modulos/cartoes/pecas';
import { EsqueletoBloco, mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { CamposCotacao, COTACAO_VAZIA, faltaNaCotacao, Indicadores, INDIGO_COMPRAS, VIOLETA_IA } from '@/components/modulos/orcamentos_compras/pecas';
import { Botao, Campo, Cartao, Chip, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useGravarCompras, useHistoricoAnalises, useIndicadores } from '@/hooks/modulos/orcamentos_compras';
import { type Cotacao, orcamentosCompras } from '@/services/modulos/orcamentos_compras';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

const MAX_COTACOES = 4; // como na tela da web

/** Análise de Preços (/orcamentos-compras/analise-precos/): estimativa ou comparação pela IA, indicadores e histórico. */
export default function AnalisePrecos() {
  const { q: daRota } = useLocalSearchParams<{ q?: string }>();
  const [item, setItem] = useState('');
  const [detalhes, setDetalhes] = useState('');
  const [cotacoes, setCotacoes] = useState<Cotacao[]>([]);
  const [erro, setErro] = useState('');
  const [texto, setTexto] = useState(daRota ?? '');
  const [q, setQ] = useState(daRota ?? '');
  const [modo, setModo] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setQ(texto.trim()), 350);
    return () => clearTimeout(t);
  }, [texto]);
  const historico = useHistoricoAnalises(modo, q);
  const indicadores = useIndicadores();
  const analisar = useGravarCompras(() => orcamentosCompras.analisar(item.trim(), detalhes.trim(), cotacoes.filter((c) => c.fornecedor.trim())));

  function enviar() {
    const falta = item.trim() ? cotacoes.map((c, i) => faltaNaCotacao(c, i + 1)).find(Boolean) : 'Descreva o serviço ou produto para a IA analisar.';
    setErro(falta ?? '');
    if (falta) return;
    analisar.mutate(undefined, {
      onSuccess: (r) => router.push(`/modulo/orcamentos_compras/analise/${r.analise.id}` as Href),
      onError: (e) => setErro(mensagemDoErro(e)),
    });
  }

  const h = historico.data;
  return (
    <TelaModulo titulo="Estamos pagando caro?" subtitulo="Análise de preços com IA" carregando={historico.isPending} erro={h ? undefined : historico.error} aoAtualizar={() => (void historico.refetch(), void indicadores.refetch())} atualizando={historico.isRefetching}>
      {h ? (
        <>
          {h.ia_configurada ? null : <Aviso texto="IA indisponível: a chave da OpenAI não está configurada no portal." cor={estado.perigo} />}
          <Cartao style={{ padding: 16, gap: 14 }}>
            <Texto variante="legenda" tom="suave">
              Sem cotação, a IA estima a faixa de preço. Com cotações, diz se cada uma está barata, justa ou cara e qual tem o melhor custo-benefício.
            </Texto>
            <Campo rotulo="Serviço ou produto" value={item} onChangeText={setItem} maxLength={200} placeholder="Ex.: Ar-condicionado 12.000 BTUs" />
            <Campo rotulo="Detalhes" value={detalhes} onChangeText={setDetalhes} multiline placeholder="Quantidade, marca, local, garantia…" />
            {cotacoes.map((c, i) => (
              <View key={i} className="gap-3">
                <View className="flex-row items-center justify-between">
                  <Texto variante="corpoForte">{`Cotação ${i + 1}`}</Texto>
                  <Botao titulo="Tirar" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => setCotacoes((t) => t.filter((_x, n) => n !== i))} />
                </View>
                <CamposCotacao c={c} aoMudar={(nova) => setCotacoes((t) => t.map((x, n) => (n === i ? nova : x)))} />
              </View>
            ))}
            {cotacoes.length < MAX_COTACOES ? <Botao titulo={cotacoes.length ? 'Mais uma cotação' : 'Já tenho cotações'} icone="add" variante="secundario" tamanho="sm" onPress={() => setCotacoes((t) => [...t, { ...COTACAO_VAZIA }])} /> : null}
            {erro ? (
              <Texto variante="legenda" tom="perigo">
                {erro}
              </Texto>
            ) : null}
            <Botao titulo="Analisar com IA" icone="sparkles-outline" desativado={!h.ia_configurada} carregando={analisar.isPending} onPress={enviar} />
            <Texto variante="legenda" tom="fraco">
              {analisar.isPending ? 'Analisando… leva até 1 minuto.' : 'Estimativa da IA: não substitui cotação.'}
            </Texto>
          </Cartao>

          <Secao titulo="Indicadores de hoje">
            {indicadores.data ? (
              <Cartao style={{ padding: 16, gap: 12 }}>
                <Indicadores itens={indicadores.data} />
                <Texto variante="legenda" tom="fraco">
                  Fontes públicas oficiais (Banco Central e IBGE). Entram na análise.
                </Texto>
              </Cartao>
            ) : indicadores.isError ? (
              <Aviso texto={mensagemDoErro(indicadores.error)} />
            ) : (
              <EsqueletoBloco />
            )}
          </Secao>

          <Secao titulo="Histórico de análises">
            <Campo icone="search" placeholder="Buscar item" value={texto} onChangeText={setTexto} autoCorrect={false} />
            <View className="flex-row flex-wrap gap-2">
              <Chip rotulo="Todas" ativo={!modo} onPress={() => setModo('')} />
              {h.modos.map((m) => (
                <Chip key={m.valor} rotulo={m.rotulo} ativo={modo === m.valor} onPress={() => setModo(m.valor)} />
              ))}
            </View>
            {h.historico.length ? (
              h.historico.map((a) => (
                <Cartao key={a.id} onPress={() => router.push(`/modulo/orcamentos_compras/analise/${a.id}` as Href)} style={{ padding: 14, gap: 6 }} acessibilidade={`Análise de ${a.item}`}>
                  <Selo texto={a.modo === 'POS' ? `Pós · ${a.n_cotacoes} cotaç${a.n_cotacoes === 1 ? 'ão' : 'ões'}` : 'Pré'} cor={a.modo === 'POS' ? INDIGO_COMPRAS : VIOLETA_IA} />
                  <Texto variante="corpoForte" numberOfLines={2}>
                    {a.item}
                  </Texto>
                  <Texto variante="legenda" tom="suave">
                    {`${a.preco_justo === null ? '' : `Preço justo ≈ ${reais(a.preco_justo)}`}${a.pedido ? ` · orçamento #${a.pedido}` : ''}`}
                  </Texto>
                  <Texto variante="legenda" tom="fraco">
                    {`${a.criado_por ? `${a.criado_por} · ` : ''}${dataHora(a.criado_em)}`}
                  </Texto>
                </Cartao>
              ))
            ) : (
              <EstadoVazio icone="sparkles-outline" titulo="Nenhuma análise" texto={q || modo ? 'Nada com este filtro.' : 'As análises feitas aparecem aqui.'} />
            )}
          </Secao>
        </>
      ) : null}
    </TelaModulo>
  );
}
