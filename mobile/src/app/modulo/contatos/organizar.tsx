/**
 * Organizar os contatos: a ordem dentro da Supervisão e de cada setor (na web é arrastando). Grava pela view
 * ``ordem`` da web. Para mudar alguém de setor, edite o contato.
 */
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { AZUL_CONTATOS, CabecalhoSetor } from '@/components/modulos/contatos/pecas';
import { Avatar, BotaoIcone, Cartao, Texto } from '@/components/ui';
import { useContatos, useOrdemContatos } from '@/hooks/modulos/contatos';
import { mensagemDoErro } from '@/services/api';
import type { Contato } from '@/services/modulos/contatos';

function Grupo({ titulo, cor, icone, contatos, setor }: { titulo: string; cor: string; icone: string; contatos: Contato[]; setor: number | null }) {
  const ordem = useOrdemContatos();

  function mover(indice: number, passo: number) {
    const ids = contatos.map((c) => c.id);
    const alvo = indice + passo;
    if (alvo < 0 || alvo >= ids.length) return;
    [ids[indice], ids[alvo]] = [ids[alvo], ids[indice]];
    ordem.mutate({ ids, setor }, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  }

  if (!contatos.length) return null;
  return (
    <View className="gap-2">
      <CabecalhoSetor s={{ nome: titulo, cor, icone, chefia: [] }} quantos={contatos.length} />
      {contatos.map((c, i) => (
        <Cartao key={c.id} style={{ padding: 10, flexDirection: 'row', alignItems: 'center', gap: 10 }}>
          <Avatar nome={c.nome} foto={c.foto} tamanho={34} />
          <View className="flex-1">
            <Texto variante="corpoForte" numberOfLines={1}>
              {c.nome}
            </Texto>
            {c.cargo ? (
              <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                {c.cargo}
              </Texto>
            ) : null}
          </View>
          <BotaoIcone icone="arrow-up" rotulo={`Subir ${c.nome}`} onPress={() => mover(i, -1)} />
          <BotaoIcone icone="arrow-down" rotulo={`Descer ${c.nome}`} onPress={() => mover(i, 1)} />
        </Cartao>
      ))}
    </View>
  );
}

export default function OrganizarContatos() {
  const { data, isPending, isError, error, refetch, isRefetching } = useContatos();
  const naoEdita = data && !data.editor;
  return (
    <TelaModulo titulo="Organizar" subtitulo="A ordem em que os contatos aparecem" carregando={isPending} erro={isError && !data ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {naoEdita ? (
        <Texto tom="suave">Só o SUPERADMIN e os gestores dos contatos editam esta lista.</Texto>
      ) : data ? (
        <>
          <Texto variante="legenda" tom="fraco">
            Use as setas para subir ou descer. Para mudar alguém de setor, edite o contato.
          </Texto>
          <Grupo titulo="Supervisão" cor={AZUL_CONTATOS} icone="star-outline" contatos={data.supervisao} setor={null} />
          {data.setores.map((s) => (
            <Grupo key={s.id} titulo={s.nome} cor={s.cor} icone={s.icone} contatos={s.contatos} setor={s.id} />
          ))}
        </>
      ) : null}
    </TelaModulo>
  );
}
