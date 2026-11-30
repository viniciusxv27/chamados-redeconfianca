/** Peças das telas de gestão da Gestão de metas (importações, lojas, acessos). */
import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { Cartao, Icone, type NomeIcone, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { ImportacaoResumo, StatusImportacao, TipoImportacao } from '@/services/modulos/gestao_metas';
import { comAlfa, dataHora } from '@/utils/formatar';

/** "AAAA-MM" com mês de 01 a 12. */
export function mesValido(texto: string) {
  return /^\d{4}-(0[1-9]|1[0-2])$/.test(texto.trim());
}

export const COR_STATUS_IMPORTACAO: Record<StatusImportacao, string> = {
  PREVIA: estado.alerta,
  APLICADA: estado.sucesso,
  DESCARTADA: '#6B7280',
};

export const ICONE_IMPORTACAO: Record<TipoImportacao, NomeIcone> = {
  BASE: 'receipt-outline',
  BANCO: 'server-outline',
  META_VIVO: 'flag-outline',
  PLANILHA: 'time-outline',
};

export function CartaoImportacao({ imp }: { imp: ImportacaoResumo }) {
  const cores = useCores();
  return (
    <Cartao
      onPress={() => router.push({ pathname: '/modulo/gestao_metas/importacao/[id]', params: { id: String(imp.id) } } as unknown as Href)}
      acessibilidade={`Importação ${imp.tipo_nome}`}
      style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
      <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: comAlfa(marca[500], 0.12), alignItems: 'center', justifyContent: 'center' }}>
        <Icone nome={ICONE_IMPORTACAO[imp.tipo] ?? 'document-outline'} tamanho={19} cor={marca[500]} />
      </View>
      <View className="flex-1 gap-0.5">
        <Texto variante="corpoForte" numberOfLines={1}>
          {imp.tipo_nome}
        </Texto>
        <Texto variante="legenda" tom="fraco" numberOfLines={2}>
          {[imp.arquivo, imp.resumo].filter(Boolean).join(' · ')}
        </Texto>
        <Texto variante="legenda" tom="fraco">
          {[dataHora(imp.criado_em), imp.criado_por].filter(Boolean).join(' · ')}
        </Texto>
      </View>
      <Selo texto={imp.status_nome} cor={COR_STATUS_IMPORTACAO[imp.status] ?? '#6B7280'} />
      <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
    </Cartao>
  );
}

export function Aviso({ texto, tom = 'info', icone }: { texto: string; tom?: 'info' | 'aviso' | 'perigo'; icone?: NomeIcone }) {
  const cor = tom === 'perigo' ? estado.perigo : tom === 'aviso' ? estado.alerta : estado.info;
  return (
    <View style={{ flexDirection: 'row', gap: 10, padding: 12, borderRadius: 12, backgroundColor: comAlfa(cor, 0.1) }}>
      <Icone nome={icone ?? (tom === 'info' ? 'information-circle-outline' : 'alert-circle-outline')} tamanho={18} cor={cor} />
      <Texto variante="legenda" tom="suave" className="flex-1">
        {texto}
      </Texto>
    </View>
  );
}

/** Número no formato brasileiro (até `casas` decimais), ou "—". */
export function num(v: number | null | undefined, casas = 2) {
  if (v == null) return '—';
  return v.toLocaleString('pt-BR', { maximumFractionDigits: casas });
}
