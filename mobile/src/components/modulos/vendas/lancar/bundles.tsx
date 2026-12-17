/**
 * "Bundle disponível" (14/12/2026): os acessórios das campanhas publicadas e vigentes de /vendas/bundles/ para os
 * aparelhos do carrinho, como na tela /vendas/nova/ da web. Vale UM acessório de cada oferta por aparelho; o preço
 * é fechado (sem Vivo+) e o servidor confere tudo de novo ao gravar (slv.registrar_venda → ContextoBundle).
 */
import { useMemo, useState } from 'react';
import { View } from 'react-native';

import { Botao, Icone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useBundlesVenda } from '@/hooks/modulos/vendas';
import { useCores } from '@/providers/tema';
import type { SugestaoBundle } from '@/services/modulos/vendas';
import { reais } from '@/utils/dinheiro';

import { Bloco } from './pecas';
import { mudarRascunho, produtoDoBundle, type Rascunho } from './rascunho';

export const ROXO_BUNDLE = '#7C3AED';
const LIMITE = 6;

type Oferta = SugestaoBundle & { com: string[] };

/** "31/12/2026": termina em até 4 dias? (a web pinta a validade de âmbar) */
function terminaLogo(ate: string) {
  const [d, m, a] = String(ate || '').split('/').map(Number);
  if (!d || !m || !a) return false;
  return (new Date(a, m - 1, d, 23, 59).getTime() - Date.now()) / 86_400_000 <= 4;
}

/** O que ainda dá para oferecer: some a sugestão quando todos os aparelhos já usaram aquela oferta. */
export function ofertasDisponiveis(r: Rascunho, porAparelho: Record<string, SugestaoBundle[]>): Oferta[] {
  const vistas = new Map<string, { s: SugestaoBundle; aparelhos: number; oferta: string; com: string[] }>();
  r.produtos
    .filter((p) => p.categoria_slv === 'aparelho' && p.preco_id && !p.bundle)
    .forEach((a) => {
      (porAparelho[String(a.preco_id)] ?? []).forEach((s) => {
        const oferta = `${s.campanha_id}:${s.oferta_id}`;
        const k = `${oferta}:${s.preco_id}`;
        const v = vistas.get(k) ?? { s, aparelhos: 0, oferta, com: [] };
        v.aparelhos += 1;
        if (!v.com.includes(a.nome)) v.com.push(a.nome);
        if (Number(s.valor) < Number(v.s.valor)) v.s = s;
        vistas.set(k, v);
      });
    });
  const usados: Record<string, number> = {};
  r.produtos.forEach((p) => {
    if (p.bundle) {
      const o = `${p.bundle.campanha_id}:${p.bundle.oferta_id}`;
      usados[o] = (usados[o] ?? 0) + 1;
    }
  });
  return [...vistas.values()]
    .filter((x) => (usados[x.oferta] ?? 0) < x.aparelhos)
    .map((x) => ({ ...x.s, com: x.com }))
    .sort((a, b) => Number(a.valor) - Number(b.valor));
}

export function OfertasBundle({ r }: { r: Rascunho }) {
  const cores = useCores();
  const [tudo, setTudo] = useState(false);
  const ids = useMemo(
    () => [...new Set(r.produtos.filter((p) => p.categoria_slv === 'aparelho' && p.preco_id && !p.bundle).map((p) => p.preco_id))].sort((a, b) => a - b),
    [r.produtos],
  );
  const q = useBundlesVenda(ids, r.plano_anterior.segmentacao);
  const lista = useMemo(() => ofertasDisponiveis(r, q.data ?? {}), [r, q.data]);
  if (!lista.length) return null;
  const nomes = [...new Set(lista.flatMap((s) => s.com))];
  const mostrar = tudo ? lista : lista.slice(0, LIMITE);

  return (
    <Bloco titulo={lista.length === 1 ? '1 oferta de bundle' : `${lista.length} ofertas de bundle`}>
      <View className="flex-row items-start gap-2">
        <Icone nome="gift-outline" tamanho={20} cor={ROXO_BUNDLE} />
        <Texto variante="legenda" tom="suave" className="flex-1">
          {`Comprando junto com ${nomes.join(' ou ')}. Vale um de cada oferta por aparelho.`}
        </Texto>
      </View>
      {mostrar.map((s) => {
        const valor = Number(s.valor);
        const de = Number(s.de) || Number(s.tabela) || 0;
        const economia = de - valor;
        return (
          <View key={`${s.campanha_id}:${s.oferta_id}:${s.preco_id}`} className="gap-2 rounded-xl p-3" style={{ borderWidth: 1, borderColor: `${ROXO_BUNDLE}55`, backgroundColor: cores.superficie }}>
            <View className="flex-row items-start gap-2">
              <Texto variante="corpoForte" className="flex-1">
                {s.nome}
              </Texto>
              {economia > 0 ? (
                <Texto variante="legenda" style={{ color: estado.sucesso }}>
                  {`-${Math.round((economia / de) * 100)}%`}
                </Texto>
              ) : null}
            </View>
            <View className="flex-row flex-wrap items-baseline gap-2">
              <Texto variante="titulo3" style={{ color: ROXO_BUNDLE }}>
                {reais(valor)}
              </Texto>
              {economia > 0 ? (
                <Texto variante="legenda" tom="fraco" style={{ textDecorationLine: 'line-through' }}>
                  {reais(de)}
                </Texto>
              ) : null}
            </View>
            {economia > 0 ? (
              <Texto variante="legenda" style={{ color: estado.sucesso }}>
                {`O cliente economiza ${reais(economia)}`}
              </Texto>
            ) : null}
            <Texto variante="legenda" tom="fraco">
              {[s.campanha, nomes.length > 1 ? `com ${s.com.join(' ou ')}` : null].filter(Boolean).join(' · ')}
            </Texto>
            <Texto variante="legenda" style={terminaLogo(s.ate) ? { color: estado.alerta } : undefined} tom={terminaLogo(s.ate) ? undefined : 'fraco'}>
              {`Válida até ${s.ate}`}
            </Texto>
            <Botao
              titulo="Adicionar"
              icone="add"
              tamanho="sm"
              onPress={() => mudarRascunho((x) => ({ ...x, produtos: [...x.produtos, produtoDoBundle(s, x.pagamentos, x.plano_anterior.segmentacao)] }))}
            />
          </View>
        );
      })}
      {lista.length > LIMITE ? <Botao titulo={tudo ? 'Mostrar menos' : `Ver todas as ${lista.length} ofertas`} variante="fantasma" tamanho="sm" onPress={() => setTudo((t) => !t)} /> : null}
    </Bloco>
  );
}
