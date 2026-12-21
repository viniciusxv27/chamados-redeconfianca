/**
 * Desenha os blocos do Painel Diário, das Parciais, do Resultado e do resumo da abertura (os mesmos que a web
 * desenha em templates/vendas/painel/_blocos.html). Tabela larga: o nome fica parado e o resto rola de lado.
 */
import { type Href, router } from 'expo-router';
import { memo, type ReactNode, useMemo, useState } from 'react';
import { Alert, Image, ScrollView, View } from 'react-native';

import { Cartao, Chip, EstadoVazio, Icone, type NomeIcone, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado, fontes, marca } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { Bloco, CardPilar, Celula, CorMeta, Filtros, LinhaTabela } from '@/services/modulos/vendas_gestao';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

import { irParaVenda } from './pecas';

const COR: Record<Exclude<CorMeta, ''>, string> = { ok: estado.sucesso, atencao: estado.alerta, ruim: estado.perigo };
const SITUACAO: Record<Exclude<CorMeta, ''>, string> = { ok: 'vai bater a meta', atencao: 'perto da meta', ruim: 'longe da meta' };
const corDe = (c: string | undefined, padrao: string) => COR[c as 'ok'] ?? padrao;

export type AcoesBlocos = {
  /** Linha, pílula ou "voltar" que troca o filtro inteiro da tela. */
  aoFiltrar?: (q: Filtros) => void;
  /** Cartão da abertura do Painel. */
  aoAbrirPagina?: (slug: string) => void;
};

export function Blocos({ blocos, ...acoes }: { blocos: Bloco[] } & AcoesBlocos) {
  return (
    <>
      {blocos.map((b, i) => (
        <UmBloco key={`${b.tipo}-${i}`} b={b} {...acoes} />
      ))}
    </>
  );
}

