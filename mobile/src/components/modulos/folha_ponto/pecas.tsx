/** Peças da Folha de Ponto: cor do módulo, selo de situação e o cartão de uma folha na lista. */
import { router, type Href } from 'expo-router';
import { View } from 'react-native';

import { Cartao, Icone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { FolhaResumo } from '@/services/modulos/folha_ponto';
import { comAlfa } from '@/utils/formatar';

export const COR_FOLHA = '#14B8A6';

export function SeloFolha({ folha }: { folha: FolhaResumo }) {
  if (folha.assinada) return <Selo texto="Assinada" cor={estado.sucesso} />;
  if (folha.semanal) return <Selo texto="Semanal · prévia" cor="#6B7280" />;
  return <Selo texto="Pendente de assinatura" cor={estado.alerta} />;
}

export function CartaoFolha({ folha, mostrarPessoa = false }: { folha: FolhaResumo; mostrarPessoa?: boolean }) {
  const cores = useCores();
  const cor = folha.assinada ? estado.sucesso : folha.semanal ? '#6B7280' : estado.alerta;
  return (
    <Cartao
      onPress={() => router.push({ pathname: '/modulo/folha_ponto/[id]', params: { id: String(folha.id) } } as unknown as Href)}
      acessibilidade={`Folha de ${folha.competencia}`}
      style={{ padding: 16, gap: 10 }}>
      <View className="flex-row items-center gap-3">
        <View style={{ width: 42, height: 42, borderRadius: 12, backgroundColor: comAlfa(cor, 0.13), alignItems: 'center', justifyContent: 'center' }}>
          <Icone nome={folha.assinada ? 'checkmark-done' : 'finger-print'} tamanho={21} cor={cor} />
        </View>
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={1}>
            {mostrarPessoa && folha.pessoa ? folha.pessoa.nome : folha.competencia}
          </Texto>
          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
            {mostrarPessoa ? `${folha.competencia}${folha.pessoa?.setor ? ` · ${folha.pessoa.setor}` : ''}` : folha.periodo ?? folha.periodicidade ?? ''}
          </Texto>
        </View>
        <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} />
      </View>
      <View className="flex-row flex-wrap items-center gap-2">
        <SeloFolha folha={folha} />
        {folha.total_trabalhadas ? (
          <Texto variante="legenda" tom="suave">
            {folha.total_trabalhadas} trabalhadas
          </Texto>
        ) : null}
        {folha.total_saldo ? (
          <Texto variante="legenda" tom="fraco">
            · saldo {folha.total_saldo}
          </Texto>
        ) : null}
        {folha.dias_faltosos ? (
          <Texto variante="legenda" style={{ color: estado.perigo }}>
            · {folha.dias_faltosos} falta(s)
          </Texto>
        ) : null}
      </View>
    </Cartao>
  );
}
