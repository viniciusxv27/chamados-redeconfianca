/** Histórico dos vouchers Vivo Renova guardados no portal: por aparelho e, se quiser, só o que valia num dia. */
import { useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { View } from 'react-native';

import { CampoData, dataDoIso, isoDaData } from '@/components/modulos/mercadinho/formulario';
import { dia, textoDaRota, VERDE_VOUCHER } from '@/components/modulos/sap/pecas';
import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useVouchers } from '@/hooks/modulos/sap';
import type { VoucherGuardado } from '@/services/modulos/sap';
import { reais } from '@/utils/dinheiro';

const SITUACAO: Record<VoucherGuardado['situacao'], { rotulo: string; cor: string }> = {
  vigente: { rotulo: 'Vigente', cor: estado.sucesso },
  futuro: { rotulo: 'Ainda vai começar', cor: estado.info },
  encerrado: { rotulo: 'Encerrado', cor: '#6B7280' },
};

export default function VouchersRenova() {
  const p = useLocalSearchParams<{ q?: string; data?: string }>();
  const { texto, setTexto, busca } = useBuscaAdiada(textoDaRota(p.q) ?? '');
  const [data, setData] = useState(dataDoIso(textoDaRota(p.data)));
  const q = useVouchers(useMemo(() => ({ q: busca || undefined, data: isoDaData(data) || undefined }), [busca, data]));
  const itens = useMemo(() => q.data?.pages.flatMap((x) => x.resultados) ?? [], [q.data]);
  return (
    <TelaLista
      titulo="Vouchers Renova"
      subtitulo={q.data ? `${q.data.pages[0]?.total ?? 0} desconto(s) guardado(s)` : 'Histórico'}
      filtros={
        <>
          <Campo icone="search" placeholder="Aparelho ou fabricante" value={texto} onChangeText={setTexto} autoCorrect={false} clearButtonMode="while-editing" />
          <CampoData rotulo="Só o que valia em" valor={data} aoMudar={setData} atalhos={[0]} />
        </>
      }
      itens={itens}
      consulta={q}
      chave={(h) => String(h.id)}
      item={(h) => (
        <Cartao style={{ padding: 14, gap: 6 }}>
          <View className="flex-row items-start gap-3">
            <View className="flex-1">
              <Texto variante="corpoForte">{h.modelo}</Texto>
              <Texto variante="legenda" tom="suave">
                {[h.nome_comercial, h.fabricante].filter(Boolean).join(' · ')}
              </Texto>
            </View>
            <Texto variante="corpoForte" style={{ color: VERDE_VOUCHER }}>
              {reais(h.desconto)}
            </Texto>
          </View>
          <View className="flex-row flex-wrap items-center gap-2">
            <Selo texto={SITUACAO[h.situacao].rotulo} cor={SITUACAO[h.situacao].cor} />
            <Texto variante="legenda" tom="suave">{`${dia(h.inicio)} a ${dia(h.fim)}`}</Texto>
          </View>
        </Cartao>
      )}
      vazio={{ icone: 'ticket-outline', titulo: 'Nenhum voucher com esse filtro', texto: 'Mude o aparelho ou a data.' }}
    />
  );
}
