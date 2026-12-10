import { useState } from 'react';
import { Alert, View } from 'react-native';

import { mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { Aviso, Secao } from '@/components/modulos/cartoes/pecas';
import { Botao, Campo, Cartao, EstadoVazio, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAcaoCartoes, useAcessosCartoes, useOpcoesCartoes } from '@/hooks/modulos/cartoes';
import { cartoes } from '@/services/modulos/cartoes';
import { dataHora } from '@/utils/formatar';

/** Quem cuida dos cartões (/cartoes/acessos/): a lista que só o SUPERADMIN mantém. */
export default function AcessosCartoes() {
  const consulta = useAcessosCartoes();
  const opcoes = useOpcoesCartoes();
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [observacao, setObservacao] = useState('');
  const liberar = useAcaoCartoes((a: { pessoa: number; observacao: string }) => cartoes.liberar(a.pessoa, a.observacao));
  const remover = useAcaoCartoes(cartoes.remover);
  const jaNaLista = new Set((consulta.data?.acessos ?? []).map((a) => a.pessoa.id));
  const candidatos = (opcoes.data?.pessoas ?? []).filter((p) => !jaNaLista.has(p.id)).map((p) => ({ id: p.id, nome: p.nome, detalhe: p.setor ?? undefined }));

  function confirmarRemocao(id: number, nome: string) {
    Alert.alert('Tirar da lista?', `${nome} deixa de cuidar dos cartões (continua vendo os cartões em que é responsável).`, [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: 'Tirar',
        style: 'destructive',
        onPress: () => remover.mutate(id, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }),
      },
    ]);
  }

  return (
    <TelaModulo
      titulo="Quem cuida dos cartões"
      subtitulo="Só o SUPERADMIN mexe nesta lista"
      carregando={consulta.isPending}
      erro={consulta.error}
      aoAtualizar={() => (void consulta.refetch(), void opcoes.refetch())}
      atualizando={consulta.isRefetching}>
      {consulta.data ? (
        <>
          <Aviso texto={consulta.data.explicacao} cor="#7C3AED" />
          {consulta.data.sem_tabela ? <Aviso texto="A tabela de acessos ainda não existe neste servidor (falta o migrate)." /> : null}

          <Secao titulo="Liberar alguém">
            <Cartao style={{ padding: 16, gap: 12 }}>
              <Seletor rotulo="Pessoa" placeholder="Escolha quem vai cuidar dos cartões" itens={candidatos} valor={pessoa} aoEscolher={setPessoa} carregando={opcoes.isPending} />
              <Campo rotulo="Motivo (opcional)" value={observacao} onChangeText={setObservacao} maxLength={200} />
              <Botao
                titulo="Liberar"
                icone="key-outline"
                desativado={!pessoa}
                carregando={liberar.isPending}
                onPress={() =>
                  pessoa &&
                  liberar.mutate(
                    { pessoa, observacao: observacao.trim() },
                    {
                      onSuccess: (r) => {
                        setPessoa(null);
                        setObservacao('');
                        Alert.alert('Pronto', r.mensagem);
                      },
                      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
                    },
                  )
                }
              />
            </Cartao>
          </Secao>

          <Secao titulo={`Na lista (${consulta.data.acessos.length})`}>
            {consulta.data.acessos.length ? (
              consulta.data.acessos.map((a) => (
                <Cartao key={a.id} style={{ padding: 14, gap: 6 }}>
                  <View className="flex-row items-start gap-3">
                    <View className="flex-1 gap-0.5">
                      <Texto variante="corpoForte">{a.pessoa.nome}</Texto>
                      <Texto variante="legenda" tom="suave" numberOfLines={1}>
                        {a.pessoa.setor ?? a.email}
                      </Texto>
                      {a.observacao ? (
                        <Texto variante="legenda" tom="suave">
                          {a.observacao}
                        </Texto>
                      ) : null}
                      <Texto variante="legenda" tom="fraco">
                        Liberado {a.liberado_por ? `por ${a.liberado_por} ` : ''}em {dataHora(a.criado_em)}
                      </Texto>
                    </View>
                    <Botao titulo="Tirar" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => confirmarRemocao(a.id, a.pessoa.nome)} />
                  </View>
                </Cartao>
              ))
            ) : (
              <EstadoVazio icone="key-outline" titulo="Ninguém na lista" texto="Só o SUPERADMIN cuida dos cartões por enquanto." />
            )}
          </Secao>
        </>
      ) : null}
    </TelaModulo>
  );
}
