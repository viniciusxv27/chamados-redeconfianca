/** Folha de Ponto (/folha-ponto/ do portal): as minhas folhas por ano, o que falta assinar e a gestão. */
import { router, type Href } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { CartaoFolha, COR_FOLHA } from '@/components/modulos/folha_ponto/pecas';
import { Atalho, Faixa } from '@/components/modulos/ponto/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { BotaoIcone, Chip, Entrada, EstadoVazio } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useMinhasFolhas } from '@/hooks/modulos/folha_ponto';
import { abrirNoPortal } from '@/utils/links';

const ir = (pathname: string) => router.push(pathname as Href);

export default function FolhaDePonto() {
  const [ano, setAno] = useState<number | null>(null);
  const { data, isPending, isError, error, refetch, isRefetching } = useMinhasFolhas(ano);

  return (
    <TelaModulo
      titulo="Folha de Ponto"
      subtitulo="Confira e assine o cartão de ponto"
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal('/folha-ponto/', 'Folha de Ponto')} />}>
      {data ? (
        <>
          {data.pendentes ? (
            <Faixa icone="create-outline" texto={`${data.pendentes} folha${data.pendentes > 1 ? 's' : ''} esperando a sua assinatura.`} cor={estado.alerta} />
          ) : null}
          {data.anos.length > 1 ? (
            <View className="flex-row flex-wrap gap-2">
              <Chip rotulo="Todos" ativo={ano === null} onPress={() => setAno(null)} />
              {data.anos.map((a) => (
                <Chip key={a} rotulo={String(a)} ativo={ano === a} onPress={() => setAno(a)} />
              ))}
            </View>
          ) : null}
          {data.folhas.length ? (
            data.folhas.map((f, i) => (
              <Entrada key={f.id} indice={i < 8 ? i : 0}>
                <CartaoFolha folha={f} />
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="finger-print-outline" titulo="Nenhuma folha ainda" texto="Quando o RH importar o seu cartão de ponto, ele aparece aqui para conferir e assinar." />
          )}
          {data.gestor || data.acessos ? (
            <View className="gap-3">
              {data.gestor ? (
                <>
                  <Atalho icone="people-outline" titulo="Gestão das folhas" detalhe="Todas as folhas, periodicidade, reenviar e excluir" cor={COR_FOLHA} onPress={() => ir('/modulo/folha_ponto/admin')} />
                  <Atalho icone="cloud-upload-outline" titulo="Importar folhas" detalhe="PDF individual, o PDF completo do mês ou vários" cor={marca[500]} onPress={() => ir('/modulo/folha_ponto/importar')} />
                </>
              ) : null}
              {data.acessos ? (
                <Atalho icone="key-outline" titulo="Acessos à gestão" detalhe="Quem mais administra a Folha de Ponto" cor="#6B7280" onPress={() => ir('/modulo/folha_ponto/acessos')} />
              ) : null}
            </View>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
