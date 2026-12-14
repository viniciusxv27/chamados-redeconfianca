/**
 * Formulário padronizado de abertura de chamado (13/12/2026): as mesmas regras de tickets/formularios.py
 * (`ler_respostas`), para a pessoa ver o erro antes de enviar. Quem decide continua sendo o servidor, que devolve
 * os erros como `campo_<chave>`.
 */
import type { CampoFormulario } from '@/services/tipos';

export const MAX_ARQUIVO_CAMPO = 100 * 1024 * 1024;
const LIMITE: Partial<Record<CampoFormulario['tipo'], number>> = { texto: 1000, texto_longo: 10000 };

/** Sem acento, minúsculo e com espaços simples (tickets.formularios.normalizar). */
export function normalizar(t: string) {
  return t
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();
}

const soDigitos = (t: string) => t.replace(/\D/g, '');

export function cpfValido(cpf: string) {
  const d = soDigitos(cpf);
  if (d.length !== 11 || /^(\d)\1{10}$/.test(d)) return false;
  return [9, 10].every((n) => {
    let soma = 0;
    for (let i = 0; i < n; i++) soma += Number(d[i]) * (n + 1 - i);
    return ((soma * 10) % 11) % 10 === Number(d[n]);
  });
}

/** CNPJ numérico ou alfanumérico (Receita, 07/2026): letras valem o código ASCII − 48; os 2 dígitos finais são números. */
export function cnpjValido(cnpj: string) {
  const c = cnpj.replace(/[^0-9A-Za-z]/g, '').toUpperCase();
  if (!/^[0-9A-Z]{12}[0-9]{2}$/.test(c) || /^(.)\1{13}$/.test(c)) return false;
  const v = [...c].map((x) => x.charCodeAt(0) - 48);
  return [12, 13].every((n) => {
    const pesos = n === 12 ? [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2] : [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2];
    const resto = pesos.reduce((s, p, i) => s + v[i]! * p, 0) % 11;
    return (resto < 2 ? 0 : 11 - resto) === v[n];
  });
}

/** CPF até 11 dígitos; passou disso (ou tem letra), CNPJ. */
export function mascaraDocumento(t: string) {
  const c = t.replace(/[^0-9A-Za-z]/g, '').toUpperCase().slice(0, 14);
  const junta = (partes: [number, number, string][]) => partes.map(([a, b, sep]) => (c.length > a ? (a ? sep : '') + c.slice(a, b) : '')).join('');
  if (/^\d*$/.test(c) && c.length <= 11) return junta([[0, 3, ''], [3, 6, '.'], [6, 9, '.'], [9, 11, '-']]);
  return junta([[0, 2, ''], [2, 5, '.'], [5, 8, '.'], [8, 12, '/'], [12, 14, '-']]);
}

export function mascaraTelefone(t: string) {
  let d = soDigitos(t);
  if (d.startsWith('55') && d.length > 11) d = d.slice(2);
  d = d.slice(0, 11);
  if (d.length <= 2) return d;
  const corte = d.length > 10 ? 7 : 6;
  return `(${d.slice(0, 2)}) ${d.slice(2, corte)}${d.length > corte ? `-${d.slice(corte)}` : ''}`;
}

export function mascaraDataCampo(t: string) {
  const d = soDigitos(t).slice(0, 8);
  return [d.slice(0, 2), d.slice(2, 4), d.slice(4)].filter(Boolean).join('/');
}

function dataValida(t: string) {
  const m = t.match(/^(\d{2})\/(\d{2})\/(\d{4})$/);
  if (!m) return false;
  const [dia, mes, ano] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const q = new Date(ano, mes - 1, dia);
  return ano >= 1900 && ano <= 2100 && q.getFullYear() === ano && q.getMonth() === mes - 1 && q.getDate() === dia;
}

/** "chave=V1|V2": o campo só é obrigatório com uma dessas respostas no outro (aí `obrigatorio` não conta). */
export function exigido(campo: CampoFormulario, valores: Record<string, string>) {
  const regra = campo.obrigatorio_quando ?? '';
  const corte = regra.indexOf('=');
  if (corte < 0) return campo.obrigatorio;
  const aceitos = regra
    .slice(corte + 1)
    .split('|')
    .map(normalizar)
    .filter(Boolean);
  return aceitos.includes(normalizar(valores[regra.slice(0, corte).trim()] ?? ''));
}

function erroDoValor(campo: CampoFormulario, v: string): string | null {
  switch (campo.tipo) {
    case 'texto':
    case 'texto_longo':
      return v.length > LIMITE[campo.tipo]! ? `Use no máximo ${LIMITE[campo.tipo]} caracteres.` : null;
    case 'numero':
      return /^-?(\d{1,3}(\.\d{3})+|\d+)([.,]\d+)?$/.test(v.replace(/ /g, '')) ? null : 'Informe um número.';
    case 'data':
      return dataValida(v) ? null : 'Informe uma data válida (dia/mês/ano).';
    case 'moeda':
      return /\d/.test(v) && !/^\s*-/.test(v) ? null : 'Informe um valor em reais (ex.: 1.234,56).';
    case 'cpf_cnpj': {
      const c = v.replace(/[^0-9A-Za-z]/g, '');
      if (c.length === 11 && /^\d+$/.test(c)) return cpfValido(c) ? null : 'CPF inválido: confira os números.';
      if (c.length === 14) return cnpjValido(c) ? null : 'CNPJ inválido: confira os números e letras.';
      return 'Informe um CPF (11 dígitos) ou CNPJ (14 dígitos) válido.';
    }
    case 'email':
      return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v) && v.length <= 254 ? null : 'Informe um e-mail válido.';
    case 'telefone':
      return [10, 11].includes(soDigitos(v).length) ? null : 'Informe o telefone com DDD (10 ou 11 dígitos).';
    default:
      return null;
  }
}

/** Erros por `campo_<chave>` — os mesmos nomes que o servidor devolve. */
export function validarCampos(campos: CampoFormulario[], valores: Record<string, string>, arquivos: Record<string, { tamanho?: number } | undefined>) {
  const erros: Record<string, string> = {};
  for (const c of campos) {
    const nome = `campo_${c.chave}`;
    if (c.tipo === 'arquivo') {
      const a = arquivos[c.chave];
      if (!a) {
        if (exigido(c, valores)) erros[nome] = 'Anexe o arquivo.';
      } else if ((a.tamanho ?? 0) > MAX_ARQUIVO_CAMPO) erros[nome] = 'O arquivo pode ter até 100 MB.';
      continue;
    }
    const v = (valores[c.chave] ?? '').trim();
    const erro = v ? erroDoValor(c, v) : exigido(c, valores) ? `Preencha "${c.rotulo}".` : null;
    if (erro) erros[nome] = erro;
  }
  return erros;
}
