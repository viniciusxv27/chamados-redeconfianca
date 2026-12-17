/** Peças das telas da Visão SAP: seletor por texto, linha da auditoria, produto, loja com saldo e barra. */
import * as Clipboard from 'expo-clipboard';
import type { Href } from 'expo-router';
import { router } from 'expo-router';
import type { ReactNode } from 'react';
import { Alert, View } from 'react-native';

import { Cartao, Icone, type NomeIcone, Pressionavel, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, fontes, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { LinhaSap, LojaComSaldo, Opcao, ProdutoSap } from '@/services/modulos/sap';
import { reais } from '@/utils/dinheiro';
import { comAlfa, dataHora } from '@/utils/formatar';

export const AZUL_SAP = '#0284C7';
export const VERDE_VOUCHER = '#16A34A';

/** '2026-12-14' → '14/12/2026' sem passar por fuso (é dia, não instante). */
export function dia(iso: string | null | undefined) {
  if (!iso) return '—';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

/** Os parâmetros da rota chegam como texto ou lista; '' conta como não veio. */
export function textoDaRota(v: string | string[] | undefined) {
  const t = Array.isArray(v) ? v[0] : v;
  return t || undefined;
}

/** O Seletor do app trabalha com número; aqui a escolha é o texto do filtro da web. */
export function SeletorTexto({ rotulo, opcoes, valor, aoMudar, todos }: { rotulo: string; opcoes: (Opcao & { detalhe?: string })[]; valor: string | undefined; aoMudar: (v: string | undefined) => void; todos?: string }) {
  const lista = todos ? [{ valor: '', rotulo: todos }, ...opcoes] : opcoes;
  const indice = lista.findIndex((o) => o.valor === (valor ?? ''));
  return (
    <Seletor
      rotulo={rotulo}
      placeholder={todos ?? 'Escolher'}
      itens={lista.map((o, i) => ({ id: i, nome: o.rotulo, detalhe: 'detalhe' in o ? o.detalhe : undefined }))}
      valor={indice < 0 ? null : indice}
      aoEscolher={(i) => aoMudar(lista[i]?.valor || undefined)}
    />
  );
}

export function Secao({ titulo, texto, children }: { titulo: string; texto?: string; children: ReactNode }) {
  return (
    <View style={{ gap: 10 }}>
      <View style={{ gap: 2 }}>
        <Texto variante="titulo3">{titulo}</Texto>
        {texto ? (
          <Texto variante="legenda" tom="suave">
            {texto}
          </Texto>
        ) : null}
      </View>
      {children}
    </View>
  );
}

export function AvisoSap({ texto, cor = estado.alerta, icone = 'alert-circle-outline', onPress }: { texto: string; cor?: string; icone?: NomeIcone; onPress?: () => void }) {
  return (
    <Pressionavel
      onPress={onPress}
      disabled={!onPress}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 12, borderRadius: raios.md, backgroundColor: comAlfa(cor, 0.12), opacity: 1 }}>
      <Icone nome={icone} tamanho={18} cor={cor} />
      <Texto variante="legenda" className="flex-1">
        {texto}
      </Texto>
      {onPress ? <Icone nome="chevron-forward" tamanho={16} cor={cor} /> : null}
    </Pressionavel>
  );
}

/** Barra horizontal com um ou mais pedaços (percentuais de 0 a 100). */
export function Barra({ partes, altura = 8 }: { partes: { pct: number; cor: string }[]; altura?: number }) {
  const cores = useCores();
  return (
    <View style={{ flexDirection: 'row', height: altura, borderRadius: altura / 2, overflow: 'hidden', backgroundColor: cores.superficie3 }}>
      {partes.map((p, i) => (p.pct > 0 ? <View key={i} style={{ width: `${Math.min(p.pct, 100)}%`, backgroundColor: p.cor }} /> : null))}
    </View>
  );
}

export async function copiar(texto: string) {
  await Clipboard.setStringAsync(texto);
  Alert.alert('Copiado', texto);
}

// ── Auditoria ────────────────────────────────────────────────────────────────

export const COR_TIPO = (tipo: string | null) => ((tipo ?? '').includes('SEM NF') ? estado.perigo : (tipo ?? '').includes('NÃO ENCONTRADA') ? estado.alerta : AZUL_SAP);

export function SituacaoLinha({ l }: { l: LinhaSap }) {
  return (
    <View className="flex-row flex-wrap gap-2">
      <Selo texto={l.resolvida ? 'Resolvida' : 'Aberta'} cor={l.resolvida ? estado.sucesso : estado.alerta} />
      {l.estado === 'pendente' ? <Selo texto="Ainda pendente no SAP" cor={estado.perigo} /> : null}
      {l.estado === 'aguardando' ? <Selo texto="Aguardando leitura" cor={estado.info} /> : null}
      {!l.ativa ? <Selo texto={l.estado === 'corrigida' ? 'Corrigida no SAP' : 'Saiu do SAP'} cor={estado.sucesso} /> : null}
    </View>
  );
}

