/** Entrada da Visão SAP: as partes que a pessoa abre. Quem só tem o estoque (o padrão) cai direto nele, como na web. */
import { type Href, Redirect, router } from 'expo-router';
import { Alert } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { confirmar, LinhaMenu } from '@/components/modulos/mercadinho/formulario';
import { AZUL_SAP } from '@/components/modulos/sap/pecas';
import { Botao, Texto } from '@/components/ui';
import { useAtualizarSap, useInicioSap } from '@/hooks/modulos/sap';
import { mensagemDoErro } from '@/services/api';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

export default function VisaoSap() {
  const q = useInicioSap();
  const atualizar = useAtualizarSap();
  const d = q.data;
  if (d && !d.auditoria) return <Redirect href={'/modulo/sap/estoque' as Href} />;
  const ir = (rota: string) => () => router.push(rota as Href);

  return (
    <TelaModulo titulo="Visão SAP" subtitulo="Estoque e auditoria" carregando={q.isPending} erro={q.isError && !d ? q.error : undefined} aoAtualizar={() => void q.refetch()} atualizando={q.isRefetching}>
      {d ? (
        <>
          <LinhaMenu icone="cube-outline" titulo="Estoque" texto="Saldo, seriais, preço, onde tem e reposição" cor={AZUL_SAP} onPress={ir('/modulo/sap/estoque')} />
          <LinhaMenu icone="receipt-outline" titulo="Todas as vendas" texto="A ZS103 item a item: normal, manual, Renova, Projeto Varejo e sem NF" cor="#7C3AED" onPress={ir('/modulo/sap/vendas')} />
          <LinhaMenu icone="checkbox-outline" titulo="Auditoria" texto="Divergências entre o SAP e o Vivo GO" cor={AZUL_SAP} onPress={ir('/modulo/sap/auditoria')} />
          <LinhaMenu icone="pie-chart-outline" titulo="Painel" texto="O que está aberto, o que foi tratado e se pegou no SAP" cor={AZUL_SAP} onPress={ir('/modulo/sap/painel')} />
          {d.renova ? <LinhaMenu icone="sync-outline" titulo="Visão Renova" texto="Vendas com Renova no SAP × chamado" cor="#7E22CE" onPress={ir('/modulo/renova/sap')} /> : null}
          <LinhaMenu icone="ticket-outline" titulo="Vouchers Renova" texto="Consulta dos descontos antigos e vigentes" cor="#16A34A" onPress={ir('/modulo/sap/vouchers')} />
          {d.estoque_lp ? <LinhaMenu icone="lock-closed-outline" titulo="Estoque LP" texto="Centros de LP da MB52" cor={AZUL_SAP} onPress={ir('/modulo/sap/estoque-lp')} /> : null}
          {d.gestores ? <LinhaMenu icone="people-outline" titulo="Acessos e gestores" texto="Quem vê a auditoria, quem gere e a leitura automática" cor="#6B7280" onPress={ir('/modulo/sap/gestores')} /> : null}
          {d.automacao && d.caminho_automacao ? (
            <LinhaMenu icone="desktop-outline" titulo="Automação SAP" texto="Instalador para o computador da loja (abre no portal)" cor="#6B7280" onPress={() => void abrirNoPortal(d.caminho_automacao!, 'Automação SAP')} />
          ) : null}
          <Texto variante="legenda" tom="suave">
            {d.ultima ? `Dados do SAP de ${dataHora(d.ultima.quando)}${d.ultima.erro ? ' (a leitura falhou)' : ''}` : 'O SAP ainda não foi lido.'}
          </Texto>
          {d.e_gestor ? (
            <Botao
              titulo={atualizar.isPending ? 'Lendo o SAP…' : 'Atualizar do SAP'}
              icone="refresh"
              variante="secundario"
              carregando={atualizar.isPending}
              onPress={() =>
                confirmar('Atualizar do SAP?', 'A leitura leva cerca de 30 segundos.', 'Atualizar', () => atualizar.mutate(undefined, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }), false)
              }
            />
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
