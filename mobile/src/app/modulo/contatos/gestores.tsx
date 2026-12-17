/**
 * Gestores dos contatos: só o SUPERADMIN escolhe quem mais edita a lista (views ``gestor_incluir`` e
 * ``gestor_remover`` da web). O servidor responde 403 para os demais.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Avatar, BotaoIcone, Campo, Cartao, EstadoVazio, Pressionavel, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useGestoresContatos, useIncluirGestorContatos, usePessoasCadastro, useRemoverGestorContatos } from '@/hooks/modulos/contatos';
import { mensagemDoErro } from '@/services/api';

export default function GestoresContatos() {
  const { data, isPending, isError, error, refetch, isRefetching } = useGestoresContatos();
  const incluir = useIncluirGestorContatos();
  const remover = useRemoverGestorContatos();
  const [procura, setProcura] = useState('');
  const pessoas = usePessoasCadastro(procura);
  const ja = new Set((data ?? []).map((g) => g.user));

  function liberar(id: number, nome: string) {
    incluir.mutate(id, { onSuccess: (r) => (setProcura(''), Alert.alert('Gestores', `${nome}: ${r.mensagem}`)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  }

  function tirar(id: number, nome: string) {
    Alert.alert('Tirar o acesso?', `${nome} deixa de editar os contatos.`, [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Tirar', style: 'destructive', onPress: () => remover.mutate(id, { onSuccess: (r) => Alert.alert('Gestores', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <TelaModulo titulo="Gestores dos contatos" subtitulo="Quem edita a lista (o SUPERADMIN já edita)" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <Cartao style={{ padding: 16, gap: 10 }}>
            <Campo icone="search" rotulo="Liberar alguém" placeholder="Procure pelo nome" value={procura} onChangeText={setProcura} autoCorrect={false} />
            {procura.trim().length >= 2
              ? (pessoas.data ?? [])
                  .filter((p) => !ja.has(p.id))
                  .map((p) => (
                    <Pressionavel
                      key={p.id}
                      onPress={() => liberar(p.id, p.nome)}
                      disabled={incluir.isPending}
                      accessibilityRole="button"
                      accessibilityLabel={`Liberar ${p.nome}`}
                      style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 6 }}>
                      <Avatar nome={p.nome} foto={p.foto} tamanho={36} />
                      <View className="flex-1">
                        <Texto variante="corpoForte" numberOfLines={1}>
                          {p.nome}
                        </Texto>
                        <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                          {[p.cargo, p.setor].filter(Boolean).join(' · ') || ' '}
                        </Texto>
                      </View>
                      <Texto variante="legenda" tom="marca">
                        Liberar
                      </Texto>
                    </Pressionavel>
                  ))
              : null}
          </Cartao>
          {data.length ? (
            data.map((g) => (
              <Cartao key={g.id} style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
                <Avatar nome={g.nome} foto={g.foto} tamanho={40} />
                <View className="flex-1">
                  <Texto variante="corpoForte" numberOfLines={1}>
                    {g.nome}
                  </Texto>
                  <Texto variante="legenda" tom="fraco" numberOfLines={2}>
                    {[g.setor, g.liberado_por ? `por ${g.liberado_por}` : null].filter(Boolean).join(' · ') || ' '}
                  </Texto>
                </View>
                <BotaoIcone icone="trash-outline" rotulo={`Tirar ${g.nome}`} cor={estado.perigo} onPress={() => tirar(g.id, g.nome)} />
              </Cartao>
            ))
          ) : (
            <EstadoVazio icone="people-outline" titulo="Ninguém liberado" texto="Só o SUPERADMIN edita os contatos por enquanto." />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
