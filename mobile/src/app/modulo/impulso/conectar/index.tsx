import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { CartaoConteudoConectar } from '@/components/modulos/impulso/conectar';
import { Botao, BotaoIcone, Cartao, EstadoVazio, Icone, Segmentado, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useConectar } from '@/hooks/modulos/impulso';
import { abrirNoPortal } from '@/utils/links';

/** Conectar (/impulso/conectar/): cursos, vídeos e POPs direcionados a mim, com a minha entrega e a conferência. */
export default function ConectarImpulso() {
  const { data, isPending, error, refetch, isRefetching } = useConectar();
  const [grupo, setGrupo] = useState<'POP_VIDEO' | 'CURSO'>('POP_VIDEO');
  const lista = data ? (grupo === 'CURSO' ? data.cursos : data.videos_pops) : [];

  return (
    <TelaModulo
      titulo="Conectar"
      subtitulo="Cursos, vídeos e POPs"
      carregando={isPending}
      erro={data ? undefined : error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir o Conectar no portal" onPress={() => abrirNoPortal('/impulso/conectar/')} />}>
      {data ? (
        <>
          {data.is_gestor ? (
            <Cartao onPress={() => router.push('/modulo/impulso/conectar/conferir' as Href)} acessibilidade="Conferir entregas" style={{ padding: 16, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <Icone nome="checkmark-done-outline" tamanho={22} cor={estado.alerta} />
              <View className="flex-1">
                <Texto variante="corpoForte">Conferir entregas</Texto>
                <Texto variante="legenda" tom="fraco">
                  {data.a_conferir ? `${data.a_conferir} aguardando a sua conferência` : 'Nada aguardando agora'}
                </Texto>
              </View>
              <Icone nome="chevron-forward" tamanho={18} cor={estado.alerta} />
            </Cartao>
          ) : null}
          {data.aguardando || data.recusadas ? (
            <Texto variante="legenda" tom="suave">
              {[data.aguardando ? `${data.aguardando} entrega(s) aguardando conferência` : null, data.recusadas ? `${data.recusadas} recusada(s) para refazer` : null].filter(Boolean).join(' · ')}
            </Texto>
          ) : null}
          <Segmentado
            opcoes={[
              { valor: 'POP_VIDEO', rotulo: `Vídeos e POPs (${data.videos_pops.length})` },
              { valor: 'CURSO', rotulo: `Cursos (${data.cursos.length})` },
            ]}
            valor={grupo}
            aoMudar={setGrupo}
          />
          {lista.length ? (
            lista.map((c) => <CartaoConteudoConectar key={c.id} conteudo={c} onPress={() => router.push(`/modulo/impulso/conectar/${c.id}` as Href)} />)
          ) : (
            <EstadoVazio icone="school-outline" titulo="Nada por aqui" texto="Quando houver conteúdo direcionado a você, ele aparece aqui." />
          )}
          <Botao
            titulo={data.is_gestor ? 'Publicar conteúdo' : 'Enviar um POP ou vídeo'}
            icone="cloud-upload-outline"
            variante="secundario"
            onPress={() => abrirNoPortal('/impulso/conectar/novo/', 'Novo conteúdo')}
          />
        </>
      ) : null}
    </TelaModulo>
  );
}
