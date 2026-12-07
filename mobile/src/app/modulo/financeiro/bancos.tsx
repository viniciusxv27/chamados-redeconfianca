import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { AZUL_FINANCEIRO, COR_PAGAR } from '@/components/modulos/financeiro/pecas';
import { Botao, Cartao, EstadoVazio, Icone, Selo, Texto } from '@/components/ui';
import { useBancos } from '@/hooks/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/**
 * Contas bancárias (/financeiro/bancos/): saldo de cada uma e o que falta conciliar. Cadastro fica no portal.
 * Conta com saldo editado à mão ("Ajustar saldo", no extrato) aparece com o selo "Ajustado à mão".
 */
export default function Bancos() {
  const { data, isPending, error, refetch, isRefetching } = useBancos();
  return (
    <TelaModulo titulo="Contas bancárias" subtitulo={data ? `Saldo ${reais(data.saldo_total)}` : undefined} carregando={isPending} erro={error} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          {data.pode_editar ? (
            <Botao titulo="Cadastrar ou editar conta (portal)" icone="create-outline" variante="secundario" onPress={() => void abrirNoPortal('/financeiro/bancos/', 'Contas bancárias')} />
          ) : null}
          {data.contas.length ? (
            <View className="gap-3">
              {data.contas.map((c) => (
                <Cartao key={c.id} onPress={() => router.push(`/modulo/financeiro/conta/${c.id}` as Href)} style={{ padding: 16, gap: 8, opacity: c.ativa ? 1 : 0.6 }}>
                  <View className="flex-row items-center gap-3">
                    <View style={{ width: 36, height: 36, borderRadius: 10, backgroundColor: comAlfa(AZUL_FINANCEIRO, 0.12), alignItems: 'center', justifyContent: 'center' }}>
                      <Icone nome="business-outline" tamanho={18} cor={AZUL_FINANCEIRO} />
                    </View>
                    <View className="flex-1">
                      <Texto variante="corpoForte" numberOfLines={1}>
                        {c.nome}
                      </Texto>
                      <Texto variante="legenda" tom="suave" numberOfLines={1}>
                        {[c.banco, c.agencia ? `ag ${c.agencia}` : '', c.numero ? `cc ${c.numero}` : '', c.loja?.nome].filter(Boolean).join(' · ') || c.tipo_nome}
                      </Texto>
                    </View>
                    <Texto variante="titulo3" style={{ color: (c.saldo ?? 0) < 0 ? COR_PAGAR : undefined }}>
                      {reais(c.saldo)}
                    </Texto>
                  </View>
                  <View className="flex-row gap-2">
                    {!c.ativa ? <Selo texto="Inativa" cor="#9CA3AF" /> : null}
                    {c.pendentes ? <Selo texto={`${c.pendentes} linha(s) do extrato a conciliar`} cor="#F39C12" /> : null}
                    {c.ajuste_manual ? <Selo texto="Ajustado à mão" cor="#8B5CF6" /> : null}
                  </View>
                </Cartao>
              ))}
            </View>
          ) : (
            <EstadoVazio icone="business-outline" titulo="Nenhuma conta" texto="As contas cadastradas nas suas lojas aparecem aqui." />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