export function CartaoLinha({ l }: { l: LinhaSap }) {
  return (
    <Cartao onPress={() => router.push(`/modulo/sap/linha/${l.id}` as Href)} acessibilidade={`Venda ${l.venda ?? 'sem número'}, ${l.tipo ?? ''}`} style={{ padding: 14, gap: 8 }}>
      <View className="flex-row items-start justify-between gap-3">
        <View className="flex-1" style={{ gap: 2 }}>
          <Texto variante="corpoForte" numberOfLines={1}>
            {l.venda ? `#${l.venda}` : 'Sem venda no Vivo GO'}
          </Texto>
          <Texto variante="legenda" tom="suave" numberOfLines={1}>
            {`${dia(l.data_venda)} · ${l.loja ?? '—'}${l.nota ? ` · NF ${l.nota}` : ''}`}
          </Texto>
        </View>
        {l.diferenca ? (
          <Texto variante="corpoForte" tom="perigo">
            {reais(l.diferenca)}
          </Texto>
        ) : null}
      </View>
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={l.tipo ?? '—'} cor={COR_TIPO(l.tipo)} ponto={false} />
        {l.conferir_imei ? <Selo texto="Conferir" cor={estado.alerta} /> : null}
      </View>
      {l.tambem ? (
        <Texto variante="legenda" tom="fraco">
          {`também: ${l.tambem.toLowerCase()}`}
        </Texto>
      ) : null}
      <Texto variante="legenda" numberOfLines={1}>
        {[l.cliente, l.produto].filter(Boolean).join(' · ') || '—'}
      </Texto>
      {l.diferente ? (
        <Texto variante="legenda" tom="suave" numberOfLines={3}>
          {l.diferente}
        </Texto>
      ) : null}
      <SituacaoLinha l={l} />
      {l.quem ? (
        <Texto variante="legenda" tom="fraco">
          {`${l.resolvida ? 'por' : 'reaberta por'} ${l.quem} em ${dataHora(l.quando)}`}
        </Texto>
      ) : null}
    </Cartao>
  );
}

// ── Estoque ──────────────────────────────────────────────────────────────────

export function abrirProduto(lp: boolean, material: string, minha?: string | null) {
  router.push({ pathname: '/modulo/sap/produto' as never, params: { material, ...(minha ? { minha } : {}), ...(lp ? { lp: '1' } : {}) } });
}

export function abrirUnidades(lp: boolean, p: { centro: string; material: string; modo: 'disponivel' | 'transito'; minha?: string | null }) {
  router.push({ pathname: '/modulo/sap/unidades' as never, params: { centro: p.centro, material: p.material, modo: p.modo, ...(p.minha ? { minha: p.minha } : {}), ...(lp ? { lp: '1' } : {}) } });
}

export function NomeProduto({ p, children }: { p: ProdutoSap; children?: ReactNode }) {
  return (
    <View className="flex-row items-start gap-3">
      <View className="flex-1" style={{ gap: 2 }}>
        <Texto variante="corpoForte" numberOfLines={2}>
          {p.nome}
        </Texto>
        <Texto variante="legenda" tom="suave" numberOfLines={1}>
          {[p.cor, p.material, p.categoria].filter(Boolean).join(' · ')}
        </Texto>
        {p.voucher ? (
          <Texto variante="legenda" style={{ color: VERDE_VOUCHER, fontFamily: fontes.seminegrito }}>
            {`Voucher Renova ${reais(p.voucher.desconto)}${p.voucher.ate ? ` até ${dia(p.voucher.ate).slice(0, 5)}` : ''}`}
          </Texto>
        ) : null}
      </View>
      {children}
    </View>
  );
}

/** Quantidade em destaque à direita do produto. */
export function Quantidade({ n, rotulo, cor }: { n: number; rotulo: string; cor?: string }) {
  return (
    <View style={{ alignItems: 'flex-end' }}>
      <Texto variante="titulo3" style={cor ? { color: cor } : undefined}>
        {n.toLocaleString('pt-BR')}
      </Texto>
      <Texto variante="legenda" tom="fraco">
        {rotulo}
      </Texto>
    </View>
  );
}

/** Loja com saldo: tocar mostra os seriais dela. */
export function ChipLoja({ o, onPress }: { o: LojaComSaldo; onPress: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={onPress}
      escala={0.95}
      accessibilityLabel={`${o.nome}: ${o.qtd} unidades. Ver os seriais`}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 34, paddingHorizontal: 10, borderRadius: 999, borderWidth: 1, borderColor: o.minha ? o.cor : cores.borda, backgroundColor: cores.superficie }}>
      <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: o.cor }} />
      <Texto variante="legenda">{o.nome}</Texto>
      <Texto variante="legenda" style={{ fontFamily: fontes.negrito }}>
        {String(o.qtd)}
      </Texto>
      {o.km ? (
        <Texto variante="legenda" tom="fraco">
          {`${o.km} km`}
        </Texto>
      ) : null}
    </Pressionavel>
  );
}
