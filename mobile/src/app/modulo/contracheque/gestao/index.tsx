import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { LinhaMenu } from '@/components/modulos/mercadinho/formulario';
import { estado, marca } from '@/constants/theme';
import { useAssinaturas, usePainelContracheque } from '@/hooks/modulos/contracheque';

/** Administração do Contracheque (o /contracheque/admin/ da web), para SUPERADMIN e ADMINISTRAÇÃO. */
export default function AdminContracheque() {
  const painel = usePainelContracheque();
  const ultimo = painel.data?.ultimo;
  const assinaturas = useAssinaturas(ultimo?.mes, ultimo?.ano);
  const a = assinaturas.data;
  const ir = (rota: string) => router.push(rota as Href);

  return (
    <TelaModulo
      titulo="Administração"
      subtitulo="Contracheques e informes de rendimentos"
      carregando={painel.isPending}
      erro={painel.error}
      aoAtualizar={() => {
        void painel.refetch();
        void assinaturas.refetch();
      }}
      atualizando={painel.isRefetching}
      esqueleto="painel">
      {painel.data ? (
        <>
          <View className="flex-row flex-wrap gap-4">
            <Indicador rotulo="Contracheques no portal" valor={String(painel.data.total_holerites)} icone="receipt-outline" cor={marca[500]} />
            <Indicador rotulo="Informes de rendimentos" valor={String(painel.data.total_informes)} icone="document-text-outline" cor={estado.info} />
            {a && !a.vazio ? (
              <>
                <Indicador rotulo={`Assinados em ${a.competencia}`} valor={`${a.percentual}%`} detalhe={`${a.assinados} de ${a.total}`} icone="create-outline" cor={estado.sucesso} />
                <Indicador rotulo="Sem contracheque no mês" valor={String(a.sem_contracheque)} detalhe="ativos no portal" icone="person-remove-outline" cor={estado.alerta} />
              </>
            ) : null}
          </View>
          <View className="gap-3">
            <LinhaMenu icone="cloud-upload-outline" titulo="Importar" texto="Um holerite, vários PDFs, o mês inteiro ou os informes" onPress={() => ir('/modulo/contracheque/gestao/importar')} />
            <LinhaMenu icone="receipt-outline" titulo="Contracheques" texto="Buscar, abrir, reenviar o PDF e excluir" numero={painel.data.total_holerites} onPress={() => ir('/modulo/contracheque/gestao/holerites')} />
            <LinhaMenu
              icone="create-outline"
              titulo="Assinaturas"
              texto="Quem assinou, quem falta, setores pendentes e o relatório"
              numero={a && !a.vazio ? a.nao_assinados : null}
              cor={estado.alerta}
              onPress={() => ir('/modulo/contracheque/gestao/assinaturas')}
            />
            <LinhaMenu icone="document-text-outline" titulo="Informes de rendimentos" texto="Buscar, abrir e excluir" numero={painel.data.total_informes} cor={estado.info} onPress={() => ir('/modulo/contracheque/gestao/informes')} />
          </View>
        </>
      ) : null}
    </TelaModulo>
  );
}
