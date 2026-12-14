/**
 * A conta do calendário dos grupos de escala: a mesma de static/tangerino/escala_unida.js. Vale a semana salva de cada
 * pessoa e, no que ninguém mexeu, o horário do grupo dela (na semana do revezamento daquela data).
 */
export type DiaGrupo = { t: [number, number][]; i?: [number, number] | null; f?: boolean };
/** Dia salvo: 0 folga, 1 feriado, null em branco ou os turnos em minutos do dia. */
export type DiaSalvo = 0 | 1 | null | { t: [number, number][] };
export type PessoaCalendario = { n: string; s: Record<string, DiaSalvo[]> };
export type GrupoCalendario = {
  id: number;
  nome: string;
  cor: string;
  loja: number;
  loja_nome: string;
  pessoas: number;
  semanas: number;
  ciclo: string;
  dias: Record<string, Record<string, DiaGrupo>>;
  feriados?: Record<string, number[]>;
  sem_grupo?: boolean;
  gente: PessoaCalendario[];
};
export type Situacao = { tipo: 'trabalho' | 'folga' | 'feriado' | 'vazio'; t: [number, number][]; i?: [number, number] | null };
export type NoDia = { g: GrupoCalendario; p: PessoaCalendario; x: Situacao };
export type Contagem = { trabalho: number; folga: number; feriado: number; vazio: number };

export const DIAS_CURTOS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'];
export const DIAS_LONGOS = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo'];
const DIA_MS = 86400000;
const dois = (n: number) => String(n).padStart(2, '0');

export const dataDe = (iso: string) => {
  const [a, m, d] = iso.split('-').map(Number);
  return new Date(a!, m! - 1, d!);
};
export const isoDe = (d: Date) => `${d.getFullYear()}-${dois(d.getMonth() + 1)}-${dois(d.getDate())}`;
export const diaSem = (d: Date) => (d.getDay() + 6) % 7;
export const somaDias = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
export const segundaDe = (d: Date) => somaDias(d, -diaSem(d));
export const ddmm = (d: Date) => `${dois(d.getDate())}/${dois(d.getMonth() + 1)}`;
export const mesmoMes = (a: Date, b: Date) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth();
export const hhmm = (min: number) => {
  const m = ((Math.round(min) % 1440) + 1440) % 1440;
  return `${dois(Math.floor(m / 60))}:${dois(m % 60)}`;
};
export const horasTexto = (min: number) => {
  const r = Math.round(min % 60);
  return `${Math.floor(min / 60)}h${r ? dois(r) : ''}`;
};

/**
 * Ordem alfabética sem acento e sem localeCompare: no Android (Hermes) cada localeCompare é lentíssimo, e o mês da rede
 * inteira pede dezenas de milhares — o app ficava parado por mais de um minuto.
 */
const chaves = new Map<string, string>();
export function chaveDe(nome: string) {
  let c = chaves.get(nome);
  if (c === undefined) {
    c = nome.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    chaves.set(nome, c);
  }
  return c;
}
export function porNome(a: string, b: string) {
  const x = chaveDe(a);
  const y = chaveDe(b);
  return x < y ? -1 : x > y ? 1 : 0;
}

const VAZIO: Situacao = { tipo: 'vazio', t: [] };
const FOLGA: Situacao = { tipo: 'folga', t: [] };
const FERIADO: Situacao = { tipo: 'feriado', t: [] };

export function semanaDoCiclo(g: GrupoCalendario, segunda: Date) {
  if (g.semanas <= 1) return 1;
  const n = Math.floor(Math.round((segunda.getTime() - dataDe(g.ciclo).getTime()) / DIA_MS) / 7);
  return (((n % g.semanas) + g.semanas) % g.semanas) + 1;
}