function UmBloco({ b, aoFiltrar, aoAbrirPagina }: { b: Bloco } & AcoesBlocos) {
  const cores = useCores();
  switch (b.tipo) {
    case 'kpis':
      return (
        <Parte titulo={b.titulo}>
          <View className="flex-row flex-wrap gap-3">
            {b.itens.map((k, i) => (
              <Cartao key={i} style={{ flexBasis: '46%', flexGrow: 1, padding: 14, gap: 4, ...(k.cor ? { borderColor: comAlfa(COR[k.cor], 0.5) } : null) }}>
                <Texto variante="legenda" tom="suave" numberOfLines={2}>
                  {k.rot}
                </Texto>
                <Texto variante="titulo3" style={k.cor ? { color: COR[k.cor] } : undefined} numberOfLines={1} adjustsFontSizeToFit>
                  {k.val}
                </Texto>
                {k.sub ? (
                  <Texto variante="legenda" tom="fraco">
                    {k.sub}
                  </Texto>
                ) : null}
              </Cartao>
            ))}
          </View>
        </Parte>
      );
    case 'semaforo':
      return (
        <Parte titulo={b.titulo} sub="A barra é quanto o pilar deve fechar no mês, no ritmo de hoje, comparado com a meta.">
          <Cartao style={{ padding: 16, gap: 14 }}>
            {b.itens.map((i) => {
              const cor = i.sem_meta ? cores.texto3 : corDe(i.cor, cores.texto3);
              return (
                <View key={i.p} style={{ gap: 5 }}>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {i.rot}
                    </Texto>
                    <Texto variante="legenda" style={{ color: cor }}>
                      {i.sem_meta || !i.cor ? 'sem meta' : SITUACAO[i.cor]}
                    </Texto>
                    <Texto variante="corpoForte" style={{ color: cor }}>
                      {i.sem_meta ? '—' : i.pct}
                    </Texto>
                  </View>
                  <Trilho pct={i.sem_meta ? 0 : i.largura} cor={cor} />
                  <Texto variante="legenda" tom="fraco">
                    {i.sem_meta ? `vendido ${i.real}` : `vendido ${i.real} de ${i.meta} · falta ${i.falta}`}
                  </Texto>
                </View>
              );
            })}
          </Cartao>
        </Parte>
      );
    case 'pilares':
      return (
        <Parte titulo={b.titulo}>
          {b.cards.map((c) => (
            <Pilar key={c.p} c={c} />
          ))}
        </Parte>
      );
    case 'minis':
      return (
        <Parte titulo={b.titulo}>
          {b.cards.map((m, i) => (
            <Cartao key={i} style={{ padding: 14, gap: 8 }}>
              <Texto variante="corpoForte">{m.rot}</Texto>
              <Pares itens={m.linhas} />
            </Cartao>
          ))}
        </Parte>
      );
    case 'tabela':
      return (
        <Parte titulo={b.titulo} sub={b.sub}>
          <Tabela b={b} aoFiltrar={aoFiltrar} />
        </Parte>
      );
    case 'podio':
      return (
        <Parte titulo={b.titulo}>
          <View className="flex-row items-end gap-2">
            {b.itens.map((p) => (
              <Cartao key={p.pos} style={{ flex: 1, padding: 10, gap: 4, alignItems: 'center', paddingBottom: p.pos === 1 ? 26 : p.pos === 2 ? 16 : 10 }}>
                {p.foto ? (
                  <Image source={{ uri: p.foto }} style={{ width: 46, height: 46, borderRadius: 23 }} accessibilityIgnoresInvertColors />
                ) : (
                  <View style={{ width: 46, height: 46, borderRadius: 23, backgroundColor: comAlfa(marca[500], 0.14), alignItems: 'center', justifyContent: 'center' }}>
                    <Texto variante="corpoForte" tom="marca">
                      {p.ini}
                    </Texto>
                  </View>
                )}
                <Texto variante="titulo3" tom="marca">{`${p.pos}º`}</Texto>
                <Texto variante="legenda" style={{ fontFamily: fontes.seminegrito, textAlign: 'center' }} numberOfLines={2}>
                  {p.nome}
                </Texto>
                {p.sub ? (
                  <Texto variante="legenda" tom="fraco" style={{ textAlign: 'center', fontSize: 11 }} numberOfLines={2}>
                    {p.sub}
                  </Texto>
                ) : null}
                <Texto variante="corpoForte">{p.val}</Texto>
              </Cartao>
            ))}
          </View>
        </Parte>
      );
    case 'linhas':
      return (
        <Parte titulo={b.titulo} sub={b.sub}>
          <Cartao style={{ padding: 14, gap: 16 }}>
            {b.series.map((s) => (
              <Serie key={s.nome} s={s} />
            ))}
          </Cartao>
        </Parte>
      );
    case 'barras':
      return (
        <Parte titulo={b.titulo} sub={b.sub}>
          <Cartao style={{ padding: 14, gap: 12 }}>
            {b.itens.length ? null : (
              <Texto variante="legenda" tom="fraco">
                Nada para mostrar.
              </Texto>
            )}
            {b.itens.map((i, k) => (
              <View key={k} style={{ gap: 4 }}>
                <View className="flex-row gap-2">
                  <Texto variante="legenda" className="flex-1" numberOfLines={1}>
                    {i.rot}
                  </Texto>
                  <Texto variante="legenda" style={{ fontFamily: fontes.negrito }}>
                    {i.val}
                  </Texto>
                </View>
                <Trilho pct={i.pct} cor={i.neg ? estado.perigo : corDe(i.cor, marca[500])} />
              </View>
            ))}
          </Cartao>
        </Parte>
      );
    case 'donuts':
      return (
        <Parte titulo={b.titulo} sub={b.sub}>
          <Cartao style={{ padding: 14, gap: 12 }}>
            {b.itens.map((d, k) => {
              const cor = corDe(d.cor, cores.texto3);
              return (
                <View key={k} style={{ gap: 4 }}>
                  <View className="flex-row gap-2">
                    <Texto variante="legenda" className="flex-1">
                      {d.rot}
                    </Texto>
                    <Texto variante="corpoForte" style={{ color: cor }}>
                      {d.txt}
                    </Texto>
                  </View>
                  <Trilho pct={d.pct ?? 0} cor={cor} />
                  {d.sub ? (
                    <Texto variante="legenda" tom="fraco">
                      {d.sub}
                    </Texto>
                  ) : null}
                </View>
              );
            })}
          </Cartao>
        </Parte>
      );
    case 'aviso':
      return (
        <Cartao style={{ padding: 14, flexDirection: 'row', gap: 10, backgroundColor: comAlfa(estado.info, 0.06) }}>
          <Icone nome="information-circle-outline" tamanho={20} cor={estado.info} />
          <View className="flex-1 gap-0.5">
            <Texto variante="corpoForte">{b.titulo}</Texto>
            <Texto variante="legenda" tom="suave">
              {b.txt}
            </Texto>
          </View>
        </Cartao>
      );
    case 'texto':
      return (
        <Parte titulo={b.titulo}>
          {b.grupos.map((g, i) => (
            <Cartao key={i} style={{ padding: 14, gap: 6 }}>
              <Texto variante="corpoForte" style={{ color: corDe(g.cor, cores.texto) }}>
                {g.tit}
              </Texto>
              {g.itens.map((t, k) => (
                <Texto key={k} variante="legenda" tom="suave">{`• ${t}`}</Texto>
              ))}
            </Cartao>
          ))}
        </Parte>
      );
    case 'pesos':
      return (
        <Parte titulo="Pesos do BSC" sub="À esquerda, loja com fibra (tem meta de Fixa); à direita, sem fibra.">
          <Cartao style={{ paddingHorizontal: 14, paddingVertical: 6 }}>
            {b.linhas.map((l) => (
              <View key={l.rot} className="flex-row py-2">
                <Texto variante="legenda" className="flex-1">
                  {l.rot}
                </Texto>
                <Texto variante="corpoForte" style={{ width: 64, textAlign: 'right' }}>{`${l.com}%`}</Texto>
                <Texto variante="legenda" tom="fraco" style={{ width: 64, textAlign: 'right' }}>{`${l.sem}%`}</Texto>
              </View>
            ))}
          </Cartao>
        </Parte>
      );
    case 'chips':
      return (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
          {b.itens.map((c, i) => (
            <Chip key={i} rotulo={c.rot} ativo={c.ativo} onPress={() => aoFiltrar?.(c.q)} />
          ))}
        </ScrollView>
      );
    case 'voltar':
      return (
        <Pressionavel onPress={() => aoFiltrar?.(b.q)} accessibilityLabel={b.rot} style={{ flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start', paddingVertical: 6 }}>
          <Icone nome="arrow-back" tamanho={16} cor={marca[500]} />
          <Texto variante="corpoForte" tom="marca">
            {b.rot}
          </Texto>
        </Pressionavel>
      );
    case 'home':
      return (
        <>
          {b.secoes.map((s) => (
            <Parte key={s.titulo} titulo={s.titulo}>
              <View className="flex-row flex-wrap gap-3">
                {s.paginas.map((p) => (
                  <Cartao key={p.slug} onPress={() => aoAbrirPagina?.(p.slug)} acessibilidade={p.rot} style={{ flexBasis: '46%', flexGrow: 1, padding: 14, gap: 6 }}>
                    <Icone nome={ICONE_PAGINA[p.slug] ?? 'grid-outline'} tamanho={22} cor={marca[500]} />
                    <Texto variante="corpoForte">{p.rot}</Texto>
                    <Texto variante="legenda" tom="fraco" numberOfLines={3}>
                      {p.desc}
                    </Texto>
                  </Cartao>
                ))}
              </View>
            </Parte>
          ))}
        </>
      );
    case 'grade':
      return <Blocos blocos={b.blocos} aoFiltrar={aoFiltrar} aoAbrirPagina={aoAbrirPagina} />;
    default:
      return null;
  }
}

const ICONE_PAGINA: Record<string, NomeIcone> = {
  resultados: 'pie-chart-outline',
  evolutivo: 'trending-up-outline',
  historico: 'time-outline',
  produtividade: 'speedometer-outline',
  bsc: 'trophy-outline',
  desafios: 'flag-outline',
  matinal: 'cafe-outline',
  zerados: 'alert-circle-outline',
  conferencia: 'checkbox-outline',
  consultar: 'search-outline',
  oportunidade: 'locate-outline',
  attach: 'attach-outline',
  detalhado: 'list-outline',
  'detalhado-fixas': 'wifi-outline',
  novatos: 'leaf-outline',
  operacoes: 'settings-outline',
};

function Parte({ titulo, sub, children }: { titulo?: string; sub?: string; children: ReactNode }) {
  return (
    <View className="gap-2">
      {titulo ? <Texto variante="titulo3">{titulo}</Texto> : null}
      {sub ? (
        <Texto variante="legenda" tom="fraco">
          {sub}
        </Texto>
      ) : null}
      {children}
    </View>
  );
}

function Trilho({ pct, cor }: { pct: number; cor: string }) {
  const cores = useCores();
  return (
    <View style={{ height: 8, borderRadius: 4, backgroundColor: cores.superficie3 }}>
      <View style={{ height: 8, borderRadius: 4, width: `${Math.max(0, Math.min(100, pct || 0))}%`, backgroundColor: cor }} />
    </View>
  );
}

function Pares({ itens }: { itens: [string, string][] }) {
  return (
    <View>
      {itens.map(([r, v], i) => (
        <View key={i} className="flex-row items-center justify-between gap-3 py-1">
          <Texto variante="legenda" tom="suave" className="flex-1">
            {r}
          </Texto>
          <Texto variante="legenda" style={{ fontFamily: fontes.negrito }}>
            {v}
          </Texto>
        </View>
      ))}
    </View>
  );
}

/** O cartão do pilar: o que importa à vista (vendido, meta, falta, projeção) e o resto em "Ver detalhes". */
function Pilar({ c }: { c: CardPilar }) {
  const cores = useCores();
  const [aberto, setAberto] = useState(false);
  const cor = c.sem_meta ? cores.texto3 : corDe(c.proj_cor, cores.texto3);
  const [meta, real, proj] = c.mes;
  return (
    <Cartao style={{ padding: 16, gap: 10 }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="titulo3" className="flex-1">
          {c.rot}
        </Texto>
        <Selo texto={c.sem_meta || !c.proj_cor ? 'sem meta' : SITUACAO[c.proj_cor]} cor={cor} />
      </View>
      <View className="flex-row items-end justify-between gap-3">
        <View className="flex-1">
          <Texto variante="legenda" tom="fraco">
            Vendido no mês
          </Texto>
          <Texto variante="titulo2" numberOfLines={1} adjustsFontSizeToFit>
            {real?.[1] ?? '—'}
          </Texto>
        </View>
        {c.sem_meta ? null : (
          <View style={{ alignItems: 'flex-end' }}>
            <Texto variante="titulo2" style={{ color: cor }}>
              {c.proj_txt}
            </Texto>
            <Texto variante="legenda" tom="fraco">
              da meta (projeção)
            </Texto>
          </View>
        )}
      </View>
      {c.sem_meta ? (
        <Texto variante="legenda" tom="fraco">
          Este pilar não tem meta cadastrada no mês.
        </Texto>
      ) : (
        <>
          <Trilho pct={c.falta_pct} cor={cor} />
          <Texto variante="legenda" tom="suave">
            {`Meta ${meta?.[1] ?? '—'} · falta ${c.falta}. No ritmo de hoje, fecha o mês com ${proj?.[1] ?? '—'}.`}
          </Texto>
        </>
      )}
      <Pressionavel onPress={() => setAberto(!aberto)} accessibilityLabel={aberto ? 'Esconder detalhes' : 'Ver detalhes'} style={{ flexDirection: 'row', alignItems: 'center', gap: 4, paddingVertical: 4 }}>
        <Texto variante="legenda" tom="marca" className="flex-1" style={{ fontFamily: fontes.seminegrito }}>
          {aberto ? 'Esconder detalhes' : 'Ver detalhes'}
        </Texto>
        <Icone nome={aberto ? 'chevron-up' : 'chevron-down'} tamanho={14} cor={marca[500]} />
      </Pressionavel>
      {aberto ? (
        <View className="gap-2">
          <Texto variante="rotulo" tom="fraco">
            Dia
          </Texto>
          <Pares itens={c.dia} />
          <Texto variante="rotulo" tom="fraco">
            Atingimento
          </Texto>
          {c.ating.map(([r, v, cr]) => (
            <View key={r} className="flex-row justify-between gap-3 py-1">
              <Texto variante="legenda" tom="suave" className="flex-1">
                {r}
              </Texto>
              <Texto variante="corpoForte" style={{ color: corDe(cr, cores.texto) }}>
                {v}
              </Texto>
            </View>
          ))}
          <Texto variante="rotulo" tom="fraco">
            Qualidade
          </Texto>
          <Pares itens={[...c.qual, [`Mês × Mês (${c.mxm_sub})`, c.mxm], [`Ano × Ano (${c.axa_sub})`, c.axa]]} />
          {(c.subs ?? []).map((s) => (
            <View key={s.rot} className="gap-1">
              <Texto variante="rotulo" tom="fraco">
                {s.rot}
              </Texto>
              <Pares itens={s.linhas} />
            </View>
          ))}
        </View>
      ) : null}
    </Cartao>
  );
}

/** Série do Evolutivo: colunas com o valor escrito (a web desenha linha em SVG; os números são os mesmos). */
function Serie({ s }: { s: { nome: string; cor: string; pontos: { rot: string; val: string; pct: number }[] } }) {
  const cor = /^#/.test(s.cor) ? s.cor : marca[500];
  return (
    <View className="gap-2">
      <View className="flex-row items-center gap-2">
        <View style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: cor }} />
        <Texto variante="corpoForte">{s.nome}</Texto>
      </View>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 10 }}>
        {s.pontos.map((p, i) => (
          <View key={i} accessibilityLabel={`${p.rot}: ${p.val}`} style={{ alignItems: 'center', width: 70, gap: 4 }}>
            <View style={{ height: 80, width: 26, justifyContent: 'flex-end' }}>
              <View style={{ height: `${Math.max(3, Math.min(100, p.pct))}%`, borderRadius: 5, backgroundColor: cor }} />
            </View>
            <Texto variante="legenda" style={{ fontSize: 11, fontFamily: fontes.negrito }} numberOfLines={1} adjustsFontSizeToFit>
              {p.val}
            </Texto>
            <Texto variante="legenda" tom="fraco" style={{ fontSize: 11 }}>
              {p.rot}
            </Texto>
          </View>
        ))}
      </ScrollView>
    </View>
  );
}

