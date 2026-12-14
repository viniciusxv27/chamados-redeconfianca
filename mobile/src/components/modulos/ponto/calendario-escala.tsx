/**
 * O calendário mensal dos grupos de escala, nativo (14/12/2026): a semana de verdade de cada pessoa. Com a loja
 * escolhida, cada dia traz os turnos na hora do dia e quantos trabalham; tocar abre o painel do dia (quem está na
 * loja, quem está fora, a linha do tempo e o atalho para a escala da semana) e tocar numa pessoa mostra só ela, com os
 * totais do mês. Na rede, o painel mostra loja por loja. O mês troca pelas setas ou arrastando para o lado.
 */
import { useMemo, useState } from 'react';
import { PanResponder, View } from 'react-native';
import Animated, { FadeIn, SlideInLeft, SlideInRight } from 'react-native-reanimated';

import { NOMES_MES, SeletorTexto } from '@/components/modulos/ponto/gestao';
import { Botao, BotaoIcone, Cartao, Pressionavel, Texto } from '@/components/ui';
import { estado, fontes, marca } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import {
  contar,
  dataDe,
  ddmm,
  DIAS_CURTOS,
  DIAS_LONGOS,
  diasDoMes,
  diaSem,
  doisNomes,
  eixo,
  equipeNoDia,
  faixaDe,
  fimDe,
  type GrupoCalendario,
  hhmm,
  horasTexto,
  inicioDe,
  isoDe,
  mesmoMes,
  minutosDe,
  type NoDia,
  pedacos,
  porNome,
  segundaDe,
  semanaDoCiclo,
  situacaoTexto,
  somaDias,
} from '@/utils/calendario-escala';
import { comAlfa } from '@/utils/formatar';

export type FeriadoEscala = { d: string; n: string; uf: string };
const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;
const FUNDO_FERIADO = estado.alerta;

type Props = {
  grupos: GrupoCalendario[];
  feriados: FeriadoEscala[];
  hoje: string;
  /** Antes desta segunda-feira o servidor não manda as semanas salvas. */
  desde: string;
  /** Uma loja só (ou o grupo do próprio consultor); falso = a rede, loja por loja. */
  umaLoja: boolean;
  aoAbrirLoja: (id: number) => void;
  aoAbrirSemana?: (segunda: string) => void;
};

