/**
 * Gestores das advertências (/advertencias/gestores/ da web): só o SUPERADMIN escolhe quem mais vê e lança
 * (DP, área comercial). O servidor responde 403 para os demais.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Avatar, BotaoIcone, Botao, Campo, Cartao, EstadoVazio, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useGestoresAdv, useLiberarGestorAdv, useRemoverGestorAdv } from '@/hooks/modulos/advertencias';
import { mensagemDoErro } from '@/services/api';

export default function GestoresAdvertencias() {
  const { data, isPending, isError, error, refetch, isRefetching } = useGestoresAdv();
  const liberar = useLiberarGestorAdv();
  const remover = useRemoverGestorAdv();
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [obs, setObs] = useState('');

  function adicionar() {
    if (!pessoa) return;
    liberar.mutate(
      { user: pessoa, observacao: obs },
      { onSuccess: (r) => (setPessoa(null), setObs(''), Alert.alert('Gestores', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) },
    );
  }

  function tirar(id: number, nome: string) {
    Alert.alert('Tirar o acesso?', `${nome} deixa de ver e lançar advertências.`, [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Tirar', style: 'destructive', onPress: () => remover.mutate(id, { onSuccess: (r) => Alert.alert('Gestores', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <TelaModulo titulo="Gestores das advertências" subtitulo="Quem vê tudo e lança (o SUPERADMIN já vê)" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <Cartao style={{ padding: 16, gap: 12 }}>
            <Seletor rotulo="Pessoa" placeholder="Escolha quem liberar" itens={data.candidatos.map((c) => ({ id: c.id, nome: c.nome, detalhe: c.detalhe ?? undefined }))} valor={pessoa} aoEscolher={setPessoa} />
            <Campo rotulo="Motivo (opcional)" placeholder="Ex.: DP, área comercial" value={obs} onChangeText={setObs} maxLength={200} />
            <Botao titulo="Liberar" icone="person-add-outline" desativado={!pessoa} carregando={liberar.isPending} onPress={adicionar} />
          </Cartao>
          {data.gestores.length ? (
            data.gestores.map((g) => (
              <Cartao key={g.id} style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
                <Avatar nome={g.pessoa.nome} foto={g.pessoa.foto} tamanho={40} />
                <View className="flex-1">
                  <Texto variante="corpoForte" numberOfLines={1}>
                    {g.pessoa.nome}
                  </Texto>
                  <Texto variante="legenda" tom="fraco" numberOfLines={2}>
                    {[g.pessoa.setor, g.observacao, g.liberado_por ? `por ${g.liberado_por}` : null].filter(Boolean).join(' · ')}
                  </Texto>
                </View>
                <BotaoIcone icone="trash-outline" rotulo={`Tirar ${g.pessoa.nome}`} cor={estado.perigo} onPress={() => tirar(g.id, g.pessoa.nome)} />
              </Cartao>
            ))
          ) : (
            <EstadoVazio icone="people-outline" titulo="Ninguém liberado" texto="Só o SUPERADMIN vê as advertências por enquanto." />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
