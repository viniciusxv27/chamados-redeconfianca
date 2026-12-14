/** A gaveta do produto: preço (base e por plano), voucher Renova e onde tem, da loja mais perto para a mais longe. */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { Indicador, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { Pilulas } from '@/components/modulos/mercadinho/formulario';
import { irParaVouchers } from '@/components/modulos/sap/itens-estoque';
import { abrirUnidades, AZUL_SAP, copiar, Secao, textoDaRota, VERDE_VOUCHER } from '@/components/modulos/sap/pecas';
import { Botao, Cartao, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useProdutoSap } from '@/hooks/modulos/sap';
import type { GavetaProduto, PrecoSap } from '@/services/modulos/sap';
import { numero, reais } from '@/utils/dinheiro';

function Preco({ preco, desconto }: { preco: PrecoSap; desconto: number | null }) {
  // O preço de vitrine é o da tabela; os planos trocam o valor e as condições.
  const [grupo, setGrupo] = useState(preco.grupo);
  const g = preco.grupos.find((x) => x.grupo === grupo);
  const v = g && grupo !== preco.grupo ? { valor: g.preco, pix: g.pix, p12: g.parcela12, p21: g.parcela21, t21: g.total21 } : { valor: preco.valor, pix: preco.pix, p12: g?.parcela12 ?? preco.parcela12, p21: preco.parcela21, t21: preco.total21 };
  return (
    <Secao titulo="Preço" texto={[preco.tabela, preco.atualizado ? `tabela de ${preco.atualizado}` : null, preco.pelo_nome ? 'achado pelo nome do produto' : null].filter(Boolean).join(' · ')}>
      {preco.grupos.length > 1 ? <Pilulas opcoes={preco.grupos.map((x) => ({ valor: x.grupo, rotulo: x.grupo }))} valor={grupo} aoMudar={setGrupo} /> : null}
      <Cartao style={{ paddingHorizontal: 16, paddingVertical: 10 }}>
        <Texto variante="titulo1">{reais(v.valor)}</Texto>
        {v.pix != null ? <LinhaValor rotulo="PIX / Vivo Pay" valor={reais(v.pix)} /> : null}
        {v.p12 != null ? <LinhaValor rotulo="12x sem juros" valor={reais(v.p12)} /> : null}
        {v.p21 != null ? <LinhaValor rotulo={`21x (total ${reais(v.t21)})`} valor={reais(v.p21)} /> : null}
        {desconto ? <LinhaValor rotulo="Com o voucher Renova" valor={reais(Math.max(0, v.valor - desconto))} destaque cor={VERDE_VOUCHER} /> : null}
      </Cartao>
    </Secao>
  );
}

function Voucher({ d }: { d: GavetaProduto }) {
  const r = d.renova;
  const antigos = d.renova_historico.filter((h) => !h.vigente);
  return (
    <Secao titulo="Voucher Renova">
      <Cartao style={{ padding: 16, gap: 6 }}>
        {r ? (
          <>
            <Texto variante="titulo3" style={{ color: VERDE_VOUCHER }}>
              {reais(r.desconto)}
            </Texto>
            <Texto variante="legenda" tom="suave">
              {`Na troca do usado (${r.modelo})${r.ate ? `, até ${r.ate}` : r.desde ? `, pela tabela de preços de ${r.desde}` : ''}`}
            </Texto>
          </>
        ) : (
          <Texto variante="legenda" tom="suave">
            Sem voucher vigente para este produto.
          </Texto>
        )}
        {antigos.map((h) => (
          <Texto key={`${h.de}-${h.desconto}`} variante="legenda" tom="fraco">
            {`${reais(h.desconto)} de ${h.de} a ${h.ate}`}
          </Texto>
        ))}
        <Botao titulo="Consultar vouchers antigos" variante="fantasma" tamanho="sm" onPress={() => irParaVouchers(d.produto.nome)} />
      </Cartao>
    </Secao>
  );
}

export default function ProdutoSap() {
  const p = useLocalSearchParams<{ material: string; minha?: string; lp?: string }>();
  const lp = textoDaRota(p.lp) === '1';
  const minha = textoDaRota(p.minha);
  const q = useProdutoSap(lp, textoDaRota(p.material) ?? '', minha);
  const d = q.data;

  return (
    <TelaModulo
      titulo={d?.produto.nome ?? 'Produto'}
      subtitulo={lp ? 'Estoque LP' : 'Estoque SAP'}
      esqueleto="detalhe"
      carregando={q.isPending}
      erro={q.isError && !d ? q.error : undefined}
      aoAtualizar={() => void q.refetch()}
      atualizando={q.isRefetching}>
      {d ? (
        <>
          <View style={{ gap: 4 }}>
            <Texto tom="suave">{[d.produto.cor, d.produto.categoria, d.produto.subcategoria, d.produto.fabricante].filter(Boolean).join(' · ')}</Texto>
            <Texto variante="legenda" tom="fraco">
              {d.produto.descricao_sap}
            </Texto>
            <Botao titulo={`Material ${d.produto.material}`} icone="copy-outline" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => void copiar(d.produto.material)} />
          </View>
          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Livre na rede" valor={numero(d.livre_rede)} icone="cube-outline" cor={estado.sucesso} />
            <Indicador rotulo="Em trânsito" valor={numero(d.transito_rede)} icone="car-outline" cor={AZUL_SAP} />
          </View>
          {d.preco ? (
            <Preco key={d.produto.material} preco={d.preco} desconto={d.renova?.desconto ?? null} />
          ) : (
            <Texto variante="legenda" tom="fraco">
              Sem preço na tabela.
            </Texto>
          )}
          <Voucher d={d} />
          <Secao titulo="Onde tem" texto={d.minha ? `Da mais perto de ${d.minha} para a mais longe. Toque para ver os seriais.` : 'Toque para ver os seriais.'}>
            {d.lojas.length ? (
              d.lojas.map((l) => (
                <Cartao
                  key={l.centro}
                  onPress={() => abrirUnidades(lp, { centro: l.centro, material: d.produto.material, modo: l.livre ? 'disponivel' : 'transito', minha })}
                  acessibilidade={`${l.nome}: ${l.livre} livres`}
                  style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12, borderLeftWidth: 4, borderLeftColor: l.cor.forte }}>
                  <View className="flex-1">
                    <Texto variante="corpoForte">{l.nome}</Texto>
                    <Texto variante="legenda" tom="suave">
                      {[l.minha ? 'a loja escolhida' : l.km != null ? `${l.km} km` : null, l.transito ? `${l.transito} a caminho` : null].filter(Boolean).join(' · ')}
                    </Texto>
                  </View>
                  <Texto variante="titulo3">{numero(l.livre)}</Texto>
                </Cartao>
              ))
            ) : (
              <Texto variante="legenda" tom="fraco">
                Sem saldo na rede agora.
              </Texto>
            )}
          </Secao>
        </>
      ) : null}
    </TelaModulo>
  );
}
