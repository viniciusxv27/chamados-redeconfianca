/** Os cartões de cada aba do estoque e a unidade com serial. */
import { router } from 'expo-router';
import { View } from 'react-native';

import { Botao, Cartao, Icone, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado, fontes } from '@/constants/theme';
import type { AbaEstoque, ItemCatalogo, ItemEstoque, ItemMatriz, ItemReposicao, ItemSimples, ItemUnidade, SituacaoReposicao } from '@/services/modulos/sap';
import { reais } from '@/utils/dinheiro';

import { abrirProduto, abrirUnidades, AZUL_SAP, Barra, ChipLoja, copiar, dia, NomeProduto, Quantidade, VERDE_VOUCHER } from './pecas';

export const SITUACAO: Record<SituacaoReposicao, { rotulo: string; cor: string }> = {
  critico: { rotulo: 'Crítico', cor: '#EF4444' },
  ruptura: { rotulo: 'Ruptura', cor: '#EC4899' },
  insuficiente: { rotulo: 'Insuficiente', cor: '#F97316' },
  ok: { rotulo: 'Coberto', cor: '#22C55E' },
};
const LOJAS_A_VISTA = 6;

type Contexto = { lp: boolean; minha: string | null };

function LinhaMatriz({ i, modo, lp, minha }: Contexto & { i: ItemMatriz; modo: 'disponivel' | 'transito' }) {
  const p = i.produto;
  return (
    <Cartao onPress={() => abrirProduto(lp, p.material, minha)} acessibilidade={p.nome} style={{ padding: 14, gap: 10 }}>
      <NomeProduto p={p}>
        {i.na_loja == null ? null : <Quantidade n={i.na_loja} rotulo="na loja" cor={i.na_loja ? estado.sucesso : undefined} />}
        <Quantidade n={i.rede} rotulo="rede" />
      </NomeProduto>
      <View className="flex-row flex-wrap gap-2">
        {i.onde.slice(0, LOJAS_A_VISTA).map((o) => (
          <ChipLoja key={o.centro} o={o} onPress={() => abrirUnidades(lp, { centro: o.centro, material: p.material, modo, minha })} />
        ))}
        {i.onde.length > LOJAS_A_VISTA ? <Botao titulo={`+${i.onde.length - LOJAS_A_VISTA} lojas`} variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => abrirProduto(lp, p.material, minha)} /> : null}
      </View>
      {i.mais_perto ? (
        <Texto variante="legenda" tom="suave">
          {`Mais perto com saldo: ${i.mais_perto.nome} · ${i.mais_perto.km ?? '—'} km · ${i.mais_perto.qtd} un.`}
        </Texto>
      ) : null}
    </Cartao>
  );
}

function CartaoSimples({ i, lp, minha }: Contexto & { i: ItemSimples }) {
  const p = i.produto;
  return (
    <Cartao onPress={() => abrirProduto(lp, p.material, minha)} acessibilidade={p.nome} style={{ padding: 16, gap: 10, borderLeftWidth: 4, borderLeftColor: i.cor_categoria }}>
      <NomeProduto p={p} />
      <View className="flex-row items-end justify-between gap-3">
        <View className="flex-1">
          {i.preco ? (
            <>
              <Texto variante="titulo3">{reais(i.preco.valor)}</Texto>
              <Texto variante="legenda" tom="suave">
                {i.preco.parcela21 ? `ou 21x de ${reais(i.preco.parcela21)}` : i.preco.pix ? `PIX ${reais(i.preco.pix)}` : 'preço da tabela'}
              </Texto>
              {i.com_voucher != null ? <Texto variante="legenda" style={{ color: VERDE_VOUCHER, fontFamily: fontes.seminegrito }}>{`com o voucher: ${reais(i.com_voucher)}`}</Texto> : null}
            </>
          ) : (
            <Texto variante="legenda" tom="fraco">
              sem preço na tabela
            </Texto>
          )}
        </View>
        {i.na_loja == null ? null : <Quantidade n={i.na_loja} rotulo="na loja" cor={i.na_loja ? estado.sucesso : undefined} />}
        <Quantidade n={i.rede} rotulo={`em ${i.lojas_com_saldo} loja(s)`} />
      </View>
      {i.onde.length ? (
        <View className="flex-row flex-wrap items-center gap-2">
          {i.onde.map((o) => (
            <ChipLoja key={o.centro} o={o} onPress={() => abrirUnidades(lp, { centro: o.centro, material: p.material, modo: 'disponivel', minha })} />
          ))}
          {i.outras_lojas ? (
            <Texto variante="legenda" tom="fraco">
              {`+${i.outras_lojas} loja(s)`}
            </Texto>
          ) : null}
        </View>
      ) : null}
    </Cartao>
  );
}

