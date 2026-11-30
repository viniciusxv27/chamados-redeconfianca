import { useState } from 'react';
import { View } from 'react-native';

import { confirmar, FiltroLista, Resultado } from '@/components/modulos/checklists/gestao';
import { TelaModulo } from '@/components/modulos/comum';
import { Botao, BotaoIcone, Cartao, Entrada, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAcaoGestao, useAprovadores } from '@/hooks/modulos/checklists';
import { mensagemDoErro } from '@/services/api';
import { checklists } from '@/services/modulos/checklists';
import { dataHora } from '@/utils/formatar';

/** Quem aprova atribuições de checklist (admin_assignment_approvers da web, só SUPERADMIN). */
export default function Aprovadores() {
  const { data, isPending, isError, error, refetch, isRefetching } = useAprovadores();
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [setor, setSetor] = useState<number | null>(null);
  const adicionar = useAcaoGestao(({ p, s }: { p: number; s: number | null }) => checklists.adicionarAprovador(p, s));
  const remover = useAcaoGestao((id: number) => checklists.removerAprovador(id));
  const ultima = [adicionar, remover].find((m) => m.isSuccess || m.isError);

  return (
    <TelaModulo
      titulo="Aprovadores"
      subtitulo="Quem libera as atribuições pedidas"
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {data ? (
        <>
          <Cartao style={{ padding: 14, gap: 12 }}>
            <Texto variante="corpoForte">Adicionar aprovador</Texto>
            <Seletor
              rotulo="Pessoa"
              placeholder="Escolha a pessoa"
              itens={data.disponiveis.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.setor ?? undefined }))}
              valor={pessoa}
              aoEscolher={setPessoa}
            />
            <FiltroLista rotulo="Setor que aprova" itens={data.setores} valor={setor} aoEscolher={setSetor} todos="Todos os setores" />
            <Botao
              titulo="Adicionar"
              icone="person-add-outline"
              desativado={!pessoa}
              carregando={adicionar.isPending}
              onPress={() => pessoa && adicionar.mutate({ p: pessoa, s: setor }, { onSuccess: () => setPessoa(null) })}
            />
          </Cartao>
          {ultima?.isSuccess && ultima.data ? <Resultado texto={ultima.data.mensagem} /> : null}
          {ultima?.isError ? <Resultado texto={mensagemDoErro(ultima.error)} erro /> : null}
          <Texto variante="rotulo" tom="fraco">{`Aprovadores (${data.aprovadores.length})`}</Texto>
          {!data.aprovadores.length ? <Texto tom="suave">Ninguém ainda. Sem aprovador, só o SUPERADMIN libera as atribuições.</Texto> : null}
          {data.aprovadores.map((a, i) => (
            <Entrada key={a.id} indice={i < 8 ? i : 0}>
              <Cartao style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 10 }}>
                <View className="flex-1 gap-0.5">
                  <Texto variante="corpoForte">{a.pessoa.nome}</Texto>
                  <Texto variante="legenda" tom="suave">
                    {a.setor ? `Aprova: ${a.setor}` : 'Aprova: todos os setores'}
                  </Texto>
                  <Texto variante="legenda" tom="fraco">{`Por ${a.adicionado_por ?? '—'} em ${dataHora(a.adicionado_em)}`}</Texto>
                </View>
                <BotaoIcone
                  icone="trash-outline"
                  rotulo={`Remover ${a.pessoa.nome}`}
                  onPress={() => confirmar('Remover aprovador?', `${a.pessoa.nome} deixa de aprovar atribuições.`, 'Remover', () => remover.mutate(a.id), true)}
                />
              </Cartao>
            </Entrada>
          ))}
        </>
      ) : null}
    </TelaModulo>
  );
}
