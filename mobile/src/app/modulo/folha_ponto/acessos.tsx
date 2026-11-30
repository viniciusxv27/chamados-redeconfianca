/** Acessos à gestão da Folha de Ponto (/folha-ponto/admin/acessos/): quem administra além da hierarquia. */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Botao, Cartao, EstadoVazio, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAcessosFolha, useMudarAcessoFolha } from '@/hooks/modulos/folha_ponto';
import { mensagemDoErro } from '@/services/api';
import { dataHora } from '@/utils/formatar';

export default function AcessosFolha() {
  const { data, isPending, isError, error, refetch, isRefetching } = useAcessosFolha();
  const mudar = useMudarAcessoFolha();
  const [escolhido, setEscolhido] = useState<number | null>(null);

  function aplicar(acao: 'grant' | 'revoke', userId: number, nome: string) {
    Alert.alert(acao === 'grant' ? 'Liberar a gestão?' : 'Remover o acesso?', `${nome} ${acao === 'grant' ? 'passa a ver e gerir todas as folhas.' : 'deixa de gerir as folhas.'}`, [
      { text: 'Voltar', style: 'cancel' },
      {
        text: acao === 'grant' ? 'Liberar' : 'Remover',
        style: acao === 'revoke' ? 'destructive' : 'default',
        onPress: () =>
          mudar.mutate({ acao, userId }, { onSuccess: () => setEscolhido(null), onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)) }),
      },
    ]);
  }

  return (
    <TelaModulo titulo="Acessos à gestão" subtitulo="Folha de Ponto" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <Texto variante="legenda" tom="suave">
            SUPERADMIN e Administração já gerem por hierarquia. Aqui ficam as outras pessoas liberadas.
          </Texto>
          <Cartao style={{ padding: 16, gap: 12 }}>
            <Seletor rotulo="Liberar para" placeholder="Escolha a pessoa" itens={data.disponiveis.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.detalhe ?? undefined }))} valor={escolhido} aoEscolher={setEscolhido} />
            <Botao
              titulo="Liberar"
              icone="key-outline"
              desativado={!escolhido}
              carregando={mudar.isPending && mudar.variables?.acao === 'grant'}
              onPress={() => escolhido && aplicar('grant', escolhido, data.disponiveis.find((p) => p.id === escolhido)?.nome ?? '')}
            />
          </Cartao>
          {data.liberados.length ? (
            data.liberados.map((l) => (
              <Cartao key={l.pessoa.id} style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 10 }}>
                <View className="flex-1">
                  <Texto variante="corpoForte" numberOfLines={1}>
                    {l.pessoa.nome}
                  </Texto>
                  <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                    {l.pessoa.setor ?? 'Sem setor'}
                    {l.por ? ` · liberado por ${l.por.nome}` : ''}
                    {l.em ? ` em ${dataHora(l.em)}` : ''}
                  </Texto>
                </View>
                <Botao titulo="Remover" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => aplicar('revoke', l.pessoa.id, l.pessoa.nome)} />
              </Cartao>
            ))
          ) : (
            <EstadoVazio icone="key-outline" titulo="Ninguém liberado além da hierarquia" />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
