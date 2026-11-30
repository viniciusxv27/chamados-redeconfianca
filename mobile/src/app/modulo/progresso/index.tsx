/**
 * Plano de Carreira — o /progresso/ no celular: a jornada de quem está logado até Consultor Pleno
 * (7 requisitos: tempo, resultado, satisfação, qualidade, assiduidade, conduta e formação). A conta é a
 * do portal (carreira/regras.py); 7/7 vira pedido de promoção sozinho. O SUPERADMIN fora do comercial
 * cai direto no painel, como na web.
 */
import { type Href, router } from 'expo-router';
import { useEffect } from 'react';

import { TelaModulo } from '@/components/modulos/comum';
import { TrilhaJornada } from '@/components/modulos/progresso/jornada';
import { Botao } from '@/components/ui';
import { useJornada } from '@/hooks/modulos/progresso';

export default function PlanoDeCarreira() {
  const { data, isPending, error, refetch, isRefetching } = useJornada();

  useEffect(() => {
    if (data?.modo === 'painel') router.replace('/modulo/progresso/painel' as Href);
  }, [data?.modo]);

  return (
    <TelaModulo titulo="Plano de Carreira" subtitulo="O caminho do consultor até Pleno" esqueleto="detalhe" carregando={isPending || data?.modo === 'painel'} erro={error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data && data.modo === 'jornada' ? (
        <>
          {data.e_superadmin ? <Botao titulo="Painel do Plano de Carreira" variante="secundario" icone="people-outline" onPress={() => router.push('/modulo/progresso/painel' as Href)} /> : null}
          <TrilhaJornada jornada={data} euMesmo />
        </>
      ) : null}
    </TelaModulo>
  );
}
