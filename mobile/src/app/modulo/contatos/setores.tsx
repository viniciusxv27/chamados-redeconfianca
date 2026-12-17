/**
 * Setores dos contatos (os blocos da tela /contatos/ da web): criar, renomear, cor, ícone, ordem e excluir.
 * Grava pelas views ``setor_salvar``, ``setor_ordem`` e ``setor_excluir`` da web — setor com gente não sai.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { CabecalhoSetor } from '@/components/modulos/contatos/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Icone, type NomeIcone, Pressionavel, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useContatos, useExcluirSetor, useOrdemSetores, useSalvarSetor } from '@/hooks/modulos/contatos';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { CamposSetor, ListaContatos } from '@/services/modulos/contatos';
import { comAlfa } from '@/utils/formatar';

const NOVO: CamposSetor = { pk: null, nome: '', cor: 'blue', icone: 'fa-users' };

function Editor({ data, inicial, aoFechar }: { data: ListaContatos; inicial: CamposSetor; aoFechar: () => void }) {
  const cores = useCores();
  const salvar = useSalvarSetor();
  const [s, setS] = useState<CamposSetor>(inicial);

  function gravar() {
    salvar.mutate(s, { onSuccess: (r) => (Alert.alert('Setores', r.mensagem), aoFechar()), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  }

  return (
    <Cartao style={{ padding: 16, gap: 12 }}>
      <Texto variante="corpoForte">{s.pk ? 'Editar setor' : 'Novo setor'}</Texto>
      <Campo rotulo="Nome" value={s.nome} onChangeText={(v) => setS({ ...s, nome: v })} maxLength={60} />
      <Texto variante="rotulo" tom="fraco">
        Cor
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        {(data.cores ?? []).map((c) => (
          <Pressionavel
            key={c.chave}
            onPress={() => setS({ ...s, cor: c.chave })}
            accessibilityRole="button"
            accessibilityLabel={c.nome}
            accessibilityState={{ selected: s.cor === c.chave }}
            style={{ width: 36, height: 36, borderRadius: 18, backgroundColor: c.cor, borderWidth: 3, borderColor: s.cor === c.chave ? cores.texto : 'transparent' }}>
            <View />
          </Pressionavel>
        ))}
      </View>
      <Texto variante="rotulo" tom="fraco">
        Ícone
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        {(data.icones ?? []).map((i) => {
          const cor = (data.cores ?? []).find((c) => c.chave === s.cor)?.cor ?? '#2563EB';
          const ativo = s.icone === i.chave;
          return (
            <Pressionavel
              key={i.chave}
              onPress={() => setS({ ...s, icone: i.chave })}
              accessibilityRole="button"
              accessibilityLabel={i.icone}
              accessibilityState={{ selected: ativo }}
              style={{ width: 42, height: 42, borderRadius: 12, alignItems: 'center', justifyContent: 'center', backgroundColor: ativo ? comAlfa(cor, 0.18) : cores.superficie2, borderWidth: 1, borderColor: ativo ? cor : 'transparent' }}>
              <Icone nome={i.icone as NomeIcone} tamanho={20} cor={ativo ? cor : cores.texto2} />
            </Pressionavel>
          );
        })}
      </View>
      <View className="flex-row gap-2">
        <View className="flex-1">
          <Botao titulo="Cancelar" variante="fantasma" onPress={aoFechar} />
        </View>
        <View className="flex-1">
          <Botao titulo="Salvar" carregando={salvar.isPending} desativado={!s.nome.trim()} onPress={gravar} />
        </View>
      </View>
    </Cartao>
  );
}

export default function SetoresContatos() {
  const { data, isPending, isError, error, refetch, isRefetching } = useContatos();
  const ordem = useOrdemSetores();
  const excluir = useExcluirSetor();
  const [editando, setEditando] = useState<CamposSetor | null>(null);

  function mover(indice: number, passo: number) {
    if (!data) return;
    const ids = data.setores.map((s) => s.id);
    const alvo = indice + passo;
    if (alvo < 0 || alvo >= ids.length) return;
    [ids[indice], ids[alvo]] = [ids[alvo], ids[indice]];
    ordem.mutate(ids, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  }

  function apagar(id: number, nome: string) {
    Alert.alert('Excluir o setor?', `"${nome}" sai da tela de contatos.`, [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Excluir', style: 'destructive', onPress: () => excluir.mutate(id, { onSuccess: (r) => Alert.alert('Setores', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  const naoEdita = data && !data.editor;
  return (
    <TelaModulo titulo="Setores" subtitulo="Os blocos da tela de contatos" carregando={isPending} erro={isError && !data ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {naoEdita ? (
        <Texto tom="suave">Só o SUPERADMIN e os gestores dos contatos editam esta lista.</Texto>
      ) : data ? (
        <>
          {editando ? <Editor key={editando.pk ?? 'novo'} data={data} inicial={editando} aoFechar={() => setEditando(null)} /> : <Botao titulo="Novo setor" icone="add-circle-outline" onPress={() => setEditando(NOVO)} />}
          {data.setores.map((s, i) => {
            const gente = [...data.supervisao, ...s.contatos].filter((c) => c.setor === s.id).length;
            return (
              <Cartao key={s.id} style={{ padding: 12, gap: 10 }}>
                <CabecalhoSetor s={s} quantos={gente} />
                <View className="flex-row items-center gap-2">
                  <BotaoIcone icone="arrow-up" rotulo={`Subir ${s.nome}`} onPress={() => mover(i, -1)} />
                  <BotaoIcone icone="arrow-down" rotulo={`Descer ${s.nome}`} onPress={() => mover(i, 1)} />
                  <View className="flex-1" />
                  <BotaoIcone icone="create-outline" rotulo={`Editar ${s.nome}`} onPress={() => setEditando({ pk: s.id, nome: s.nome, cor: s.cor_chave, icone: s.icone_web })} />
                  <BotaoIcone icone="trash-outline" rotulo={`Excluir ${s.nome}`} cor={estado.perigo} onPress={() => apagar(s.id, s.nome)} />
                </View>
              </Cartao>
            );
          })}
        </>
      ) : null}
    </TelaModulo>
  );
}