export function CalendarioEscala({ grupos, feriados, hoje: hojeIso, desde: desdeIso, umaLoja, aoAbrirLoja, aoAbrirSemana }: Props) {
  const cores = useCores();
  const hoje = useMemo(() => dataDe(hojeIso), [hojeIso]);
  const desde = useMemo(() => dataDe(desdeIso), [desdeIso]);
  const [mes, setMes] = useState(() => new Date(hoje.getFullYear(), hoje.getMonth(), 1));
  const [dia, setDia] = useState(hoje);
  const [lado, setLado] = useState(0);
  const [ocultos, setOcultos] = useState<number[]>([]);
  const [quem, setQuem] = useState('');

  const nomes = useMemo(() => [...new Set(grupos.flatMap((g) => g.gente.map((p) => p.n)))].sort((a, b) => porNome(a, b)), [grupos]);
  const pessoa = umaLoja && nomes.includes(quem) ? quem : '';
  const visiveis = useMemo(() => grupos.filter((g) => pessoa || !ocultos.includes(g.id)), [grupos, ocultos, pessoa]);
  const porFeriado = useMemo(() => {
    const m = new Map<string, string>();
    feriados.forEach((f) => m.set(f.d, [m.get(f.d), f.uf && !umaLoja ? `${f.n} (${f.uf})` : f.n].filter(Boolean).join(', ')));
    return m;
  }, [feriados, umaLoja]);

  const datas = useMemo(() => diasDoMes(mes), [mes]);
  const porDia = useMemo(() => new Map(datas.filter((d) => mesmoMes(d, mes)).map((d) => [isoDe(d), equipeNoDia(visiveis, d)])), [datas, mes, visiveis]);
  const faixa = useMemo(() => eixo([...porDia.values()]), [porDia]);
  const maximo = useMemo(() => Math.max(1, ...[...porDia.values()].map((e) => contar(e).trabalho)), [porDia]);
  const doMes = datas.filter((d) => mesmoMes(d, mes));
  const feriadosDoMes = doMes.filter((d) => porFeriado.has(isoDe(d)));
  const primeiro = mes <= desde;

  function irPara(passo: number) {
    if (passo < 0 && primeiro) return;
    const novo = new Date(mes.getFullYear(), mes.getMonth() + passo, 1);
    setLado(passo);
    setMes(novo);
    setDia(mesmoMes(novo, hoje) ? hoje : novo < desde ? desde : novo);
  }
  function voltarAHoje() {
    setLado(hoje < mes ? -1 : 1);
    setMes(new Date(hoje.getFullYear(), hoje.getMonth(), 1));
    setDia(hoje);
  }
  // Só toma o gesto quando ele é claramente para o lado: a rolagem da tela continua normal.
  const gesto = PanResponder.create({
    onMoveShouldSetPanResponder: (_e, g) => Math.abs(g.dx) > 24 && Math.abs(g.dx) > Math.abs(g.dy) * 2,
    onPanResponderRelease: (_e, g) => {
      if (Math.abs(g.dx) > 50) irPara(g.dx < 0 ? 1 : -1);
    },
  });

  const semanas = Array.from({ length: datas.length / 7 }, (_, i) => datas.slice(i * 7, i * 7 + 7));
  const totalPessoa = pessoa ? [...porDia.values()].map((e) => e.find((y) => y.p.n === pessoa)).filter((e): e is NoDia => !!e) : [];
  const ct = contar(totalPessoa);

  return (
    <View className="gap-3">
      <Cartao style={{ padding: 12, gap: 10 }}>
        <View className="flex-row items-center gap-2">
          {primeiro ? <View style={{ width: 40 }} /> : <BotaoIcone icone="chevron-back" rotulo="Mês anterior" onPress={() => irPara(-1)} />}
          <View className="flex-1 items-center">
            <Texto variante="titulo3">{`${NOMES_MES[mes.getMonth()]} ${mes.getFullYear()}`}</Texto>
          </View>
          <BotaoIcone icone="chevron-forward" rotulo="Próximo mês" onPress={() => irPara(1)} />
        </View>
        {!mesmoMes(mes, hoje) || isoDe(dia) !== hojeIso ? <Botao titulo="Hoje" icone="today-outline" variante="fantasma" tamanho="sm" onPress={voltarAHoje} /> : null}
        {umaLoja && nomes.length > 1 ? <SeletorTexto rotulo="Ver a escala de" opcoes={nomes.map((n) => ({ valor: n, nome: n }))} valor={pessoa} aoEscolher={setQuem} todos="Toda a equipe" /> : null}
        {umaLoja && grupos.length > 1 && !pessoa ? (
          <View className="flex-row flex-wrap gap-2">
            {grupos.map((g) => {
              const ligado = !ocultos.includes(g.id);
              return (
                <Pressionavel
                  key={g.id}
                  onPress={() => setOcultos((o) => (ligado ? [...o, g.id] : o.filter((x) => x !== g.id)))}
                  accessibilityState={{ selected: ligado }}
                  accessibilityLabel={`${ligado ? 'Esconder' : 'Mostrar'} ${g.nome}`}
                  style={{ flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 10, minHeight: 34, borderRadius: 999, borderWidth: 1, borderColor: ligado ? g.cor : cores.borda, opacity: ligado ? 1 : 0.45 }}>
                  <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: g.cor }} />
                  <Texto variante="legenda">{`${g.nome} · ${g.gente.length}${g.semanas > 1 ? ` · sem. ${semanaDoCiclo(g, segundaDe(dia))}/${g.semanas}` : ''}`}</Texto>
                </Pressionavel>
              );
            })}
          </View>
        ) : null}

        <View {...gesto.panHandlers}>
          <View className="flex-row">
            {DIAS_CURTOS.map((d) => (
              <View key={d} className="flex-1 items-center" style={{ paddingVertical: 4 }}>
                <Texto variante="legenda" tom="fraco">
                  {d}
                </Texto>
              </View>
            ))}
          </View>
          <Animated.View key={isoDe(mes)} entering={lado ? (lado > 0 ? SlideInRight : SlideInLeft).duration(220) : FadeIn.duration(180)}>
            {semanas.map((s) => (
              <View key={isoDe(s[0]!)} className="flex-row">
                {s.map((d) => {
                  const iso = isoDe(d);
                  const equipe = porDia.get(iso);
                  return equipe ? (
                    <CelulaDia
                      key={iso}
                      d={d}
                      equipe={equipe}
                      feriado={porFeriado.get(iso)}
                      hoje={iso === hojeIso}
                      aberto={iso === isoDe(dia)}
                      umaLoja={umaLoja}
                      pessoa={pessoa}
                      faixa={faixa}
                      cheio={contar(equipe).trabalho / maximo}
                      aoTocar={() => setDia(d)}
                    />
                  ) : (
                    <View key={iso} className="flex-1 items-center" style={{ paddingTop: 5, opacity: 0.35 }}>
                      <Texto variante="legenda" tom="fraco">
                        {String(d.getDate())}
                      </Texto>
                    </View>
                  );
                })}
              </View>
            ))}
          </Animated.View>
        </View>

        {pessoa ? (
          <Texto variante="legenda" style={{ fontFamily: fontes.seminegrito }}>
            {`${doisNomes(pessoa)}: ${plural(ct.trabalho, 'dia', 'dias')} de trabalho, ${horasTexto(totalPessoa.reduce((s, e) => s + minutosDe(e.x), 0))}, ${plural(ct.folga, 'folga', 'folgas')}${ct.feriado ? `, ${plural(ct.feriado, 'feriado', 'feriados')}` : ''}`}
          </Texto>
        ) : null}
        <Texto variante="legenda" tom="suave">
          {feriadosDoMes.length ? `Feriados do mês: ${feriadosDoMes.map((d) => `${ddmm(d)} ${porFeriado.get(isoDe(d))}`).join('; ')}` : 'Nenhum feriado nacional ou estadual neste mês.'}
        </Texto>
      </Cartao>

      <PainelDoDia
        d={dia}
        hoje={isoDe(dia) === hojeIso}
        feriado={porFeriado.get(isoDe(dia))}
        grupos={visiveis}
        umaLoja={umaLoja}
        pessoa={pessoa}
        aoVerPessoa={(n) => setQuem(n === pessoa ? '' : n)}
        aoAbrirLoja={aoAbrirLoja}
        aoAbrirSemana={aoAbrirSemana}
      />
    </View>
  );
}