// ── Tabela: colunas até o nome ficam paradas; o resto rola de lado ──

const ALTURA = 44;
const DE_CARA = 15;
const DE_CADA_VEZ = 100;
type BlocoTabela = Extract<Bloco, { tipo: 'tabela' }>;

const texto = (c: Celula | undefined) => (c == null || c.v === '' ? (c?.ic ? '•' : '') : String(c.v));

function Tabela({ b, aoFiltrar }: { b: BlocoTabela; aoFiltrar?: (q: Filtros) => void }) {
  const cores = useCores();
  const [mostra, setMostra] = useState(DE_CARA);
  const { fixas, larguras } = useMemo(() => {
    const nome = b.cols.findIndex((c, i) => /\bnome\b/.test(c.cls) || /\bnome\b/.test(b.linhas[0]?.cels[i]?.cls ?? ''));
    const fixas = nome >= 0 && nome <= 1 ? nome + 1 : 1;
    const amostra = b.linhas.slice(0, 60);
    const larguras = b.cols.map((c, i) => {
      const maior = Math.max(...c.rot.split(' ').map((p) => p.length + 1), ...amostra.map((l) => texto(l.cels[i]).length), texto(b.total?.cels[i]).length);
      const largura = maior * 7.6 + 18;
      return i < fixas ? (i === fixas - 1 ? Math.min(150, Math.max(96, largura)) : Math.min(60, Math.max(36, largura))) : Math.min(210, Math.max(62, largura));
    });
    return { fixas, larguras };
  }, [b]);

  if (!b.linhas.length) return <EstadoVazio icone="file-tray-outline" titulo={b.vazio || 'Nada para mostrar'} />;
  const linhas = b.linhas.slice(0, mostra);
  const resta = b.linhas.length - linhas.length;
  const abrir = (l: LinhaTabela) => {
    if (l.q) return aoFiltrar ? () => aoFiltrar(l.q as Filtros) : undefined;
    return l.href ? () => irPeloHref(l.href as string) : undefined;
  };
  const parte = (de: number, ate: number) => (
    <View>
      <View style={{ flexDirection: 'row', height: ALTURA, backgroundColor: cores.superficie2 }}>
        {b.cols.slice(de, ate).map((c, i) => (
          <View key={i} style={{ width: larguras[de + i], paddingHorizontal: 8, justifyContent: 'center' }}>
            <Texto variante="rotulo" tom="suave" numberOfLines={2} style={{ textAlign: ehNumero(b.linhas[0]?.cels[de + i]) ? 'right' : 'left', letterSpacing: 0 }}>
              {c.rot}
            </Texto>
          </View>
        ))}
      </View>
      {linhas.map((l, i) => (
        <LinhaDaTabela key={i} cels={l.cels} cls={l.cls} de={de} ate={ate} larguras={larguras} aoTocar={abrir(l)} toque={de === 0} />
      ))}
      {b.total ? <LinhaDaTabela cels={b.total.cels} cls="total" de={de} ate={ate} larguras={larguras} /> : null}
    </View>
  );
  return (
    <View className="gap-2">
      <Cartao style={{ flexDirection: 'row', paddingVertical: 4, boxShadow: undefined }}>
        <View style={{ borderRightWidth: 1, borderRightColor: cores.borda }}>{parte(0, fixas)}</View>
        <ScrollView horizontal showsHorizontalScrollIndicator style={{ flex: 1 }}>
          {parte(fixas, b.cols.length)}
        </ScrollView>
      </Cartao>
      {resta > 0 || mostra > DE_CARA ? (
        <View className="flex-row gap-4">
          {resta > 0 ? (
            <Pressionavel onPress={() => setMostra(mostra + DE_CADA_VEZ)} accessibilityLabel="Ver mais linhas" style={{ paddingVertical: 6 }}>
              <Texto variante="legenda" tom="marca" style={{ fontFamily: fontes.seminegrito }}>
                {resta <= DE_CADA_VEZ ? `Ver todas as ${b.linhas.length} linhas` : `Ver mais ${DE_CADA_VEZ} (faltam ${resta})`}
              </Texto>
            </Pressionavel>
          ) : null}
          {mostra > DE_CARA ? (
            <Pressionavel onPress={() => setMostra(DE_CARA)} accessibilityLabel="Mostrar menos" style={{ paddingVertical: 6 }}>
              <Texto variante="legenda" tom="suave">
                Mostrar menos
              </Texto>
            </Pressionavel>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

const ehNumero = (c: Celula | undefined) => /\b(num|at-|sobe|desce|pos)/.test(c?.cls ?? '');

const LinhaDaTabela = memo(function LinhaDaTabela({
  cels,
  cls,
  de,
  ate,
  larguras,
  aoTocar,
  toque = false,
}: {
  cels: Celula[];
  cls: string;
  de: number;
  ate: number;
  larguras: number[];
  aoTocar?: () => void;
  toque?: boolean;
}) {
  const cores = useCores();
  const forte = /grupo|total|meta/.test(cls);
  const conteudo = cels.slice(de, ate).map((c, i) => {
    const cor = /at-ok|sobe/.test(c.cls) ? estado.sucesso : /at-atencao/.test(c.cls) ? estado.alerta : /at-ruim|desce/.test(c.cls) ? estado.perigo : /\bmut\b/.test(c.cls) ? cores.texto3 : undefined;
    const nome = toque && i === ate - de - 1;
    return (
      <View key={i} style={{ width: larguras[de + i], paddingHorizontal: 8, justifyContent: 'center', paddingLeft: nome && /filho/.test(cls) ? 16 : 8 }}>
        <Texto
          variante="legenda"
          numberOfLines={nome ? 2 : 1}
          onPress={c.tit && !aoTocar ? () => Alert.alert(texto(c) || 'Detalhe', c.tit) : undefined}
          style={{ textAlign: ehNumero(c) ? 'right' : 'left', color: cor ?? (nome && aoTocar ? marca[500] : cores.texto), fontSize: 12, lineHeight: 16, fontFamily: forte || /forte|at-/.test(c.cls) ? fontes.negrito : fontes.media }}>
          {texto(c)}
        </Texto>
      </View>
    );
  });
  const estilo = { flexDirection: 'row' as const, height: ALTURA, borderTopWidth: 1, borderTopColor: cores.bordaSuave, backgroundColor: forte ? cores.superficie2 : undefined };
  return aoTocar ? (
    <Pressionavel onPress={aoTocar} escala={0.99} accessibilityLabel={`Abrir ${texto(cels[0])}`} style={estilo}>
      {conteudo}
    </Pressionavel>
  ) : (
    <View style={estilo}>{conteudo}</View>
  );
});

function irPeloHref(href: string) {
  const venda = /^\/vendas\/(\d+)\/?$/.exec(href);
  if (venda) return irParaVenda(Number(venda[1]));
  const d1 = /^\/vendas\/d1\/?\?.*venda=(\d+)/.exec(href);
  if (d1) return router.push({ pathname: '/modulo/vendas/d1/[id]', params: { id: d1[1] } } as unknown as Href);
  return void abrirNoPortal(href);
}
