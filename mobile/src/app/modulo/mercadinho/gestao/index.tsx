import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { LinhaMenu } from '@/components/modulos/mercadinho/formulario';
import { cs, VERDE_MERCADINHO } from '@/components/modulos/mercadinho/pecas';
import { estado } from '@/constants/theme';
import { usePainelMercadinho } from '@/hooks/modulos/mercadinho';

/** Gestão do Mercadinho (o /prizes/manage/ da web): números do topo e o caminho para cada parte. */
export default function GestaoMercadinho() {
  const { data, isPending, error, refetch, isRefetching } = usePainelMercadinho();
  const ir = (rota: string) => router.push(rota as Href);

  return (
    <TelaModulo titulo="Gestão do Mercadinho" subtitulo="Prêmios, resgates, descontos e sugestões" carregando={isPending} erro={error} aoAtualizar={refetch} atualizando={isRefetching} esqueleto="painel">
      {data ? (
        <>
          <View className="flex-row flex-wrap gap-4">
            <Indicador rotulo="Prêmios ativos" valor={String(data.premios.ativos)} detalhe={`${data.premios.pausados} pausado(s) · ${data.premios.esgotados} esgotado(s)`} icone="gift-outline" cor={VERDE_MERCADINHO} />
            <Indicador rotulo="Resgates pendentes" valor={String(data.resgates.PENDENTE)} detalhe={`${data.resgates.APROVADO} aprovado(s) aguardando entrega`} icone="hourglass-outline" cor={estado.alerta} />
            <Indicador rotulo="C$ em circulação" valor={cs(data.cs_em_circulacao)} icone="wallet-outline" cor={estado.info} />
            <Indicador rotulo="Resgates entregues" valor={String(data.resgates.ENTREGUE)} detalhe={`${data.resgates.CANCELADO} cancelado(s)`} icone="checkmark-done-outline" cor={estado.sucesso} />
          </View>
          <View className="gap-3">
            <LinhaMenu icone="add-circle-outline" titulo="Cadastrar prêmio" texto="Foto, valor, estoque e o que pedir no resgate" cor={VERDE_MERCADINHO} onPress={() => ir('/modulo/mercadinho/gestao/premio')} />
            <LinhaMenu icone="gift-outline" titulo="Prêmios" texto="Editar, pausar, excluir e restaurar" numero={data.premios.total} onPress={() => ir('/modulo/mercadinho/gestao/premios')} />
            <LinhaMenu icone="receipt-outline" titulo="Resgates" texto="Aprovar, avisar a retirada, entregar, cancelar e planilha" numero={data.resgates.PENDENTE} cor={estado.alerta} onPress={() => ir('/modulo/mercadinho/gestao/resgates')} />
            <LinhaMenu icone="pricetag-outline" titulo="Descontos" texto="Códigos de desconto por categoria" numero={data.descontos_ativos} cor={estado.info} onPress={() => ir('/modulo/mercadinho/gestao/descontos')} />
            <LinhaMenu icone="bulb-outline" titulo="Sugestões de produto" texto="O que os colaboradores pediram" numero={data.sugestoes_pendentes} cor={estado.perigo} onPress={() => ir('/modulo/mercadinho/gestao/sugestoes')} />
          </View>
        </>
      ) : null}
    </TelaModulo>
  );
}