function CelulaDia({ d, equipe, feriado, hoje, aberto, umaLoja, pessoa, faixa, cheio, aoTocar }: { d: Date; equipe: NoDia[]; feriado?: string; hoje: boolean; aberto: boolean; umaLoja: boolean; pessoa: string; faixa: [number, number]; cheio: number; aoTocar: () => void }) {
  const cores = useCores();
  const c = contar(equipe);
  const so = pessoa ? equipe.find((e) => e.p.n === pessoa) : undefined;
  const turnos = new Map<string, { e: NoDia; n: number }>();
  if (umaLoja && !pessoa) {
    equipe
      .filter((e) => e.x.tipo === 'trabalho')
      .forEach((e) => {
        const chave = `${e.g.id}|${faixaDe(e.x)}`;
        const atual = turnos.get(chave);
        if (atual) atual.n += 1;
        else turnos.set(chave, { e, n: 1 });
      });
  }
  const barras = [...turnos.values()];
  const largura = faixa[1] - faixa[0];
  return (
    <Pressionavel
      onPress={aoTocar}
      escala={0.95}
      accessibilityState={{ selected: aberto }}
      accessibilityLabel={`${DIAS_LONGOS[diaSem(d)]}, ${ddmm(d)}${feriado ? `, feriado: ${feriado}` : ''}: ${so ? situacaoTexto(so.x) : `${plural(c.trabalho, 'trabalha', 'trabalham')}, ${plural(c.folga + c.feriado, 'folga', 'folgam')}`}`}
      style={{
        flex: 1,
        minHeight: 62,
        margin: 1,
        padding: 4,
        gap: 2,
        borderRadius: 8,
        borderWidth: aberto ? 2 : 1,
        borderColor: aberto ? marca[500] : hoje ? marca[300] : cores.bordaSuave,
        backgroundColor: feriado ? comAlfa(FUNDO_FERIADO, 0.14) : umaLoja ? cores.superficie : comAlfa(marca[500], 0.04 + cheio * 0.16),
      }}>
      <View className="flex-row items-center justify-between">
        <Texto variante="legenda" style={{ fontFamily: hoje ? fontes.negrito : fontes.seminegrito, color: hoje ? marca[500] : cores.texto }}>
          {String(d.getDate())}
        </Texto>
        {umaLoja && !pessoa && c.trabalho ? (
          <Texto variante="legenda" tom="fraco" style={{ fontSize: 10, lineHeight: 13 }}>
            {String(c.trabalho)}
          </Texto>
        ) : null}
      </View>
      {!umaLoja ? (
        <Texto variante="corpoForte" className="text-center">
          {c.trabalho ? String(c.trabalho) : '–'}
        </Texto>
      ) : pessoa ? (
        <Texto variante="legenda" numberOfLines={2} style={{ fontSize: 10, lineHeight: 13, color: so?.x.tipo === 'trabalho' ? so.g.cor : cores.texto3 }}>
          {!so || so.x.tipo === 'vazio' ? '–' : so.x.tipo === 'trabalho' ? `${hhmm(inicioDe(so.x))}\n${hhmm(fimDe(so.x))}` : situacaoTexto(so.x)}
        </Texto>
      ) : (
        <View style={{ gap: 2 }}>
          {barras.slice(0, 5).map(({ e, n }) => (
            <View
              key={`${e.g.id}-${faixaDe(e.x)}`}
              style={{
                height: Math.min(2 + n * 1.5, 7),
                borderRadius: 3,
                backgroundColor: e.g.cor,
                marginLeft: `${((inicioDe(e.x) - faixa[0]) / largura) * 100}%`,
                width: `${((fimDe(e.x) - inicioDe(e.x)) / largura) * 100}%`,
              }}
            />
          ))}
          {barras.length > 5 ? (
            <Texto variante="legenda" tom="fraco" style={{ fontSize: 10, lineHeight: 12 }}>
              {`+${barras.length - 5}`}
            </Texto>
          ) : null}
        </View>
      )}
    </Pressionavel>
  );
}

