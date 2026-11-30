/** Acessos ao Quadro de HC (só SUPERADMIN, quadro_hc/views.py:194): quem vê e quem gerencia. O SUPERADMIN entra sempre. */
import { useMemo, useState } from 'react';
import { Alert, RefreshControl, ScrollView, View } from 'react-native';

import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Cartao, EsqueletoLista, EstadoErro, EstadoVazio, Segmentado, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { marca } from '@/constants/theme';
import { useAcessosHC, useMudarAcesso } from '@/hooks/modulos/quadro_hc';
import { mensagemDoErro } from '@/services/api';
import type { Acessos, PapelAcesso } from '@/services/modulos/quadro_hc';

const PAPEIS: { valor: PapelAcesso; rotulo: string }[] = [
  { valor: 'VER', rotulo: 'Ver' },
  { valor: 'GERENCIAR', rotulo: 'Gerenciar' },
];

export default function AcessosHC() {
  const { data, isPending, isError, error, refetch, isRefetching } = useAcessosHC();
  return (
    <Tela>
      <BarraDetalhe />
      <ScrollView
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ paddingBottom: 40 }}
        refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={() => void refetch()} tintColor={marca[500]} colors={[marca[500]]} />}>
        <CabecalhoGrande titulo="Acessos" subtitulo="Quem vê e quem gerencia o Quadro de HC" />
        <View className="gap-4 px-5">
          {isPending ? (
            <EsqueletoLista quantos={4} />
          ) : isError || !data ? (
            <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
          ) : (
            <Conteudo dados={data} />
          )}
        </View>
      </ScrollView>
    </Tela>
  );
}

function Conteudo({ dados }: { dados: Acessos }) {
  const [pessoa, setPessoa] = useState(0);
  const [papel, setPapel] = useState<PapelAcesso>('VER');
  const mudar = useMudarAcesso();
  const usuarios = useMemo(() => dados.usuarios.map((u) => ({ id: u.id, nome: u.nome, detalhe: [u.cargo, u.setor].filter(Boolean).join(' · ') })), [dados.usuarios]);

  function remover(id: number, nome: string) {
    Alert.alert(`Tirar o acesso de ${nome}?`, 'A pessoa deixa de ver o Quadro de HC.', [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Tirar acesso', style: 'destructive', onPress: () => mudar.mutate({ acao: 'remover', acesso: id }) },
    ]);
  }

  return (
    <>
      <Cartao style={{ padding: 16, gap: 12 }}>
        <Texto variante="corpoForte">Liberar alguém</Texto>
        <Seletor rotulo="Pessoa" placeholder="Escolha a pessoa" itens={usuarios} valor={pessoa || null} aoEscolher={setPessoa} />
        <Segmentado opcoes={PAPEIS} valor={papel} aoMudar={setPapel} />
        <Texto variante="legenda" tom="fraco">
          Ver: só olha o quadro. Gerenciar: movimenta, ajusta, abre vagas, importa a planilha.
        </Texto>
        <Botao titulo="Liberar" icone="person-add-outline" desativado={!pessoa} carregando={mudar.isPending} onPress={() => mudar.mutate({ acao: 'adicionar', user: pessoa, papel }, { onSuccess: () => setPessoa(0) })} />
      </Cartao>
      {mudar.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(mudar.error)}
        </Texto>
      ) : null}
      {dados.acessos.length ? (
        dados.acessos.map((a) => (
          <Cartao key={a.id} style={{ padding: 16, gap: 10 }}>
            <View className="flex-row items-center gap-2">
              <View className="flex-1">
                <Texto variante="corpoForte">{a.pessoa.nome}</Texto>
                <Texto variante="legenda" tom="suave">
                  {[a.pessoa.cargo, a.pessoa.setor].filter(Boolean).join(' · ') || '—'}
                </Texto>
                {a.liberado_por ? (
                  <Texto variante="legenda" tom="fraco">
                    Liberado por {a.liberado_por}
                  </Texto>
                ) : null}
              </View>
              <BotaoIcone icone="trash-outline" rotulo={`Tirar o acesso de ${a.pessoa.nome}`} onPress={() => remover(a.id, a.pessoa.nome)} />
            </View>
            <Segmentado opcoes={PAPEIS} valor={a.papel} aoMudar={(p) => p !== a.papel && mudar.mutate({ acao: 'salvar', user: a.pessoa.id, papel: p })} />
          </Cartao>
        ))
      ) : (
        <EstadoVazio icone="people-outline" titulo="Ninguém liberado" texto="Só o SUPERADMIN vê o quadro." />
      )}
    </>
  );
}
