/** Peças dos Orçamentos de Compras: cores de situação e prioridade, dinheiro digitado, cotação e o resultado da IA. */
import { View } from 'react-native';

import { Aviso, Secao } from '@/components/modulos/cartoes/pecas';
import { Campo, Cartao, Icone, type NomeIcone, Selo, Texto } from '@/components/ui';
import { estado, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { Analise, Cotacao, CotacaoAnalisada, Indicador, Status } from '@/services/modulos/orcamentos_compras';
import { comAlfa, dataHora } from '@/utils/formatar';

export const INDIGO_COMPRAS = '#4F46E5';
export const VIOLETA_IA = '#7C3AED';
const CINZA = '#6B7280';

export const COR_SITUACAO: Record<Status, string> = { PENDENTE: estado.info, APROVADO: estado.sucesso, NEGADO: estado.perigo, PARALISADO: CINZA };
export const COR_PRIORIDADE_COMPRA: Record<string, string> = { URGENTE: estado.perigo, ALTA: '#EA580C', MEDIA: estado.alerta, BAIXA: estado.sucesso };
export const COR_RESPOSTA: Record<string, string> = { APROVADO: estado.sucesso, NEGADO: estado.perigo, PARALISADO: CINZA };
const COR_SEMAFORO: Record<CotacaoAnalisada['cor'], string> = { verde: estado.sucesso, amarelo: estado.alerta, vermelho: estado.perigo };

// ── Dinheiro digitado ────────────────────────────────────────────────────────
/** O que se digita entra pelos centavos: "123456" → "1.234,56" (a vírgula vai sempre, sem dúvida de milhar). */
export function mascaraDinheiro(v: string) {
  const d = v.replace(/\D/g, '').replace(/^0+/, '').slice(0, 12);
  if (!d) return '';
  const cheio = d.padStart(3, '0');
  return `${cheio.slice(0, -2).replace(/\B(?=(\d{3})+(?!\d))/g, '.')},${cheio.slice(-2)}`;
}

/** Valor do servidor ("2500.00" ou 2500) → "2.500,00". */
export function dinheiroNoCampo(v: string | number | null | undefined) {
  const n = v === null || v === undefined || v === '' ? NaN : Number(v);
  return Number.isFinite(n) ? mascaraDinheiro(n.toFixed(2)) : '';
}

export const valorDigitado = (v: string) => Number(v.replace(/\./g, '').replace(',', '.')) || 0;

export function CampoDinheiro({ rotulo, valor, aoMudar }: { rotulo: string; valor: string; aoMudar: (v: string) => void }) {
  return <Campo rotulo={rotulo} icone="cash-outline" placeholder="0,00" keyboardType="number-pad" value={valor} onChangeText={(v) => aoMudar(mascaraDinheiro(v))} />;
}

// ── Cotação (lançar e análise avulsa) ────────────────────────────────────────
export const COTACAO_VAZIA: Cotacao = { fornecedor: '', avista: '', parcelado: '', parcelas: '', prazo: '', obs: '' };

/** O que falta na cotação, com as mesmas frases da web (null = completa ou em branco). */
export function faltaNaCotacao(c: Cotacao, numero: number, temAnexo = false) {
  const preenchida = Object.values(c).some((v) => v.trim()) || temAnexo;
  if (!preenchida) return null;
  if (!c.fornecedor.trim()) return `Orçamento ${numero}: informe o fornecedor.`;
  if (!c.avista && !c.parcelado) return `Orçamento de ${c.fornecedor.trim()}: informe o preço à vista ou o parcelado.`;
  return null;
}

export function CamposCotacao({ c, aoMudar }: { c: Cotacao; aoMudar: (c: Cotacao) => void }) {
  const mudar = (campo: keyof Cotacao) => (v: string) => aoMudar({ ...c, [campo]: v });
  const n = Number(c.parcelas) || 0;
  const total = valorDigitado(c.parcelado);
  return (
    <>
      <Campo rotulo="Fornecedor" value={c.fornecedor} onChangeText={mudar('fornecedor')} maxLength={200} />
      <CampoDinheiro rotulo="À vista (R$)" valor={c.avista} aoMudar={mudar('avista')} />
      <View className="flex-row gap-3">
        <View style={{ flex: 3 }}>
          <CampoDinheiro rotulo="Parcelado (total R$)" valor={c.parcelado} aoMudar={mudar('parcelado')} />
        </View>
        <View style={{ flex: 2 }}>
          <Campo rotulo="Parcelas" placeholder="10" keyboardType="number-pad" maxLength={3} value={c.parcelas} onChangeText={(v) => mudar('parcelas')(v.replace(/\D/g, ''))} />
        </View>
      </View>
      {total > 0 && n > 1 ? (
        <Texto variante="legenda" tom="suave">
          {`${n}x de ${(total / n).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}`}
        </Texto>
      ) : null}
      <Campo rotulo="Prazo de entrega" placeholder="Ex.: 7 dias" value={c.prazo} onChangeText={mudar('prazo')} maxLength={120} />
      <Campo rotulo="Observação" placeholder="Garantia, frete incluso, marca…" value={c.obs} onChangeText={mudar('obs')} maxLength={500} />
    </>
  );
}

// ── Indicadores e resultado da IA ────────────────────────────────────────────
const ICONE_INDICADOR: Record<string, NomeIcone> = { dolar: 'logo-usd', ipca: 'trending-up-outline', selic: 'stats-chart-outline' };

export function Indicadores({ itens }: { itens: Indicador[] }) {
  return (
    <View className="gap-3">
      {itens.map((i) => (
        <View key={i.chave} className="flex-row items-start gap-3" style={{ opacity: i.indisponivel ? 0.6 : 1 }}>
          <Icone nome={i.indisponivel ? 'cloud-offline-outline' : (ICONE_INDICADOR[i.chave] ?? 'car-outline')} tamanho={18} cor={i.indisponivel ? CINZA : INDIGO_COMPRAS} />
          <View className="flex-1">
            <Texto variante="legenda">{i.nome}</Texto>
            <Texto variante="legenda" tom="suave">
              {i.texto}
            </Texto>
            {i.indisponivel ? null : (
              <Texto variante="legenda" tom="fraco" style={i.antigo ? { color: estado.alerta } : undefined}>
                {`${i.fonte ?? ''} · ref. ${i.referencia ?? ''}${i.antigo ? ' · último valor salvo (fonte fora do ar)' : ''}`}
              </Texto>
            )}
          </View>
        </View>
      ))}
    </View>
  );
}

/** A faixa de preço com o preço justo e as cotações marcadas (a mesma régua da web). */
function Regua({ r }: { r: NonNullable<Analise['resultado']> }) {
  const cores = useCores();
  return (
    <View style={{ height: 40, marginHorizontal: 12 }} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <View style={{ position: 'absolute', top: 16, left: 0, right: 0, height: 8, borderRadius: 4, backgroundColor: cores.superficie3 }} />
      <View style={{ position: 'absolute', top: 16, height: 8, borderRadius: 4, left: `${r.pos_min}%`, width: `${Math.max(1, r.pos_max - r.pos_min)}%`, backgroundColor: comAlfa(estado.alerta, 0.7) }} />
      <View style={{ position: 'absolute', top: 8, height: 24, width: 3, marginLeft: -1, left: `${r.pos_justo}%`, backgroundColor: VIOLETA_IA }} />
      {r.cotacoes.map((c) =>
        c.pos === null ? null : (
          <View key={c.indice} style={{ position: 'absolute', top: 8, left: `${c.pos}%`, marginLeft: -12, width: 24, height: 24, borderRadius: 12, borderWidth: 2, borderColor: cores.superficie, backgroundColor: COR_SEMAFORO[c.cor], alignItems: 'center', justifyContent: 'center' }}>
            <Texto variante="rotulo" tom="branco" allowFontScaling={false}>
              {c.letra}
            </Texto>
          </View>
        ),
      )}
    </View>
  );
}

const COR_CONFIANCA: Record<string, string> = { alta: estado.sucesso, media: estado.alerta, baixa: estado.perigo };
const EFEITO: Record<string, { icone: NomeIcone; cor: string }> = {
  sobe: { icone: 'trending-up', cor: estado.perigo },
  desce: { icone: 'trending-down', cor: estado.sucesso },
  neutro: { icone: 'remove', cor: CINZA },
};

export function ResultadoAnalise({ a }: { a: Analise }) {
  const r = a.resultado;
  if (!r) return <Aviso texto="Esta análise não tem resultado." cor={CINZA} />;
  return (
    <View className="gap-4">
      <Cartao style={{ padding: 16, gap: 14, borderColor: comAlfa(VIOLETA_IA, 0.35) }}>
        <View className="gap-1.5">
          <Texto variante="rotulo" style={{ color: VIOLETA_IA }}>
            {a.modo === 'POS' ? 'Pós-análise das cotações' : 'Pré-análise (estimativa)'}
          </Texto>
          <Texto variante="corpoForte">{a.item}</Texto>
          <Texto variante="legenda" tom="fraco">
            {`${a.criado_por ? `${a.criado_por} · ` : ''}${dataHora(a.criado_em)}`}
          </Texto>
          {r.confianca ? <Selo texto={`Confiança da IA: ${r.confianca}`} cor={COR_CONFIANCA[r.confianca_nivel] ?? CINZA} /> : null}
        </View>
        {r.resumo ? <Texto>{r.resumo}</Texto> : null}
        <View style={{ padding: 14, borderRadius: raios.md, backgroundColor: VIOLETA_IA, alignItems: 'center' }}>
          <Texto variante="legenda" tom="branco">
            Preço justo
          </Texto>
          <Texto variante="titulo2" tom="branco" numberOfLines={1} adjustsFontSizeToFit>
            {r.preco_justo}
          </Texto>
        </View>
        <View className="flex-row justify-between gap-3">
          <View>
            <Texto variante="legenda" tom="fraco">
              Mínimo
            </Texto>
            <Texto variante="corpoForte">{r.faixa_min}</Texto>
          </View>
          <View style={{ alignItems: 'flex-end' }}>
            <Texto variante="legenda" tom="fraco">
              Máximo
            </Texto>
            <Texto variante="corpoForte">{r.faixa_max}</Texto>
          </View>
        </View>
        <Regua r={r} />
        <Texto variante="legenda" tom="fraco" className="text-center">
          {`Valores em ${r.unidade}`}
        </Texto>
      </Cartao>

      {r.cotacoes.length ? (
        <Secao titulo="Cada cotação">
          {r.cotacoes.map((c) => (
            <Cartao key={c.indice} style={{ padding: 14, gap: 8, borderLeftWidth: 4, borderLeftColor: COR_SEMAFORO[c.cor] }}>
              <View className="flex-row items-center justify-between gap-3">
                <Texto variante="corpoForte" className="flex-1" numberOfLines={2}>
                  {`${c.letra}. ${c.fornecedor}`}
                </Texto>
                <Texto variante="corpoForte">{c.valor_txt}</Texto>
              </View>
              <View className="flex-row flex-wrap gap-2">
                <Selo texto={`${c.rotulo}${c.dif_txt ? ` · ${c.dif_txt} do justo` : ''}`} cor={COR_SEMAFORO[c.cor]} />
                {c.melhor ? <Selo texto="Melhor custo-benefício" cor={VIOLETA_IA} /> : null}
                {c.nota === null ? null : <Selo texto={`Nota ${c.nota}/10`} cor={CINZA} ponto={false} />}
              </View>
              {c.acrescimo_parcelado_pct === null ? null : (
                <Texto variante="legenda" tom="suave">
                  {`Parcelado custa ${c.acrescimo_parcelado_pct.toLocaleString('pt-BR', { minimumFractionDigits: 1 })}% a mais que à vista`}
                </Texto>
              )}
              {c.custo_beneficio ? <Texto variante="legenda">{c.custo_beneficio}</Texto> : null}
            </Cartao>
          ))}
        </Secao>
      ) : null}

      {r.recomendacao ? <Aviso texto={`Recomendação: ${r.recomendacao}`} cor={INDIGO_COMPRAS} /> : null}

      {r.premissas.length || r.fatores.length ? (
        <Cartao style={{ padding: 16, gap: 10 }}>
          {r.premissas.length ? <Texto variante="corpoForte">O que a IA considerou</Texto> : null}
          {r.premissas.map((p, i) => (
            <View key={i} className="flex-row gap-2">
              <Icone nome="checkmark" tamanho={16} cor={VIOLETA_IA} />
              <Texto variante="legenda" className="flex-1">
                {p}
              </Texto>
            </View>
          ))}
          {r.fatores.length ? <Texto variante="corpoForte">Fatores de hoje</Texto> : null}
          {r.fatores.map((f, i) => (
            <View key={i} className="flex-row gap-2">
              <Icone nome={EFEITO[f.efeito].icone} tamanho={16} cor={EFEITO[f.efeito].cor} />
              <Texto variante="legenda" className="flex-1">
                {`${f.fator}${f.comentario ? `: ${f.comentario}` : ''}`}
              </Texto>
            </View>
          ))}
        </Cartao>
      ) : null}

      <Secao titulo="Indicadores usados">
        <Cartao style={{ padding: 16 }}>
          <Indicadores itens={a.indicadores} />
        </Cartao>
      </Secao>

      <Aviso texto={[r.aviso, ...r.ressalvas.map((x) => `• ${x}`)].join('\n')} cor={estado.alerta} />
    </View>
  );
}