function PainelDoDia({ d, hoje, feriado, grupos, umaLoja, pessoa, aoVerPessoa, aoAbrirLoja, aoAbrirSemana }: { d: Date; hoje: boolean; feriado?: string; grupos: GrupoCalendario[]; umaLoja: boolean; pessoa: string; aoVerPessoa: (n: string) => void; aoAbrirLoja: (id: number) => void; aoAbrirSemana?: (segunda: string) => void }) {
  const equipe = useMemo(() => equipeNoDia(grupos, d), [grupos, d]);
  const faixa = useMemo(() => {
    const segunda = segundaDe(d);
    return eixo(DIAS_CURTOS.map((_n, i) => equipeNoDia(grupos, somaDias(segunda, i))));
  }, [grupos, d]);
  const c = contar(equipe);
  const lojas = [...new Map(grupos.map((g) => [g.loja, g.loja_nome])).entries()].sort((a, b) => porNome(a[1], b[1]));
  const blocos: [string, NoDia[]][] = [
    ['Na loja', equipe.filter((e) => e.x.tipo === 'trabalho')],
    ['Fora', equipe.filter((e) => e.x.tipo === 'folga' || e.x.tipo === 'feriado')],
    ['Sem escala', equipe.filter((e) => e.x.tipo === 'vazio')],
  ];
  return (
    <Cartao style={{ padding: 14, gap: 10 }}>
      <View>
        <Texto variante="titulo3">{`${DIAS_LONGOS[diaSem(d)]}, ${ddmm(d)}${hoje ? ' · hoje' : ''}`}</Texto>
        <Texto variante="legenda" tom="suave">
          {`${plural(c.trabalho, 'trabalha', 'trabalham')}, ${plural(c.folga, 'folga', 'folgam')}${c.feriado ? `, ${c.feriado} no feriado` : ''}${c.vazio ? `, ${c.vazio} sem escala` : ''}`}
        </Texto>
        {feriado ? (
          <Texto variante="legenda" style={{ color: FUNDO_FERIADO, fontFamily: fontes.seminegrito }}>
            {feriado}
          </Texto>
        ) : null}
      </View>
      {umaLoja && aoAbrirSemana ? <Botao titulo="Escala da semana" icone="create-outline" variante="secundario" tamanho="sm" onPress={() => aoAbrirSemana(isoDe(segundaDe(d)))} /> : null}
      {umaLoja
        ? blocos
            .filter(([, l]) => l.length)
            .map(([titulo, l]) => (
              <View key={titulo} className="gap-1">
                <Texto variante="rotulo" tom="suave">
                  {`${titulo} (${l.length})`}
                </Texto>
                {titulo === 'Na loja' ? (
                  <View className="flex-row justify-between">
                    {[0, 0.5, 1].map((p) => (
                      <Texto key={p} variante="legenda" tom="fraco" style={{ fontSize: 10, lineHeight: 13 }}>
                        {hhmm(faixa[0] + (faixa[1] - faixa[0]) * p)}
                      </Texto>
                    ))}
                  </View>
                ) : null}
                {l.map((e, i) => (
                  <PessoaDoDia key={`${e.g.id}-${e.p.n}-${i}`} e={e} faixa={faixa} so={e.p.n === pessoa} aoTocar={() => aoVerPessoa(e.p.n)} />
                ))}
              </View>
            ))
        : lojas.map(([id, nome]) => <LojaDoDia key={id} nome={nome} equipe={equipe.filter((e) => e.g.loja === id)} aoTocar={() => aoAbrirLoja(id)} />)}
      {!equipe.length ? (
        <Texto variante="legenda" tom="fraco">
          Ninguém com escala neste dia.
        </Texto>
      ) : null}
    </Cartao>
  );
}