export function CartaoReposicao({ i, comLoja }: { i: ItemReposicao; comLoja: boolean }) {
  const s = SITUACAO[i.situacao];
  const b = i.buscar_em;
  return (
    <Cartao onPress={() => abrirProduto(false, i.produto.material, i.centro)} acessibilidade={`${i.produto.nome}, ${s.rotulo}`} style={{ padding: 14, gap: 10 }}>
      <NomeProduto p={i.produto}>
        <Quantidade n={i.sugestao} rotulo="pedir" cor={i.sugestao ? AZUL_SAP : undefined} />
      </NomeProduto>
      <View className="flex-row flex-wrap items-center gap-2">
        <Selo texto={s.rotulo} cor={s.cor} />
        {comLoja ? <Selo texto={i.loja} cor={i.cor_loja} ponto={false} /> : null}
      </View>
      <Texto variante="legenda" tom="suave">
        {`Livre ${i.livre} · trânsito ${i.transito} · vendas ${i.v30} em 30 dias e ${i.v90} em 90`}
      </Texto>
      {i.cobertura == null ? null : (
        <View className="flex-row items-center gap-3">
          <View className="flex-1">
            <Barra partes={[{ pct: i.cobertura, cor: s.cor }]} />
          </View>
          <Texto variante="legenda">{`${i.cobertura}% do mês`}</Texto>
        </View>
      )}
      {b ? (
        <Pressionavel
          onPress={() => abrirUnidades(false, { centro: b.centro, material: i.produto.material, modo: 'disponivel', minha: i.centro })}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 34 }}>
          <Icone nome="swap-horizontal-outline" tamanho={18} cor={estado.sucesso} />
          <Texto variante="legenda" className="flex-1">{`Transferir de ${b.nome} · ${b.km ?? '—'} km · sobra ${b.sobra}`}</Texto>
        </Pressionavel>
      ) : i.sugestao ? (
        <Texto variante="legenda" tom="fraco">
          Sem sobra por perto: pedir
        </Texto>
      ) : null}
    </Cartao>
  );
}

export function CartaoUnidade({ u, lp, minha }: Contexto & { u: ItemUnidade }) {
  return (
    <Cartao onPress={() => abrirProduto(lp, u.produto.material, minha)} acessibilidade={`${u.produto.nome}, serial ${u.serial}`} style={{ padding: 14, gap: 8 }}>
      <NomeProduto p={u.produto}>{u.dias == null ? null : <Quantidade n={u.dias} rotulo="dias" cor={u.dias > 90 ? estado.perigo : undefined} />}</NomeProduto>
      <Pressionavel onPress={() => void copiar(u.serial)} disabled={!u.serial} accessibilityLabel={`Copiar o serial ${u.serial}`} style={{ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 34 }}>
        <Icone nome="copy-outline" tamanho={16} cor={AZUL_SAP} />
        <Texto variante="corpoForte">{u.serial || 'sem serial'}</Texto>
      </Pressionavel>
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={u.loja} cor={u.cor_loja} />
      </View>
      <Texto variante="legenda" tom="suave">
        {[u.deposito_nome, u.tipo_nome, u.status, u.desde ? `desde ${dia(u.desde)}` : null].filter(Boolean).join(' · ')}
      </Texto>
    </Cartao>
  );
}

function CartaoCatalogo({ i, lp, minha }: Contexto & { i: ItemCatalogo }) {
  const p = i.produto;
  return (
    <Cartao onPress={() => abrirProduto(lp, p.material, minha)} acessibilidade={p.nome} style={{ padding: 14, gap: 8 }}>
      <NomeProduto p={p}>
        <Quantidade n={i.livre} rotulo="livre" />
        <Quantidade n={i.transito} rotulo="trânsito" />
      </NomeProduto>
      <Texto variante="legenda" tom="fraco">
        {[p.fabricante, p.subcategoria, p.gama, p.descricao_sap, p.tem_cadastro ? null : 'sem nome comercial'].filter(Boolean).join(' · ')}
      </Texto>
    </Cartao>
  );
}

/** A chave da lista: uma linha por produto, por loja × produto (reposição) ou por serial (detalhado). */
export function chaveDoItem(aba: AbaEstoque, i: ItemEstoque, indice: number) {
  if (aba === 'reposicao') return `${(i as ItemReposicao).centro}-${i.produto.material}`;
  if (aba === 'detalhado') return `${i.produto.material}-${(i as ItemUnidade).serial}-${indice}`;
  return i.produto.material;
}

export function CartaoDoEstoque({ aba, item, comLoja, ...ctx }: Contexto & { aba: AbaEstoque; item: ItemEstoque; comLoja: boolean }) {
  if (aba === 'simples') return <CartaoSimples i={item as ItemSimples} {...ctx} />;
  if (aba === 'reposicao') return <CartaoReposicao i={item as ItemReposicao} comLoja={comLoja} />;
  if (aba === 'detalhado') return <CartaoUnidade u={item as ItemUnidade} {...ctx} />;
  if (aba === 'produtos') return <CartaoCatalogo i={item as ItemCatalogo} {...ctx} />;
  return <LinhaMatriz i={item as ItemMatriz} modo={aba === 'transito' ? 'transito' : 'disponivel'} {...ctx} />;
}

export function irParaVouchers(q?: string) {
  router.push({ pathname: '/modulo/sap/vouchers' as never, params: q ? { q } : {} });
}
