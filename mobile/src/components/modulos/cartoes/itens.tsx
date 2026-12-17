/**
 * Os itens da compra com a marca "É do Mercadinho" (16/12/2026): compra do Mercadinho de C$ que veio com outras
 * coisas no mesmo chamado. Item sem a marca é do Mercadinho; o valor se divide na proporção dos itens (desconto ou
 * frete entram na conta), como `cartoes.models.Gasto.separacao`.
 */
import { View } from 'react-native';

import { Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import type { ItemCompra } from '@/services/modulos/cartoes';
import { reais } from '@/utils/dinheiro';

import { Alternar } from './pecas';

const centavos = (v: number) => Math.round(v * 100);

/** As duas partes do valor do gasto: {mercadinho, outros} ou null quando não há mistura. */
export function dividirValor(itens: ItemCompra[], valor: number) {
  const outros = itens.filter((i) => i.mercadinho === false);
  if (!outros.length) return null;
  const dele = itens.filter((i) => i.mercadinho !== false);
  const soma = itens.reduce((t, i) => t + (Number(i.valor_total) || 0), 0);
  const parteItens = dele.reduce((t, i) => t + (Number(i.valor_total) || 0), 0);
  const parte = soma ? centavos((valor * parteItens) / soma) / 100 : dele.length ? valor : 0;
  return { mercadinho: parte, outros: (centavos(valor) - centavos(parte)) / 100, n_mercadinho: dele.length, n_outros: outros.length };
}

export function ItensDaCompra({
  itens,
  mercadinho,
  valor,
  limite = 20,
  aoMarcar,
  ocupado,
  titulo = 'ITENS',
}: {
  itens: ItemCompra[];
  mercadinho: boolean;
  valor: number;
  limite?: number;
  /** Sem ela, a lista só mostra. */
  aoMarcar?: (posicao: number, doMercadinho: boolean) => void;
  ocupado?: boolean;
  titulo?: string;
}) {
  if (!itens.length) return null;
  const partes = mercadinho ? dividirValor(itens, valor) : null;
  return (
    <View className="gap-2">
      <Texto variante="rotulo" tom="suave">
        {`${titulo} (${itens.length})`}
      </Texto>
      {mercadinho && aoMarcar ? (
        <Texto variante="legenda" tom="fraco">
          Vem tudo marcado como do Mercadinho: desmarque o que não é.
        </Texto>
      ) : null}
      {itens.slice(0, limite).map((i, n) => (
        <View key={n} className="gap-1">
          <Texto variante="legenda" tom={mercadinho && i.mercadinho === false ? 'fraco' : 'suave'} numberOfLines={2}>
            {`${i.quantidade} × ${i.produto} — ${reais(i.valor_total)}`}
          </Texto>
          {mercadinho && aoMarcar ? (
            <Alternar rotulo="É do Mercadinho" valor={i.mercadinho !== false} aoMudar={(v) => (ocupado ? undefined : aoMarcar(n, v))} />
          ) : mercadinho && i.mercadinho === false ? (
            <Texto variante="legenda" tom="fraco">
              Fora do Mercadinho
            </Texto>
          ) : null}
        </View>
      ))}
      {itens.length > limite ? (
        <Texto variante="legenda" tom="fraco">
          {`… e mais ${itens.length - limite} itens (ver no portal).`}
        </Texto>
      ) : null}
      {partes ? (
        <View className="gap-0.5 rounded-xl p-3" style={{ backgroundColor: `${estado.info}14` }}>
          <Texto variante="corpoForte">{`Mercadinho: ${reais(partes.mercadinho)} (${partes.n_mercadinho} ${partes.n_mercadinho === 1 ? 'item' : 'itens'})`}</Texto>
          <Texto variante="legenda" tom="suave">
            {`Outros itens: ${reais(partes.outros)} (${partes.n_outros}). Desconto ou frete entram na proporção; o chamado sai com as duas listas.`}
          </Texto>
        </View>
      ) : null}
    </View>
  );
}