function PessoaDoDia({ e, faixa, so, aoTocar }: { e: NoDia; faixa: [number, number]; so: boolean; aoTocar: () => void }) {
  const cores = useCores();
  const largura = faixa[1] - faixa[0];
  return (
    <Pressionavel onPress={aoTocar} escala={0.99} accessibilityState={{ selected: so }} accessibilityLabel={so ? 'Voltar para toda a equipe' : `Ver só ${doisNomes(e.p.n)} no mês`} style={{ gap: 5, paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
      <View className="flex-row items-center gap-2">
        <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: e.g.cor }} />
        <Texto variante={so ? 'corpoForte' : 'corpo'} numberOfLines={1} className="flex-1">
          {doisNomes(e.p.n)}
        </Texto>
        <Texto variante="legenda" tom="suave">
          {e.x.tipo === 'trabalho' ? faixaDe(e.x) : `${e.g.nome} · ${situacaoTexto(e.x)}`}
        </Texto>
      </View>
      {e.x.tipo === 'trabalho' ? (
        <View style={{ height: 8, borderRadius: 4, backgroundColor: cores.superficie3 }}>
          {pedacos(e.x).map(([a, b]) => (
            <View key={a} style={{ position: 'absolute', top: 0, bottom: 0, borderRadius: 4, backgroundColor: e.g.cor, left: `${((a - faixa[0]) / largura) * 100}%`, width: `${((b - a) / largura) * 100}%` }} />
          ))}
        </View>
      ) : null}
    </Pressionavel>
  );
}

function LojaDoDia({ nome, equipe, aoTocar }: { nome: string; equipe: NoDia[]; aoTocar: () => void }) {
  const cores = useCores();
  const c = contar(equipe);
  const total = c.trabalho + c.folga + c.feriado;
  return (
    <Pressionavel onPress={aoTocar} escala={0.99} accessibilityLabel={`Abrir o calendário de ${nome}`} style={{ gap: 5, paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="corpo" numberOfLines={1} className="flex-1">
          {nome.replace(/^loja\s+/i, '')}
        </Texto>
        <Texto variante="legenda" tom="suave">
          {total ? `${c.trabalho} de ${total}` : 'sem escala'}
        </Texto>
      </View>
      <View style={{ height: 5, borderRadius: 3, backgroundColor: cores.superficie3 }}>
        <View style={{ height: 5, borderRadius: 3, backgroundColor: marca[500], width: `${total ? (c.trabalho / total) * 100 : 0}%` }} />
      </View>
    </Pressionavel>
  );
}
