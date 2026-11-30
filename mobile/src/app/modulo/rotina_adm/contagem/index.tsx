import { useQuery } from '@tanstack/react-query';
import { Redirect, type Href } from 'expo-router';

import { TelaModulo } from '@/components/modulos/comum';
import { rotinaAdm } from '@/services/modulos/rotina_adm';

/**
 * /rotina-adm/lvut/ da web (destino do popup de quem tem contagem aberta): leva à contagem em andamento
 * da pessoa ou, sem nenhuma, à central (views_lvut.py ``lvut_retomar``).
 */
export default function RetomarContagem() {
  const { data, isPending, isError, error, refetch } = useQuery({ queryKey: ['m', 'rotina_adm', 'retomar'], queryFn: rotinaAdm.retomar, gcTime: 0 });
  if (data) {
    return <Redirect href={(data.contagem ? `/modulo/rotina_adm/contagem/${data.contagem}` : '/modulo/rotina_adm') as Href} />;
  }
  return <TelaModulo titulo="Contagem LVUT" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} esqueleto="detalhe" />;
}