export function doGrupo(g: GrupoCalendario, data: Date): Situacao {
  if (g.sem_grupo) return VAZIO;
  const n = String(semanaDoCiclo(g, segundaDe(data)));
  const d = diaSem(data);
  const dia = g.dias[n]?.[String(d)];
  if (dia) return { tipo: 'trabalho', t: dia.t, i: dia.i };
  return g.feriados?.[n]?.includes(d) ? FERIADO : FOLGA;
}

export function daPessoa(g: GrupoCalendario, p: PessoaCalendario, data: Date): Situacao {
  const semana = p.s[isoDe(segundaDe(data))];
  if (!semana) return doGrupo(g, data);
  const v = semana[diaSem(data)];
  if (v === 0) return FOLGA;
  if (v === 1) return FERIADO;
  return v ? { tipo: 'trabalho', t: v.t } : VAZIO;
}

export const inicioDe = (x: Situacao) => x.t[0]?.[0] ?? 0;
export const fimDe = (x: Situacao) => x.t[x.t.length - 1]?.[1] ?? 0;
export const faixaDe = (x: Situacao) => `${hhmm(inicioDe(x))}–${hhmm(fimDe(x))}`;
export const situacaoTexto = (x: Situacao) => ({ trabalho: () => faixaDe(x), folga: () => 'Folga', feriado: () => 'Feriado', vazio: () => 'Sem escala' })[x.tipo]();
export const minutosDe = (x: Situacao) => x.t.reduce((s, [a, b]) => s + (b - a), 0) - (x.i ? x.i[1] - x.i[0] : 0);

/** Os pedaços trabalhados do dia (sem o intervalo), para desenhar na linha do tempo. */
export function pedacos(x: Situacao): [number, number][] {
  return x.t.flatMap(([a, b]): [number, number][] => (x.i && x.i[0] >= a && x.i[1] <= b ? [[a, x.i[0]], [x.i[1], b]] : [[a, b]])).filter(([a, b]) => b > a);
}

/** Todo mundo dos grupos no dia, por horário de entrada. */
export function equipeNoDia(grupos: GrupoCalendario[], data: Date): NoDia[] {
  const ordem = (e: NoDia) => (e.x.tipo === 'trabalho' ? inicioDe(e.x) : 9999);
  return grupos.flatMap((g) => g.gente.map((p) => ({ g, p, x: daPessoa(g, p, data) }))).sort((a, b) => ordem(a) - ordem(b) || porNome(a.p.n, b.p.n));
}

export function contar(equipe: { x: Situacao }[]): Contagem {
  const c: Contagem = { trabalho: 0, folga: 0, feriado: 0, vazio: 0 };
  equipe.forEach((e) => {
    c[e.x.tipo] += 1;
  });
  return c;
}

/** Do começo ao fim do expediente nos dias pedidos, com meia hora de respiro dos dois lados. */
export function eixo(equipes: NoDia[][]): [number, number] {
  const turnos = equipes.flat().filter((e) => e.x.tipo === 'trabalho');
  if (!turnos.length) return [480, 1080];
  const ini = Math.min(...turnos.map((e) => inicioDe(e.x)));
  const fim = Math.max(...turnos.map((e) => fimDe(e.x)));
  return [Math.max(0, Math.floor(ini / 60) * 60 - 30), Math.ceil(fim / 60) * 60 + 30];
}

/** Os dias da grade do mês, de segunda a domingo (com os dias vizinhos que completam as semanas). */
export function diasDoMes(mes: Date): Date[] {
  const ultimo = new Date(mes.getFullYear(), mes.getMonth() + 1, 0);
  const saida: Date[] = [];
  for (let d = segundaDe(mes); d <= ultimo || diaSem(d); d = somaDias(d, 1)) saida.push(d);
  return saida;
}

export function doisNomes(nome: string) {
  return nome
    .trim()
    .split(/\s+/)
    .filter((p) => !/^(d[aeo]s?|e)$/i.test(p))
    .slice(0, 2)
    .map((p) => p.charAt(0).toUpperCase() + p.slice(1).toLowerCase())
    .join(' ');
}
