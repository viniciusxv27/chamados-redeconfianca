/**
 * Grupo de comunicação: membros (pôr e tirar), nome e descrição, excluir. Quem entrou pelo cargo
 * fica enquanto tiver o cargo (como na web); os cargos do grupo mudam pela página do portal.
 */
import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { EscolherPessoas } from '@/components/chamados/escolher-pessoas';
import { AvisoErro, Folha } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import { Avatar, Botao, BotaoIcone, Campo, Cartao, Icone, Pressionavel, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useEditarGrupo, useExcluirGrupo, useGrupoComunicacao } from '@/hooks/modulos/usuarios';
import { mensagemDoErro } from '@/services/api';
import type { GrupoComunicacao } from '@/services/modulos/usuarios';
import type { Pessoa } from '@/services/tipos';
import { abrirNoPortal } from '@/utils/links';

export default function Grupo() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const { data, isPending, error, refetch, isRefetching } = useGrupoComunicacao(numero);
  const editar = useEditarGrupo(numero);
  const excluir = useExcluirGrupo(numero);
  const [folha, setFolha] = useState<null | 'dados' | 'membros'>(null);

  function tirar(p: { id: number; nome: string }) {
    Alert.alert('Tirar do grupo', `Tirar ${p.nome}?`, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Tirar', style: 'destructive', onPress: () => editar.mutate({ remover: [p.id] }, { onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)) }) },
    ]);
  }

  function confirmarExclusao() {
    Alert.alert('Excluir grupo', 'O grupo some para todos. Não dá para desfazer.', [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Excluir', style: 'destructive', onPress: () => excluir.mutate(undefined, { onSuccess: () => router.back(), onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <TelaModulo
      titulo={data?.nome ?? 'Grupo'}
      subtitulo={data ? `${data.membros} membros` : undefined}
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}
      direita={data ? <BotaoIcone icone="create-outline" rotulo="Editar nome" onPress={() => setFolha('dados')} /> : undefined}>
      {data ? (
        <>
          {data.descricao ? <Texto tom="suave">{data.descricao}</Texto> : null}
          {data.cargos?.length ? (
            <Texto variante="legenda" tom="fraco">
              {`Entram sozinhos pelo cargo: ${data.cargos.join(', ')}`}
            </Texto>
          ) : null}
          <Botao titulo="Adicionar pessoas" icone="person-add-outline" onPress={() => setFolha('membros')} />
          <Cartao style={{ padding: 12, gap: 4 }}>
            {(data.pessoas ?? []).map((p) => (
              <View key={p.id} className="flex-row items-center gap-3 py-2">
                <Avatar nome={p.nome} foto={p.foto} tamanho={32} />
                <View className="flex-1">
                  <Texto variante="corpoForte" numberOfLines={1}>
                    {p.nome}
                  </Texto>
                  <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                    {p.pelo_cargo ? `Pelo cargo (${p.pelo_cargo})` : (p.setor ?? '—')}
                  </Texto>
                </View>
                {!p.pelo_cargo ? (
                  <Pressionavel onPress={() => tirar(p)} hitSlop={8} accessibilityLabel={`Tirar ${p.nome}`}>
                    <Icone nome="remove-circle-outline" tamanho={22} cor={estado.perigo} />
                  </Pressionavel>
                ) : null}
              </View>
            ))}
            {!(data.pessoas ?? []).length ? <Texto tom="fraco">Sem membros.</Texto> : null}
          </Cartao>
          {data.url_web ? <Botao titulo="Cargos do grupo (portal)" variante="secundario" icone="briefcase-outline" onPress={() => abrirNoPortal(data.url_web!, data.nome)} /> : null}
          <Botao titulo="Excluir grupo" variante="perigo" icone="trash-outline" onPress={confirmarExclusao} carregando={excluir.isPending} />
          <FolhaDados key={`d${folha === 'dados'}`} grupo={data} aberta={folha === 'dados'} aoFechar={() => setFolha(null)} />
          <FolhaMembros key={`m${folha === 'membros'}`} grupo={data} aberta={folha === 'membros'} aoFechar={() => setFolha(null)} />
        </>
      ) : null}
    </TelaModulo>
  );
}

function FolhaDados({ grupo, aberta, aoFechar }: { grupo: GrupoComunicacao; aberta: boolean; aoFechar: () => void }) {
  const editar = useEditarGrupo(grupo.id);
  const [nome, setNome] = useState(grupo.nome);
  const [descricao, setDescricao] = useState(grupo.descricao);
  return (
    <Folha aberta={aberta} aoFechar={aoFechar} titulo="Editar grupo" acao={{ titulo: 'Salvar', carregando: editar.isPending, desativado: !nome.trim(), onPress: () => editar.mutate({ nome: nome.trim(), descricao }, { onSuccess: aoFechar }) }}>
      <Campo rotulo="Nome" value={nome} onChangeText={setNome} />
      <Campo rotulo="Descrição" value={descricao} onChangeText={setDescricao} />
      <AvisoErro mensagem={editar.isError ? mensagemDoErro(editar.error) : null} />
    </Folha>
  );
}

function FolhaMembros({ grupo, aberta, aoFechar }: { grupo: GrupoComunicacao; aberta: boolean; aoFechar: () => void }) {
  const editar = useEditarGrupo(grupo.id);
  const [pessoas, setPessoas] = useState<Pessoa[]>([]);
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Adicionar pessoas"
      acao={{ titulo: 'Adicionar', carregando: editar.isPending, desativado: !pessoas.length, onPress: () => editar.mutate({ adicionar: pessoas.map((p) => p.id) }, { onSuccess: aoFechar }) }}>
      <EscolherPessoas escolhidas={pessoas} aoMudar={setPessoas} />
      <AvisoErro mensagem={editar.isError ? mensagemDoErro(editar.error) : null} />
    </Folha>
  );
}
